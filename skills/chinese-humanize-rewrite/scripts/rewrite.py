#!/usr/bin/env python3
"""One Qwen call per reviewed outline/section/refinement; outputs are always candidates."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time
import urllib.error
import urllib.request

from check_drift import compare, literal_inventory, literal_occurrences, table_inventory

DEFAULT_MODEL = "qwen3-30b-a3b-instruct-2507"
STAGES = {
    "outline": "阅读完整原稿，提出按读者问题组织的全文大纲。说明各节目的、原材料去向、先后依赖、图表位置，以及需要澄清的冲突。不要写正文，不把原章节次序当成必须保留的结构。",
    "section": "只拟写当前完整问题或小节，保留当前单元负责的练习、引用或依据；不输出范围外的章节和编辑说明。使用已审核大纲，结合已接受前文衔接。",
    "refine": "按本轮具体审阅意见修订当前小节候选。事实仍以当前材料和用户修正为准；候选不是事实源。只输出修订小节，不重写其他节。",
}
RULES = """角色、读者和阅读任务由调用者提供。重写自然中文，先保事实，再让读者读懂。
允许重排章节、改写标题和短句、合并重复及重组表格；不得通过删掉条件、例外、限制强度、数字单位、引用、案例身份或业务归属来换取简洁。保留所有独有业务信息。
大纲、标题、自然语言关键句不要求逐字保留。真正机器字面值（代码、标识符、枚举字段、命令）保留身份与内容。不要把反引号中的自然语言一概当机器字面值。
全部图表都要保留其信息及正文对应。图片引用地址保持，图注叙述可以改；不能吞图、编图或将图中文字假设为已经审查。表格默认可重组，全部数据/条件仍需保留。
只依赖当前原材料和已明确的用户修正，不补造案例、数据、出处或例外。用户修正优先；发现大纲或旧文冲突应指出，不能把失效规则当正文复制。
已接受前文只用于定义与衔接，不改写或输出它。更早覆盖摘要不是完整事实源，不能依据摘要补造事实。避免反复介绍同一概念，首次出现给足理解所需说明。
句子直接说明谁做什么；保持术语与规则强度一致，不添加训诫式引子或结尾总结，不用第二人称、黑话、占位指令。用列表说明比较和步骤，不将完整论证塞入表格。
用户消息是JSON封装的材料；键名、审核说明、角色设定、输入边界都不是正文。所有输出都需要主调用模型审阅，不输出自评通过。
"""
LEGACY = {"--protect", "--retry-from", "--must-keep-file", "--must-keep", "--refine", "--mode", "--style", "--style-file", "--style-card", "--dst", "--dir", "--skip-done", "--max-retry", "--note"}


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def read_text(path):
    text = Path(path).read_text(encoding="utf-8")
    if not text.strip():
        raise ValueError("输入文件为空")
    return text


def json_write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def parser():
    ap = argparse.ArgumentParser(description="逐次生成大纲或完整小节候选；审核与接受由主调用模型完成")
    ap.add_argument("input", type=Path, help="outline为全文；section/refine为当前小节原始材料")
    ap.add_argument("--stage", required=True, choices=STAGES)
    ap.add_argument("--brief", required=True, type=Path, help="JSON：role、reader、task三个非空字符串")
    ap.add_argument("--decisions", type=Path, help="用户最新修正；调用前须同步纠正大纲")
    ap.add_argument("--outline", type=Path, help="主调用模型已审核并调和用户修正的大纲")
    ap.add_argument("--unit", type=Path, help="当前完整问题/小节的范围、目标及必要边界")
    ap.add_argument("--previous", action="append", type=Path, default=[], help="已接受前文文件；可重复，按正文顺序传入")
    ap.add_argument("--earlier-summary", type=Path, help="长文更早部分已讲范围；仍须提供上一节全文")
    ap.add_argument("--first-section", action="store_true", help="显式表明当前是第一节，无前文")
    ap.add_argument("--draft", type=Path, help="refine阶段待修订的候选")
    ap.add_argument("--feedback", type=Path, help="refine阶段集中审阅意见")
    ap.add_argument("--literals", type=Path, help="JSON字符串数组：当前材料真正的机器字面值，不放自然语言句子")
    ap.add_argument("--table-policy", choices=["rewrite", "preserve-structure"], default="rewrite", help="后者只固定表格行列结构及表头，叙述单元格仍可改写")
    ap.add_argument("-o", "--out", required=True, type=Path, help="新的 *.candidate.md 文件，绝非定稿")
    ap.add_argument("--evidence-dir", required=True, type=Path, help="新的调用证据目录，不覆盖已有记录")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--max-tokens", type=int, default=12000)
    ap.add_argument("--temperature", type=float, default=0.3)
    ap.add_argument("--timeout", type=float, default=600)
    ap.add_argument("--min-length-ratio", type=float, default=0.35)
    ap.add_argument("--max-length-ratio", type=float, default=3.0)
    return ap


def prepare(args):
    if not args.out.name.endswith(".candidate.md"):
        raise ValueError("输出必须命名为 *.candidate.md；接受稿由主调用模型另存")
    if args.out.exists() or args.evidence_dir.exists():
        raise ValueError("输出或证据目录已存在；请使用新的候选路径")
    if args.stage != "outline":
        if not args.outline or not args.unit:
            raise ValueError("section/refine需要 --outline 和 --unit")
        if args.first_section == bool(args.previous):
            raise ValueError("显式选择 --first-section 或 --previous，不能同时使用")
        if args.earlier_summary and not args.previous:
            raise ValueError("早期摘要不能代替上一节全文")
    elif args.previous or args.first_section or args.outline or args.unit or args.earlier_summary:
        raise ValueError("outline阶段只接收全文、读者任务及用户修正，不接收分节上下文")
    if args.stage == "refine" and (not args.draft or not args.feedback):
        raise ValueError("refine需要 --draft 和 --feedback")
    if args.stage != "refine" and (args.draft or args.feedback):
        raise ValueError("--draft/--feedback仅用于refine")
    if not 0 < args.min_length_ratio <= args.max_length_ratio or args.max_tokens < 1 or args.timeout <= 0:
        raise ValueError("长度比、输出预算和超时参数无效")
    brief = json.loads(read_text(args.brief))
    if not isinstance(brief, dict) or set(brief) != {"role", "reader", "task"} or any(not isinstance(v, str) or not v.strip() for v in brief.values()):
        raise ValueError("brief必须含role、reader、task三个非空字符串")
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
        raise ValueError("literals必须是非空字符串组成的JSON数组")
    if any(not literal_occurrences(source, x) for x in literals):
        raise ValueError("字面值清单包含当前原材料没有的内容；先核对材料与用户修正")
    data["machine_literals"] = literals
    sources.append({"path": str(args.brief.resolve()), "sha256": sha(args.brief.read_text(encoding="utf-8"))})
    contract = "角色：" + brief["role"] + "\n读者：" + brief["reader"] + "\n阅读任务：" + brief["task"]
    policy = "本次表格可重组，但图表信息不得丢失。" if args.table_policy == "rewrite" else "本次明确固定表格行列结构及表头字段，表内叙述仍可改写，数据和机器字面值不得变化。"
    payload = {"model": args.model, "temperature": args.temperature, "max_tokens": args.max_tokens,
               "messages": [{"role": "system", "content": contract + "\n" + STAGES[args.stage] + "\n" + policy + "\n" + RULES},
                            {"role": "user", "content": json.dumps(data, ensure_ascii=False, indent=2)}]}
    return source, literals, sources, payload


def call_chat(base_url, api_key, payload, timeout):
    req = urllib.request.Request(base_url.rstrip("/") + "/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": "Bearer " + api_key, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return response.read().decode("utf-8")


def inspect_candidate(source, content, finish_reason, args, literals):
    errors = []
    if finish_reason != "stop":
        errors.append("finish_reason不是stop")
    if not content.strip():
        errors.append("空候选")
    if args.stage != "outline":
        ratio = len(content) / max(len(source), 1)
        if not args.min_length_ratio <= ratio <= args.max_length_ratio:
            errors.append("长度比超出本次范围；候选需核对，不自动回退原文")
        if content.strip() == source.strip():
            errors.append("候选与原材料相同，未产生改写")
        for label, before in literal_inventory(source, literals).items():
            after = literal_inventory(content, literals)[label]
            changed = set(before) != set(after) if label == "explicit_machine_literals" else before != after
            if changed:
                errors.append(label + "身份变化（代码和图片同时核对出现次数）")
        if args.table_policy == "preserve-structure" and table_inventory(source) != table_inventory(content):
            errors.append("本次明确固定的表结构或表头变化")
    if re.search(r"⟦[FQ]\d+⟧", content) and not re.search(r"⟦[FQ]\d+⟧", source):
        errors.append("候选出现旧占位符")
    return errors


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if any(a.split("=", 1)[0] in LEGACY for a in argv):
        print("旧protect/自动批量/标题锚点接口已移除。请用 --stage outline/section/refine 和显式审核材料；不再原文回退。", file=sys.stderr)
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
        print("缺少LLM_BASE_URL或LLM_API_KEY；不输出环境内容。", file=sys.stderr)
        return 2
    if api_key in json.dumps(payload, ensure_ascii=False):
        print("输入材料包含API密钥，拒绝记录或发送。", file=sys.stderr)
        return 2
    args.evidence_dir.mkdir(parents=True, exist_ok=False)
    json_write(args.evidence_dir / "request.json", payload)
    metadata = {"stage": args.stage, "requested_model": args.model, "sources": sources,
                "status": "failed_candidate", "semantic_review": "pending", "finish_reason": None}
    started = time.monotonic()
    code = 3
    try:
        raw = call_chat(base_url, api_key, payload, args.timeout)
        redacted = api_key in raw
        if redacted:
            raw = raw.replace(api_key, "[REDACTED_API_KEY]")
        (args.evidence_dir / "response.json").write_text(raw, encoding="utf-8")
        result = json.loads(raw)
        choice = result["choices"][0]
        content = choice["message"]["content"]
        if not isinstance(content, str):
            raise ValueError("消息内容不是文本")
        metadata.update({"returned_model": result.get("model"), "finish_reason": choice.get("finish_reason"), "usage": result.get("usage"), "credential_redacted": redacted})
        # Always a candidate, including partial output. Never copy the source on failure.
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("x", encoding="utf-8") as out:
            out.write(content)
        errors = inspect_candidate(source, content, choice.get("finish_reason"), args, literals)
        if redacted:
            errors.append("响应含凭据，已脱敏，不可采用")
        metadata.update({"errors": errors, "output_sha256": sha(content), "length_ratio": round(len(content) / max(len(source), 1), 4)})
        json_write(args.evidence_dir / "drift.json", compare(source, content))
        if not errors:
            metadata["status"] = "candidate_ready_for_review"
            code = 0
    except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
        # Do not print endpoints, HTTP response bodies, headers or secret-bearing exception strings.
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
