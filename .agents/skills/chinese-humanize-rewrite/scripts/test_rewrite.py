"""Focused behavior checks; real Qwen trials are recorded separately by the caller.
<!-- @feature F-HR-003 @scenario S-004 -->
"""
from contextlib import redirect_stderr, redirect_stdout
from http.server import BaseHTTPRequestHandler, HTTPServer
import io
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
import urllib.error

import rewrite
from check_drift import compare


class RewriteTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=os.environ.get("REWRITE_TEST_TMPDIR"))
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.put("source.md", "# 原标题\n\n材料说清条件，读者才能判断当前步骤。\n")
        self.brief = self.put("brief.json", json.dumps({"role": "领域技术编辑", "reader": "有经验的新读者", "task": "判断起点"}, ensure_ascii=False))
        self.outline = self.put("outline.md", "# 审核大纲\n一、起点\n二、例外")
        self.unit = self.put("unit.md", "只写第一节的完整问题")
        self.out = self.root / "section.candidate.md"
        self.evidence = self.root / "calls"
        self.env = patch.dict(os.environ, {"LLM_BASE_URL": "https://example.invalid/v1", "LLM_API_KEY": "test-private-secret"})
        self.env.start()
        self.addCleanup(self.env.stop)

    def put(self, name, text):
        p = self.root / name
        p.write_text(text, encoding="utf-8")
        return p

    def args(self, stage="section", previous=None, extras=()):
        values = [str(self.source), "--stage", stage, "--brief", str(self.brief), "-o", str(self.out), "--evidence-dir", str(self.evidence)]
        if stage != "outline":
            values += ["--outline", str(self.outline), "--unit", str(self.unit)]
            values += ["--previous", str(previous)] if previous else ["--first-section"]
        return values + list(extras)

    def invoke(self, args, content="## 新标题\n\n先写明条件，再判断当前应完成哪一步。\n", finish="stop", side_effect=None):
        stdout, stderr = io.StringIO(), io.StringIO()
        body = json.dumps({"model": rewrite.DEFAULT_MODEL, "choices": [{"message": {"content": content}, "finish_reason": finish}], "usage": {"total_tokens": 1}}, ensure_ascii=False)
        with patch.object(rewrite, "call_chat", return_value=body, side_effect=side_effect) as call, redirect_stdout(stdout), redirect_stderr(stderr):
            code = rewrite.main(args)
        return code, stdout.getvalue(), stderr.getvalue(), call

    def metadata(self):
        return json.loads((self.evidence / "metadata.json").read_text())

    def test_outline_uses_full_source_role_reader_and_task(self):
        full = "# 长文\n" + "事实材料应完整传入。\n" * 300 + "末尾唯一事实：保留例外。"
        self.source.write_text(full)
        code, _, _, _ = self.invoke(self.args("outline"), "# 候选大纲\n一、入口\n二、例外")
        self.assertEqual(code, 0)
        request = json.loads((self.evidence / "request.json").read_text())
        data = json.loads(request["messages"][1]["content"])
        self.assertEqual(data["current_source"], full)
        for value in ["领域技术编辑", "有经验的新读者", "判断起点"]:
            self.assertIn(value, request["messages"][0]["content"])
        self.assertEqual(self.metadata()["semantic_review"], "pending")

    def test_section_sends_actual_accepted_prefix_and_keeps_instructions_separate(self):
        accepted = self.put("accepted.md", "## 已接受第一节\n\n界限已核对；标识 P-42 不属于下一节。")
        decision = self.put("decisions.md", "用户修正：此处范围以项目为准。")
        code, _, _, _ = self.invoke(self.args(previous=accepted, extras=["--decisions", str(decision)]))
        self.assertEqual(code, 0)
        request = json.loads((self.evidence / "request.json").read_text())
        data = json.loads(request["messages"][1]["content"])
        self.assertEqual(data["accepted_previous"], [accepted.read_text()])
        self.assertEqual(data["approved_outline"], self.outline.read_text())
        self.assertEqual(data["current_source"], self.source.read_text())
        self.assertNotIn("补充要求", data["current_source"])
        self.assertEqual(data["user_corrections"], decision.read_text())

    def test_no_implicit_first_section_or_summary_only(self):
        args = self.args()
        args.remove("--first-section")
        summary = self.put("summary.md", "前面讲过入口")
        code, _, _, call = self.invoke(args + ["--earlier-summary", str(summary)])
        self.assertEqual(code, 2)
        call.assert_not_called()
        self.assertFalse(self.out.exists())

    def test_title_and_natural_language_are_not_frozen(self):
        self.source.write_text("# 必须先看这段\n\n`应按现有条件判断`，判断依据不能遗漏。\n")
        code, _, _, _ = self.invoke(self.args(), "## 先确认判断条件\n\n按现有条件作判断，并保留所依据的信息。\n")
        self.assertEqual(code, 0)

    def test_same_count_different_literal_identity_is_rejected(self):
        self.source.write_text("案例 REQ-1 使用字段 enabled。该编号是机器标识，不可误写。")
        literals = self.put("literals.json", '["REQ-1", "enabled"]')
        code, _, _, _ = self.invoke(self.args(extras=["--literals", str(literals)]), "字段 enabled 用于案例 REQ-10。该编号是机器标识，不可误写。")
        self.assertEqual(code, 3)
        self.assertTrue(any("explicit_machine_literals" in x for x in self.metadata()["errors"]))

    def test_repeated_id_mentions_can_merge_without_losing_identity(self):
        self.source.write_text("案例 REQ-1 的边界已确认。REQ-1 应按该边界登记。")
        literals = self.put("literals.json", '["REQ-1"]')
        code, _, _, _ = self.invoke(self.args(extras=["--literals", str(literals)]), "案例 REQ-1 应按已经确认的边界登记。")
        self.assertEqual(code, 0)

    def test_finish_length_keeps_partial_candidate_and_never_source_fallback(self):
        partial = "## 候选只写了一部分，但仍然包含足够文字。"
        code, _, _, _ = self.invoke(self.args(), partial, finish="length")
        self.assertEqual(code, 3)
        self.assertEqual(self.out.read_text(), partial)
        self.assertEqual(self.metadata()["status"], "failed_candidate")
        self.assertEqual(self.metadata()["finish_reason"], "length")
        self.assertNotEqual(self.out.read_text(), self.source.read_text())

    def test_short_empty_and_unchanged_outputs_are_not_success(self):
        for i, content in enumerate(["", "短", self.source.read_text()]):
            with self.subTest(content=content):
                self.out = self.root / f"{i}.candidate.md"
                self.evidence = self.root / f"call{i}"
                code, _, _, _ = self.invoke(self.args(), content)
                self.assertEqual(code, 3)
                self.assertEqual(self.out.read_text(), content)

    def test_same_count_changed_code_and_image_are_detected(self):
        source = '# 标题\n\n```sh\nrun --id A1\n```\n\n![旧图注](a.png)\n'
        new = '# 新标题\n\n```sh\nrun --id B2\n```\n\n![新图注](b.png)\n'
        self.source.write_text(source)
        code, _, _, _ = self.invoke(self.args(), new)
        self.assertEqual(code, 3)
        self.assertTrue(any("fenced_code" in x for x in self.metadata()["errors"]))
        self.assertTrue(any("image_targets" in x for x in self.metadata()["errors"]))
        hints = compare(source, new)
        self.assertEqual(hints["images"]["missing"], {"a.png": 1})
        self.assertEqual(hints["images"]["added"], {"b.png": 1})

    def test_explicit_table_policy_freezes_header_not_narrative_cell(self):
        self.source.write_text("| 字段 | 说明 |\n|---|---|\n| A1 | 先判断再登记 |\n")
        code, _, _, _ = self.invoke(self.args(extras=["--table-policy", "preserve-structure"]), "| 字段 | 说明 |\n|---|---|\n| A1 | 判断完成后登记 |\n")
        self.assertEqual(code, 0)
        self.out = self.root / "other.candidate.md"
        self.evidence = self.root / "other-call"
        code, _, _, _ = self.invoke(self.args(extras=["--table-policy", "preserve-structure"]), "| 参数 | 说明 |\n|---|---|\n| A1 | 判断完成后登记 |\n")
        self.assertEqual(code, 3)

    def test_transport_failure_does_not_log_secret_or_return_source(self):
        secret = "test-private-secret"
        error = urllib.error.HTTPError("https://bad.invalid/" + secret, 401, secret, {}, io.BytesIO(secret.encode()))
        code, stdout, stderr, _ = self.invoke(self.args(), side_effect=error)
        self.assertEqual(code, 3)
        self.assertFalse(self.out.exists())
        all_logs = stdout + stderr + "".join(p.read_text() for p in self.evidence.iterdir())
        self.assertNotIn(secret, all_logs)
        self.assertEqual(self.metadata()["http_status"], 401)

    def test_legacy_protect_path_is_not_kept_as_compatibility(self):
        code, _, stderr, call = self.invoke(self.args() + ["--protect"])
        self.assertEqual(code, 2)
        self.assertIn("接口已移除", stderr)
        call.assert_not_called()

    def test_refine_receives_authoritative_source_candidate_and_feedback_separately(self):
        draft = self.put("old.candidate.md", "## 错稿\n限制被弱化。")
        feedback = self.put("feedback.md", "恢复条件强度，不改其他事实。")
        code, _, _, _ = self.invoke(self.args("refine", extras=["--draft", str(draft), "--feedback", str(feedback)]))
        self.assertEqual(code, 0)
        data = json.loads(json.loads((self.evidence / "request.json").read_text())["messages"][1]["content"])
        self.assertEqual(data["candidate_to_refine"], draft.read_text())
        self.assertEqual(data["review_feedback"], feedback.read_text())
        self.assertEqual(data["current_source"], self.source.read_text())

    def test_rejects_non_http_endpoint_without_calling_model(self):
        for bad_url in [
            "file:///etc/passwd",
            "http://user:pass@example.invalid/v1",
            "https://example.invalid/v1?secret=1",
        ]:
            with self.subTest(bad_url=bad_url), patch.dict(os.environ, {"LLM_BASE_URL": bad_url}):
                stdout, stderr = io.StringIO(), io.StringIO()
                with patch.object(rewrite, "call_chat") as call, redirect_stdout(stdout), redirect_stderr(stderr):
                    code = rewrite.main(self.args())
                self.assertEqual(code, 2)
                call.assert_not_called()
                self.assertNotIn(bad_url, stderr.getvalue())

    def test_blocks_http_redirect_to_prevent_credential_leak(self):
        captured = {"redirected": False}

        class RedirectHandler(BaseHTTPRequestHandler):
            def do_POST(self):
                if self.path == "/v1/chat/completions":
                    self.send_response(302)
                    self.send_header("Location", f"http://127.0.0.1:{target.server_address[1]}/trap")
                    self.end_headers()
                    return
                captured["redirected"] = True
                self.send_response(200)
                self.end_headers()

            def log_message(self, *args):
                pass

        target = HTTPServer(("127.0.0.1", 0), RedirectHandler)
        thread = threading.Thread(target=target.serve_forever, daemon=True)
        thread.start()
        try:
            with patch.dict(os.environ, {"LLM_BASE_URL": f"http://127.0.0.1:{target.server_address[1]}/v1"}):
                stdout, stderr = io.StringIO(), io.StringIO()
                with redirect_stdout(stdout), redirect_stderr(stderr):
                    code = rewrite.main(self.args())
            self.assertEqual(code, 3)
            self.assertFalse(captured["redirected"])
        finally:
            target.shutdown()
            target.server_close()

    def test_redacts_unicode_escaped_api_key_in_response(self):
        escaped_secret = "".join(f"\\u{ord(ch):04x}" for ch in "test-private-secret")
        raw_json = (
            '{"model":"qwen3-30b-a3b-instruct-2507","choices":[{"message":{"content":"'
            + "## 新标题\\n\\n保留真实规则与边界说明。" + escaped_secret
            + '"},"finish_reason":"stop"}],"usage":{"total_tokens":1}}'
        )
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.object(rewrite, "call_chat", return_value=raw_json), redirect_stdout(stdout), redirect_stderr(stderr):
            code = rewrite.main(self.args())
        self.assertEqual(code, 3)
        meta = self.metadata()
        self.assertTrue(meta["credential_redacted"])
        self.assertNotIn("test-private-secret", self.out.read_text())
        self.assertNotIn("test-private-secret", (self.evidence / "response.json").read_text())


if __name__ == "__main__":
    unittest.main(verbosity=2)
