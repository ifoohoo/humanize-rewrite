"""Direct optional-review contracts; these tests do not measure an LLM's judgment.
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

import review_readability as review


class ReadabilityReviewTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "draft.md"
        self.text = "# 启动单\n\n完成根规格C1–C3。\n"
        self.source.write_text(self.text, encoding="utf-8")
        self.brief = self.root / "brief.json"
        self.brief.write_text(json.dumps({"role": "技术编辑", "reader": "了解项目但不认识编号的负责人", "task": "决定下一步做什么"}, ensure_ascii=False), encoding="utf-8")
        self.out = self.root / "review.json"
        self.key = "test-readability-private-key-4729"
        env = patch.dict(os.environ, dict(zip(review.ENV, ["https://example.invalid/v1", "review-test", self.key])))
        env.start()
        self.addCleanup(env.stop)

    def args(self):
        return [str(self.source), "--brief", str(self.brief), "--out", str(self.out), "--author-model", "writer-test"]

    def issue(self):
        return {"quote": "完成根规格C1–C3。", "problem": "读者需要先查编号才能知道本次要完成什么", "suggestion": "先写具体交付结果，再列追踪编号"}

    def test_document_only_review_accepts_global_observation_without_prescribed_fields(self):
        args = [str(self.source), "--out", str(self.out)]
        finding = {"problem": "叙述方式使读者不易进入这篇文章，但很难归结为某一句话"}
        with patch.object(review, "call_chat", return_value=self.response([finding])) as call, redirect_stdout(io.StringIO()):
            code = review.main(args)
        self.assertEqual(code, 0)
        material = json.loads(call.call_args.args[2]["messages"][1]["content"])
        self.assertEqual(material, {"document": self.text})
        self.assertEqual(self.record()["issues"][0]["problem"], finding["problem"])
        self.assertEqual(self.record()["issues"][0]["locations"], [])
        self.assertEqual(self.record()["issues"][0]["suggestion"], "")

    def response(self, issues=None, finish="stop"):
        content = json.dumps({"issues": [self.issue()] if issues is None else issues, "limitations": []}, ensure_ascii=False)
        return json.dumps({"model": "actual-review-test", "choices": [{"message": {"content": content}, "finish_reason": finish}], "usage": {"total_tokens": 12}}, ensure_ascii=False)

    def invoke(self, response=None, error=None):
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.object(review, "call_chat", return_value=response or self.response(), side_effect=error) as call, redirect_stdout(stdout), redirect_stderr(stderr):
            code = review.main(self.args())
        return code, stdout.getvalue(), stderr.getvalue(), call

    def record(self):
        return json.loads(self.out.read_text(encoding="utf-8"))

    def test_missing_configuration_skips_without_reading_materials_or_fallback(self):
        for name in review.ENV:
            os.environ.pop(name)
        os.environ["LLM_BASE_URL"] = "https://must-not-call.invalid/v1"
        os.environ["LLM_API_KEY"] = self.key
        self.source.unlink()
        self.brief.unlink()
        code, _, _, call = self.invoke()
        self.assertEqual(code, 0)
        call.assert_not_called()
        self.assertEqual(self.record()["status"], "skipped")
        self.assertEqual(self.record()["missing"], list(review.ENV))
        self.assertEqual(self.record()["semantic_review"], "not_performed")

    def test_partial_configuration_is_an_explicit_skip(self):
        os.environ.pop(review.ENV[2])
        code, _, _, call = self.invoke()
        self.assertEqual(code, 0)
        call.assert_not_called()
        self.assertEqual(self.record()["reason"], "incomplete_config")

    def test_findings_are_located_proposals_and_source_is_unchanged(self):
        code, _, _, call = self.invoke()
        self.assertEqual(code, 0)
        record = self.record()
        self.assertEqual(record["status"], "completed")
        self.assertEqual(record["returned_model"], "actual-review-test")
        self.assertEqual(record["input"]["sha256"], review.digest(self.text))
        self.assertEqual(record["issues"][0]["locations"], [{"line_start": 3, "line_end": 3}])
        self.assertEqual(record["issues"][0]["disposition"], "pending")
        self.assertEqual(record["semantic_review"], "pending")
        self.assertEqual(self.source.read_text(), self.text)
        payload = call.call_args.args[2]
        material = json.loads(payload["messages"][1]["content"])
        self.assertEqual(material["document"], self.text)
        self.assertEqual(material["brief"]["task"], "决定下一步做什么")

    def test_zero_findings_is_not_a_pass_verdict(self):
        code, _, _, _ = self.invoke(self.response([]))
        self.assertEqual(code, 0)
        self.assertEqual(self.record()["issues"], [])
        self.assertEqual(self.record()["status"], "completed")
        self.assertNotIn("decision", self.record())

    def test_unmatched_quote_preserves_all_observations_without_claiming_location(self):
        item = self.issue()
        item["quote"] = "模型编造的原文"
        code, _, _, _ = self.invoke(self.response([item, self.issue()]))
        self.assertEqual(code, 0)
        findings = self.record()["issues"]
        self.assertEqual(len(findings), 2)
        self.assertEqual(findings[0]["quote"], item["quote"])
        self.assertEqual(findings[0]["locations"], [])
        self.assertEqual(findings[0]["disposition"], "pending")
        self.assertEqual(findings[1]["locations"], [{"line_start": 3, "line_end": 3}])
        self.assertEqual(json.loads(self.record()["review_text"])["issues"], [item, self.issue()])

    def test_incomplete_response_is_failure_without_retry(self):
        code, _, _, call = self.invoke(self.response(finish="length"))
        self.assertEqual(code, 3)
        self.assertEqual(call.call_count, 1)
        self.assertEqual(self.record()["reason"], "incomplete_response")

    def test_timeout_is_failed_not_skipped_and_does_not_retry(self):
        code, _, _, call = self.invoke(error=TimeoutError())
        self.assertEqual(code, 3)
        self.assertEqual(call.call_count, 1)
        self.assertEqual(self.record()["status"], "failed")
        self.assertEqual(self.record()["error_type"], "TimeoutError")

    def test_malformed_model_json_cannot_be_reported_as_zero_issues(self):
        code, _, _, _ = self.invoke('{"choices":[{"finish_reason":"stop","message":{"content":"not JSON"}}]}')
        self.assertEqual(code, 3)
        self.assertEqual(self.record()["status"], "failed")
        self.assertEqual(self.record()["issues"], [])

    def test_http_failure_never_logs_error_body_or_credentials(self):
        error = urllib.error.HTTPError("https://bad.invalid/" + self.key, 401, self.key, {}, io.BytesIO(self.key.encode()))
        code, stdout, stderr, call = self.invoke(error=error)
        self.assertEqual(code, 3)
        self.assertEqual(call.call_count, 1)
        self.assertEqual(self.record()["http_status"], 401)
        self.assertNotIn(self.key, stdout + stderr + self.out.read_text())
        self.assertEqual(self.record()["status"], "failed")

    def test_response_echoing_credential_is_rejected_without_recording_it(self):
        code, stdout, stderr, _ = self.invoke(self.response().replace("actual-review-test", self.key))
        self.assertEqual(code, 3)
        self.assertEqual(self.record()["reason"], "credential_in_response")
        self.assertNotIn(self.key, stdout + stderr + self.out.read_text())

    def test_unicode_escaped_credential_is_rejected_at_output_boundary(self):
        escaped = "".join("\\u%04x" % ord(char) for char in self.key)
        response = self.response().replace("actual-review-test", escaped)
        self.assertNotIn(self.key, response)
        code, stdout, stderr, call = self.invoke(response)
        self.assertEqual(code, 3)
        self.assertEqual(call.call_count, 1)
        self.assertEqual(self.record()["reason"], "credential_in_response")
        self.assertEqual(self.record()["semantic_review"], "not_performed")
        self.assertNotIn(self.key, stdout + stderr + self.out.read_text())

    def test_bad_input_does_not_call_service(self):
        self.brief.write_text('{"reader":"只有读者"}')
        code, _, _, call = self.invoke()
        self.assertEqual(code, 2)
        call.assert_not_called()
        self.assertEqual(self.record()["reason"], "invalid_input")

    def test_model_mistaken_for_key_cannot_leak_through_failure_metadata(self):
        os.environ[review.ENV[1]] = self.key
        code, stdout, stderr, call = self.invoke()
        self.assertEqual(code, 2)
        call.assert_not_called()
        self.assertEqual(self.record()["reason"], "credential_in_material")
        self.assertNotIn(self.key, stdout + stderr + self.out.read_text())

    def test_existing_result_cannot_be_overwritten(self):
        self.out.write_text("keep previous")
        code, _, stderr, call = self.invoke()
        self.assertEqual(code, 2)
        call.assert_not_called()
        self.assertEqual(self.out.read_text(), "keep previous")
        err_payload = json.loads(stderr.strip())
        self.assertEqual(err_payload["status"], "failed")
        self.assertEqual(err_payload["reason"], "output_conflict")
        self.assertIn("--out", err_payload["message"])

    def test_invalid_arguments_report_reason_and_fix_example(self):
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.object(review, "call_chat") as call, redirect_stdout(stdout), redirect_stderr(stderr):
            code = review.main(self.args() + ["--timeout", "0"])
        self.assertEqual(code, 2)
        call.assert_not_called()
        err_payload = json.loads(stderr.getvalue().strip())
        self.assertEqual(err_payload["status"], "failed")
        self.assertEqual(err_payload["reason"], "invalid_arguments")
        self.assertIn("--timeout", err_payload["message"])
        self.assertIn("--max-tokens", err_payload["message"])

    def test_local_http_uses_configured_service_and_keeps_key_out_of_record(self):
        observed = {}
        body = self.response().encode("utf-8")

        class Handler(BaseHTTPRequestHandler):
            def do_POST(handler):
                observed["path"] = handler.path
                observed["auth"] = handler.headers.get("Authorization")
                observed["payload"] = json.loads(handler.rfile.read(int(handler.headers["Content-Length"])))
                handler.send_response(200)
                handler.send_header("Content-Type", "application/json")
                handler.end_headers()
                handler.wfile.write(body)

            def log_message(handler, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            os.environ[review.ENV[0]] = f"http://127.0.0.1:{server.server_port}/v1"
            with redirect_stdout(io.StringIO()):
                code = review.main(self.args())
        finally:
            server.shutdown()
            server.server_close()
            thread.join()
        self.assertEqual(code, 0)
        self.assertEqual(observed["path"], "/v1/chat/completions")
        self.assertEqual(observed["auth"], "Bearer " + self.key)
        self.assertEqual(observed["payload"]["model"], "review-test")
        self.assertNotIn(self.key, self.out.read_text())

    def test_redirect_does_not_send_a_second_request_or_forward_credentials(self):
        observed = []

        class Target(BaseHTTPRequestHandler):
            def do_GET(handler):
                observed.append("unexpected-target-request")
                handler.send_response(200)
                handler.end_headers()

            def log_message(handler, *args):
                pass

        target = HTTPServer(("127.0.0.1", 0), Target)

        class Origin(BaseHTTPRequestHandler):
            def do_POST(handler):
                observed.append("configured-origin")
                handler.send_response(302)
                handler.send_header("Location", f"http://127.0.0.1:{target.server_port}/elsewhere")
                handler.end_headers()

            def log_message(handler, *args):
                pass

        origin = HTTPServer(("127.0.0.1", 0), Origin)
        threads = [threading.Thread(target=s.serve_forever, daemon=True) for s in [origin, target]]
        for thread in threads:
            thread.start()
        try:
            os.environ[review.ENV[0]] = f"http://127.0.0.1:{origin.server_port}/v1"
            with redirect_stdout(io.StringIO()):
                code = review.main(self.args())
        finally:
            for server in [origin, target]:
                server.shutdown()
                server.server_close()
            for thread in threads:
                thread.join()
        self.assertEqual(code, 3)
        self.assertEqual(self.record()["http_status"], 302)
        self.assertEqual(observed, ["configured-origin"])
        self.assertNotIn(self.key, self.out.read_text())


if __name__ == "__main__":
    unittest.main(verbosity=2)
