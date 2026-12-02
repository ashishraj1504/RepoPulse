import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from api import ai_service


class TestGeminiAIService(unittest.TestCase):
    def _sample_scan(self):
        return {
            "scan_id": "scan-1",
            "repository": {"name": "demo"},
            "metrics": {"total_files": 1, "total_lines": 20},
            "pulse_score": {"available": True, "pulse_score": 97, "label": "Healthy"},
            "findings": [
                {
                    "title": "Long function: foo()",
                    "category": "Complexity",
                    "severity": "warning",
                    "file": "app.py",
                    "explanation": "`foo` is 70 lines long.",
                    "suggested_action": "Split into helpers.",
                }
            ],
        }

    def test_loads_gemini_key_and_model_from_dotenv_for_summary_and_overview(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text(
                "\ufeff# local config\n"
                'GEMINI_API_KEY="test-dotenv-key"\n'
                "GEMINI_MODEL=models/gemini-2.5-flash\n",
                encoding="utf-8",
            )

            mock_resp = MagicMock()
            mock_resp.raise_for_status.return_value = None
            mock_resp.json.return_value = {
                "candidates": [{"content": {"parts": [{"text": "Mock Gemini response"}]}}]
            }

            with (
                patch.dict(os.environ, {}, clear=True),
                patch.object(ai_service, "PROJECT_ROOT", Path(tmp)),
                patch("api.ai_service.Path.cwd", return_value=Path(tmp)),
                patch("api.ai_service.httpx.post", return_value=mock_resp) as mock_post,
            ):
                status = ai_service.get_ai_status()
                self.assertTrue(status["available"])
                self.assertEqual(status["provider"], "Google Gemini")
                self.assertIn("gemini-2.5-flash", status["message"])

                summary = ai_service.explain_findings(self._sample_scan())
                overview = ai_service.generate_overview(self._sample_scan())

            self.assertTrue(summary["available"])
            self.assertEqual(summary["summary"], "Mock Gemini response")
            self.assertTrue(overview["available"])
            self.assertEqual(overview["overview"], "Mock Gemini response")

            self.assertEqual(mock_post.call_count, 2)
            for call in mock_post.call_args_list:
                self.assertIn("models/gemini-2.5-flash:generateContent", call.args[0])
                self.assertEqual(call.kwargs["headers"]["x-goog-api-key"], "test-dotenv-key")

    def test_existing_env_var_takes_precedence_over_dotenv(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / ".env").write_text("GEMINI_API_KEY=dotenv-key\n", encoding="utf-8")
            with (
                patch.dict(os.environ, {"GEMINI_API_KEY": "  env-key  "}, clear=True),
                patch.object(ai_service, "PROJECT_ROOT", Path(tmp)),
                patch("api.ai_service.Path.cwd", return_value=Path(tmp)),
            ):
                self.assertEqual(ai_service._gemini_key(), "env-key")

    def test_missing_or_blank_key_reports_unavailable(self):
        with tempfile.TemporaryDirectory() as tmp:
            with (
                patch.dict(os.environ, {"GEMINI_API_KEY": "   "}, clear=True),
                patch.object(ai_service, "PROJECT_ROOT", Path(tmp)),
                patch("api.ai_service.Path.cwd", return_value=Path(tmp)),
            ):
                status = ai_service.get_ai_status()
                self.assertFalse(status["available"])
                self.assertIn("configure GEMINI_API_KEY", status["message"])
                res = ai_service.explain_findings(self._sample_scan())
                self.assertFalse(res["available"])

    def test_falls_back_to_next_default_model_on_503(self):
        import httpx

        req = httpx.Request("POST", "https://example.com")
        resp_503 = httpx.Response(503, request=req, text='{"error":{"code":503}}')
        resp_ok = MagicMock()
        resp_ok.raise_for_status.return_value = None
        resp_ok.json.return_value = {
            "candidates": [{"content": {"parts": [{"text": "Fallback summary"}]}}]
        }

        with (
            patch.dict(os.environ, {"GEMINI_API_KEY": "live-key"}, clear=True),
            patch(
                "api.ai_service.httpx.post",
                side_effect=[httpx.HTTPStatusError("overloaded", request=req, response=resp_503), resp_ok],
            ) as mock_post,
        ):
            res = ai_service.explain_findings(self._sample_scan())

        self.assertTrue(res["available"])
        self.assertEqual(res["summary"], "Fallback summary")
        self.assertEqual(mock_post.call_count, 2)
        self.assertIn("gemini-3-flash-preview", mock_post.call_args_list[0].args[0])
        self.assertIn("gemini-flash-lite-latest", mock_post.call_args_list[1].args[0])


if __name__ == "__main__":
    unittest.main()
