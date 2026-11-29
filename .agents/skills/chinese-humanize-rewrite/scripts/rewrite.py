#!/usr/bin/env python3
"""每次调用仅向 Qwen 请求生成一份大纲、单节初稿或单节修订候选；所有输出均待主调用模型审阅接受，绝不覆盖原稿。
<!-- @feature F-HR-003 @scenario S-004 -->
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

from check_drift import compare, literal_inventory, literal_occurrences, table_inventory

DEFAULT_MODEL = "qwen3-30b-a3b-instruct-2507"
STAGES = {
    "outline": "阅读完整原稿，提出按读者问题组织的全文大纲。结合读者已有知识和约定前置材料，说明各节要帮助读者理解或判断什么、此前已交代什么、此处还需解释什么，以及原材料去向、先后依赖、图表位置和需要澄清的冲突。不要写正文，不把原章节次序当成必须保留的结构。",
    "section": "只拟写当前完整问题或小节，保留当前单元负责的练习、引用或依据；不输出范围外的章节和编辑说明。使用已审核大纲，结合已接受前文衔接。",
    "refine": "按本轮具体审阅意见修订当前小节候选。事实仍以当前材料和用户修正为准；候选不是事实源。只输出修订小节，不重写其他节。",
}
RULES = """角色、读者和阅读任务由调用者提供。重写自然中文，先保事实，再让读者读懂。
按读者的知识背景、明确约定的前置材料和阅读任务组织正文。关键对象、代称、关系与假设在读者需要时说明；编辑者看到的附加材料不代表读者已经知道，必要说明应进入最终文章。
原稿已有自然准确的表达时保留，不为显得改过而机械名词化、书面化或换同义词。取舍与顺序服务于读者的理解和判断，不单纯追求字数；下层实现细节放到合适层次，不编造查阅材料。
允许重排章节、改写标题和短句、合并重复及重组表格；不得通过删掉条件、例外、限制强度、数字单位、引用、案例身份或业务归属来换取简洁。保留所有独有业务信息。
大纲、标题、自然语言关键句不要求逐字保留。真正机器字面值（代码、标识符、枚举字段、命令）保留身份与内容。不要把反引号中的自然语言一概当机器字面值。
全部图表都要保留其信息及正文对应。图片引用地址保持，图注叙述可以改；不能吞图、编图或将图中文字假设为已经审查。表格默认可重组，全部数据/条件仍需保留。
只依赖当前原材料和已明确的用户修正，不补造案例、数据、出处或例外。用户修正优先；发现大纲或旧文冲突应指出，不能把失效规则当正文复制。
已接受前文只用于定义与衔接，不改写或输出它。更早覆盖摘要不是完整事实源，不能依据摘要补造事实。避免反复介绍同一概念，首次出现给足理解所需说明。
句子直接说明谁做什么；保持术语与规则强度一致，不添加训诫式引子或结尾总结，不强行改变原有叙述人称，不用黑话或占位指令。用列表说明比较和步骤，不将完整论证塞入表格。
用户消息是JSON封装的材料；键名、审核说明、角色设定、输入边界都不是正文。所有输出都需要主调用模型审阅，不输出自评通过。
"""
LEGACY = {"--protect", "--retry-from", "--must-keep-file", "--must-keep", "--refine", "--mode", "--style", "--style-file", "--style-card", "--dst", "--dir", "--skip-done", "--max-retry", "--note"}


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def read_text(path):
    text = Path(path).read_text(encoding="utf-8")
    if not text.strip():
        raise ValueError(f"输入文件为空，请检查文件内容：{path}")
    return text


def json_write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def parser():
    ap = argparse.ArgumentParser(description="单次调用 Qwen 生成全文大纲或小节候选稿；语义审核与最终接受由主调用模型完成")
    ap.add_argument("input", type=Path, help="outline 阶段传入完整原稿；section / refine 阶段传入当前小节的原始材料")
    ap.add_argument("--stage", required=True, choices=STAGES, help="执行阶段：outline（大纲）、section（小节初稿）或 refine（按审阅意见修订）")
    ap.add_argument("--brief", required=True, type=Path, help="读者背景与阅读目标 JSON 文件，须包含 role、reader、task 三个非空字符串")
    ap.add_argument("--decisions", type=Path, help="用户最新裁决或修正文件；调用前须已同步更新到审核大纲中")
    ap.add_argument("--outline", type=Path, help="经主调用模型审核并合并用户裁决后的全文大纲（section / refine 必填）")
    ap.add_argument("--unit", type=Path, help="当前完整语义单元的范围、目标与边界说明文件（section / refine 必填）")
    ap.add_argument("--previous", action="append", type=Path, default=[], help="已经主控核对接受的前文小节文件；可按正文顺序重复传入多个")
    ap.add_argument("--earlier-summary", type=Path, help="长文中更早章节的覆盖范围摘要；传入时仍须通过 --previous 提供紧邻的上一节全文")
    ap.add_argument("--first-section", action="store_true", help="显式声明当前为第一节（无前文），避免漏传 --previous")
    ap.add_argument("--draft", type=Path, help="refine 阶段待修订的上一轮候选稿文件")
    ap.add_argument("--feedback", type=Path, help="refine 阶段主控整理的集中审阅修改意见文件")
    ap.add_argument("--literals", type=Path, help="JSON 字符串数组文件：列出当前小节必须原样保留的机器字面值（标识符、字段名、命令等，勿放自然语言句子）")
    ap.add_argument("--table-policy", choices=["rewrite", "preserve-structure"], default="rewrite", help="表格策略：rewrite 允许重组表格；preserve-structure 固定行列宽度与表头，仅允许改写单元格说明文字")
    ap.add_argument("-o", "--out", required=True, type=Path, help="新的候选输出路径（必须以 .candidate.md 结尾，不得覆盖已有文件）")
    ap.add_argument("--evidence-dir", required=True, type=Path, help="新的本次调用证据目录（不得复用已有目录）")
    ap.add_argument("--model", default=DEFAULT_MODEL, help=f"目标模型名称（默认：{DEFAULT_MODEL}）")
    ap.add_argument("--max-tokens", type=int, default=12000, help="单次响应最大输出 token 数")
    ap.add_argument("--temperature", type=float, default=0.3, help="采样温度（默认 0.3）")
    ap.add_argument("--timeout", type=float, default=600, help="HTTP 请求超时秒数（默认 600）")
    ap.add_argument("--min-length-ratio", type=float, default=0.35, help="候选稿相对原材料的最小长度比例阈值")
    ap.add_argument("--max-length-ratio", type=float, default=3.0, help="候选稿相对原材料的最大长度比例阈值")
    return ap


def prepare(args):
    if not args.out.name.endswith(".candidate.md"):
        raise ValueError("输出路径必须以 .candidate.md 结尾；经主控核对接受后的文稿请另行保存")
    if args.out.exists() or args.evidence_dir.exists():
        raise ValueError("候选输出文件或证据目录已存在；每次调用请指定全新的路径，避免覆盖历史记录")
    if args.stage != "outline":
        if not args.outline or not args.unit:
            raise ValueError("section 与 refine 阶段必须同时提供 --outline（已审核大纲）和 --unit（本节范围说明）")
        if args.first_section == bool(args.previous):
            raise ValueError("请二选一：第一节传入 --first-section，后续小节传入 --previous（不能同时传入或同时省略）")
        if args.earlier_summary and not args.previous:
            raise ValueError("使用 --earlier-summary 时仍必须通过 --previous 传入紧邻的上一节接受稿全文")
    elif args.previous or args.first_section or args.outline or args.unit or args.earlier_summary:
        raise ValueError("outline 阶段只接收完整原稿、读者背景与阅读目标、用户修正，请勿传入分节参数（--outline / --unit / --previous 等）")
    if args.stage == "refine" and (not args.draft or not args.feedback):
        raise ValueError("refine 阶段必须同时提供 --draft（待修订候选）和 --feedback（审阅修改意见）")
    if args.stage != "refine" and (args.draft or args.feedback):
        raise ValueError("--draft 与 --feedback 仅用于 refine 阶段，其他阶段请勿传入")
    if not 0 < args.min_length_ratio <= args.max_length_ratio or args.max_tokens < 1 or args.timeout <= 0:
        raise ValueError("长度比例范围（0 < min <= max）、--max-tokens（>=1）或 --timeout（>0）参数无效")
    brief = json.loads(read_text(args.brief))
    if not isinstance(brief, dict) or set(brief) != {"role", "reader", "task"} or any(not isinstance(v, str) or not v.strip() for v in brief.values()):
        raise ValueError("brief.json 必须是仅包含 role、reader、task 三个非空字符串的 JSON 对象")
    sources = []

    def material(path):
        if path is None:
            return None
        text = read_text(path)
        sources.append({"path": str(path.resolve()), "sha256": sha(text)})
        return text

    source = material(args.input)
    data = {
        "current_source": source,
        "user_corrections": material(args.decisions),
        "approved_outline": material(args.outline),
        "current_unit": material(args.unit),
        "accepted_previous": [material(p) for p in args.previous],
        "earlier_coverage_summary": material(args.earlier_summary),
        "candidate_to_refine": material(args.draft),
        "review_feedback": material(args.feedback),
    }
    literals = json.loads(material(args.literals)) if args.literals else []
    if not isinstance(literals, list) or any(not isinstance(x, str) or not x for x in literals):
        raise ValueError("--literals 文件必须是非空字符串组成的 JSON 数组")
    if any(not literal_occurrences(source, x) for x in literals):
        raise ValueError("--literals 清单中包含当前原材料里不存在的字面值；请先核对本节材料范围与用户修正")
    data["machine_literals"] = literals
    sources.append({"path": str(args.brief.resolve()), "sha256": sha(args.brief.read_text(encoding="utf-8"))})
    contract = "角色：" + brief["role"] + "\n读者：" + brief["reader"] + "\n阅读任务：" + brief["task"]
    policy = "本次表格可重组，但图表信息不得丢失。" if args.table_policy == "rewrite" else "本次明确固定表格行列结构及表头字段，表内叙述仍可改写，数据和机器字面值不得变化。"
    payload = {"model": args.model, "temperature": args.temperature, "max_tokens": args.max_tokens,
               "messages": [{"role": "system", "content": contract + "\n" + STAGES[args.stage] + "\n" + policy + "\n" + RULES},
                            {"role": "user", "content": json.dumps(data, ensure_ascii=False, indent=2)}]}
    return source, literals, sources, payload


# 禁止自动跟随 HTTP 重定向，防止 Authorization 头中的 API 密钥被转发至非预期地址。
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def validate_endpoint_url(base_url):
    parsed_url = urllib.parse.urlsplit(base_url)
    if (
        parsed_url.scheme not in ("http", "https")
        or not parsed_url.netloc
        or parsed_url.username
        or parsed_url.password
        or parsed_url.query
        or parsed_url.fragment
    ):
        raise ValueError("invalid_endpoint")


def redact_secret(text, api_key):
    candidates = [api_key]
    for ensure_ascii in (False, True):
        escaped = json.dumps(api_key, ensure_ascii=ensure_ascii)[1:-1]
        if escaped not in candidates:
            candidates.append(escaped)
    redacted = False
    cleaned = text
    for needle in candidates:
        if needle and needle in cleaned:
            cleaned = cleaned.replace(needle, "[REDACTED_API_KEY]")
            redacted = True
    return cleaned, redacted


def call_chat(base_url, api_key, payload, timeout):
    validate_endpoint_url(base_url)
    req = urllib.request.Request(
        base_url.rstrip("/") + "/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": "Bearer " + api_key, "Content-Type": "application/json"},
    )
    opener = urllib.request.build_opener(NoRedirect)
    with opener.open(req, timeout=timeout) as response:
        return response.read().decode("utf-8")


def inspect_candidate(source, content, finish_reason, args, literals):
    errors = []
    if finish_reason != "stop":
        errors.append("模型输出未正常结束（finish_reason 不是 stop），可能因长度上限被截断")
    if not content.strip():
        errors.append("模型返回了空候选文本")
    if args.stage != "outline":
        ratio = len(content) / max(len(source), 1)
        if not args.min_length_ratio <= ratio <= args.max_length_ratio:
            errors.append("候选稿与原材料的长度比例超出设定阈值，请人工核对是否遗漏或扩写（绝不自动回退原文）")
        if content.strip() == source.strip():
            errors.append("候选稿与原材料完全一致，未产生实质改写")
        for label, before in literal_inventory(source, literals).items():
            after = literal_inventory(content, literals)[label]
            changed = set(before) != set(after) if label == "explicit_machine_literals" else before != after
            if changed:
                errors.append(label + " 身份或数量发生变化（代码块与图片地址同时核对出现次数）")
        if args.table_policy == "preserve-structure" and table_inventory(source) != table_inventory(content):
            errors.append("违反 preserve-structure 策略：表格的行列宽度或表头字段发生了变化")
    if re.search(r"⟦[FQ]\d+⟧", content) and not re.search(r"⟦[FQ]\d+⟧", source):
        errors.append("候选稿中残留了已废弃的旧版保护占位符")
    return errors


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if any(a.split("=", 1)[0] in LEGACY for a in argv):
        print("旧版 protect / 自动批量重试 / 标题锚点接口已移除；请改用 --stage outline|section|refine 配合显式审核材料，且失败时不再回退原文。", file=sys.stderr)
        return 2
    args = parser().parse_args(argv)
    try:
        source, literals, sources, payload = prepare(args)
    except (ValueError, OSError) as exc:
        print("输入错误：" + (str(exc) if type(exc) is ValueError else type(exc).__name__), file=sys.stderr)
        return 2
    api_key = os.environ.get("LLM_API_KEY")
    base_url = os.environ.get("LLM_BASE_URL")
    if not api_key or not base_url:
        print("缺少环境变量 LLM_BASE_URL 或 LLM_API_KEY；请在当前会话配置后再调用（不打印环境变量值）。", file=sys.stderr)
        return 2
    try:
        validate_endpoint_url(base_url)
    except ValueError:
        print("LLM_BASE_URL 格式无效；仅允许不带查询参数、片段或内嵌凭据的 http/https 地址。", file=sys.stderr)
        return 2
    if api_key in json.dumps(payload, ensure_ascii=False):
        print("待发送材料中包含 API 密钥明文，已拒绝记录与外发；请先清理输入文本中的敏感凭据。", file=sys.stderr)
        return 2
    args.evidence_dir.mkdir(parents=True, exist_ok=False)
    json_write(args.evidence_dir / "request.json", payload)
    metadata = {"stage": args.stage, "requested_model": args.model, "sources": sources,
                "status": "failed_candidate", "semantic_review": "pending", "finish_reason": None}
    started = time.monotonic()
    code = 3
    try:
        raw = call_chat(base_url, api_key, payload, args.timeout)
        raw, redacted = redact_secret(raw, api_key)
        (args.evidence_dir / "response.json").write_text(raw, encoding="utf-8")
        result = json.loads(raw)
        choice = result["choices"][0]
        content = choice["message"]["content"]
        if not isinstance(content, str):
            raise ValueError("响应消息的 content 字段不是字符串文本")
        content, content_redacted = redact_secret(content, api_key)
        redacted = redacted or content_redacted
        serialized_result = json.dumps(result, ensure_ascii=False)
        _, escaped_redacted = redact_secret(serialized_result, api_key)
        redacted = redacted or escaped_redacted
        metadata.update({"returned_model": result.get("model"), "finish_reason": choice.get("finish_reason"), "usage": result.get("usage"), "credential_redacted": redacted})
        # 无论是否截断或触发漂移告警，都将模型返回结果保存为独立候选文件备查，绝不用原稿顶替。
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("x", encoding="utf-8") as out:
            out.write(content)
        errors = inspect_candidate(source, content, choice.get("finish_reason"), args, literals)
        if redacted:
            errors.append("模型响应中异常回显了 API 密钥（含转义形式），已自动脱敏并拒绝采用该候选")
        metadata.update({"errors": errors, "output_sha256": sha(content), "length_ratio": round(len(content) / max(len(source), 1), 4)})
        json_write(args.evidence_dir / "drift.json", compare(source, content))
        if not errors:
            metadata["status"] = "candidate_ready_for_review"
            code = 0
    except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
        # 严禁将服务端地址、HTTP 错误响应体、请求头或可能携带凭据的异常消息直接打印到日志。
        metadata["error_type"] = type(exc).__name__
        if isinstance(exc, urllib.error.HTTPError):
            metadata["http_status"] = exc.code
    finally:
        metadata["elapsed_seconds"] = round(time.monotonic() - started, 3)
        metadata["exit_code"] = code
        json_write(args.evidence_dir / "metadata.json", metadata)
    print(json.dumps({"status": metadata["status"], "finish_reason": metadata["finish_reason"], "exit_code": code, "semantic_review": "pending"}, ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main())
