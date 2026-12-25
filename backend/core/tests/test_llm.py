"""Offline tests for provider transport, fallback, and safety boundaries."""

import json
import os
import unittest
from http.client import IncompleteRead
from io import BytesIO
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from core import llm


def response(data):
    return BytesIO(json.dumps(data).encode())


def groq_response(text="Groq answer"):
    return response(
        {"choices": [{"finish_reason": "stop", "message": {"content": text}}]}
    )


def gemini_response(text="Gemini answer"):
    return response(
        {
            "candidates": [
                {"finishReason": "STOP", "content": {"parts": [{"text": text}]}}
            ]
        }
    )


def http_error(status, body=b"private upstream detail"):
    return HTTPError(
        "https://example.invalid", status, "private upstream detail", {}, BytesIO(body)
    )


@patch.dict(
    os.environ,
    {"GROQ_API_KEY": "test-groq-key", "GEMINI_API_KEY": "test-gemini-key"},
    clear=True,
)
class ProviderTests(unittest.TestCase):
    @patch("core.llm._open")
    def test_groq_primary_and_request_shape(self, open_request):
        open_request.return_value = groq_response()
        result = llm.chat("System", "User", "groq")
        self.assertEqual(result.text, "Groq answer")
        self.assertEqual(result.provider, "groq")
        self.assertGreaterEqual(result.latency_ms, 0)
        request = open_request.call_args.args[0]
        body = json.loads(request.data)
        self.assertEqual(body["model"], llm.DEFAULT_GROQ_MODEL)
        self.assertEqual(
            body["messages"],
            [
                {"role": "system", "content": "System"},
                {"role": "user", "content": "User"},
            ],
        )
        self.assertEqual(request.get_header("Authorization"), "Bearer test-groq-key")
        self.assertNotIn("test-groq-key", request.full_url)
        self.assertEqual(open_request.call_args.kwargs["timeout"], llm.TIMEOUT_SECONDS)

    @patch("core.llm.time.sleep")
    @patch("core.llm._open")
    def test_rate_limit_retries_then_gemini_fallback(self, open_request, sleep):
        open_request.side_effect = [
            http_error(429),
            http_error(429),
            http_error(429),
            gemini_response(),
        ]
        result = llm.chat("System", "User", "groq")
        self.assertEqual((result.provider, result.text), ("gemini", "Gemini answer"))
        self.assertEqual(open_request.call_count, 4)
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [0.5, 1.0])
        request = open_request.call_args.args[0]
        self.assertIn("/models/gemini-3.5-flash-lite:generateContent", request.full_url)
        self.assertEqual(request.get_header("X-goog-api-key"), "test-gemini-key")
        self.assertNotIn("test-gemini-key", request.full_url)
        self.assertEqual(
            json.loads(request.data)["systemInstruction"]["parts"][0]["text"], "System"
        )

    @patch("core.llm.time.sleep")
    @patch("core.llm._open")
    def test_transient_error_recovers_without_fallback(self, open_request, sleep):
        open_request.side_effect = [URLError("private"), groq_response()]
        self.assertEqual(llm.chat("s", "u", "groq").provider, "groq")
        self.assertEqual(open_request.call_count, 2)
        sleep.assert_called_once_with(0.5)

    @patch("core.llm.time.sleep")
    @patch("core.llm._open")
    def test_auth_error_does_not_retry_and_failure_is_sanitized(
        self, open_request, sleep
    ):
        open_request.side_effect = [http_error(401), http_error(403)]
        with self.assertRaises(llm.LLMError) as caught:
            llm.chat("s", "u", "groq")
        self.assertIn("HTTP 401", str(caught.exception))
        self.assertIn("HTTP 403", str(caught.exception))
        for sensitive in ("private", "test-groq-key", "test-gemini-key"):
            self.assertNotIn(sensitive, str(caught.exception))
        self.assertEqual(open_request.call_count, 2)
        sleep.assert_not_called()

    @patch.dict(
        os.environ,
        {
            "GROQ_MODEL": "unverified-paid-model",
            "GEMINI_MODEL": "unverified-paid-model",
        },
    )
    @patch("core.llm._open")
    def test_unverified_models_never_sent(self, open_request):
        with self.assertRaisesRegex(llm.LLMError, "free allowlist"):
            llm.chat("s", "u", "https://attacker.invalid")
        open_request.assert_not_called()

    @patch.dict(
        os.environ,
        {"GROQ_API_KEY": "", "GEMINI_API_KEY": "", "OPENROUTER_API_KEY": ""},
    )
    @patch("core.llm._open")
    def test_missing_keys_do_not_make_requests(self, open_request):
        with self.assertRaises(llm.LLMError) as caught:
            llm.chat("s", "u")
        self.assertEqual(str(caught.exception), llm.PROVIDER_KEY_REQUIRED_MESSAGE)
        self.assertEqual(caught.exception.code, "provider_key_required")
        self.assertEqual(caught.exception.usage, ())
        open_request.assert_not_called()

    @patch("core.llm._open")
    def test_empty_or_invalid_response_falls_back(self, open_request):
        open_request.side_effect = [response({"choices": []}), gemini_response()]
        self.assertEqual(llm.chat("s", "u", "groq").provider, "gemini")

    @patch("core.llm._open")
    def test_oversized_output_is_rejected_without_truncation(self, open_request):
        open_request.side_effect = [
            groq_response("x" * (llm.MAX_OUTPUT_CHARS + 100)),
            gemini_response(),
        ]
        self.assertEqual(llm.chat("s", "u", "groq").provider, "gemini")

    @patch.dict(os.environ, {"GROQ_API_KEY": ""})
    @patch("core.llm._open")
    def test_gemini_ignores_thoughts_and_nontext_parts(self, open_request):
        open_request.return_value = response(
            {
                "candidates": [
                    {
                        "finishReason": "STOP",
                        "content": {
                            "parts": [
                                {"text": "private reasoning", "thought": True},
                                {"functionCall": {"name": "execute"}},
                                {"text": "Visible answer"},
                            ]
                        },
                    }
                ]
            }
        )
        self.assertEqual(llm.chat("s", "u").text, "Visible answer")

    @patch("core.llm._open")
    def test_input_limit_prevents_network(self, open_request):
        with self.assertRaisesRegex(llm.LLMError, "size limit"):
            llm.chat("s", "u" * (llm.MAX_INPUT_CHARS + 1))
        open_request.assert_not_called()

    @patch("core.llm._open")
    def test_oversized_response_falls_back(self, open_request):
        open_request.side_effect = [
            BytesIO(b"x" * (llm.MAX_RESPONSE_BYTES + 1)),
            gemini_response(),
        ]
        self.assertEqual(llm.chat("s", "u", "groq").provider, "gemini")

    @patch("core.llm._open")
    def test_invalid_json_falls_back(self, open_request):
        open_request.side_effect = [BytesIO(b"private invalid JSON"), gemini_response()]
        self.assertEqual(llm.chat("s", "u", "groq").provider, "gemini")

    def test_retry_after_is_bounded(self):
        error = HTTPError(
            "https://example.invalid", 429, "", {"Retry-After": "999"}, None
        )
        self.assertEqual(llm._retry_delay(error, 0), 2.0)

    def test_no_redirect_handler(self):
        self.assertIsNone(
            llm._NoRedirect().redirect_request(
                None, None, 302, "", {}, "https://other.invalid"
            )
        )

    @patch("core.llm._open")
    def test_secret_and_invalid_unicode_are_cleaned_in_both_directions(
        self, open_request
    ):
        open_request.return_value = groq_response(
            "test-groq-key\x00\ud800 test-gemini-key"
        )
        result = llm.chat("s test-gemini-key", "u test-groq-key\x00\ud800", "groq")
        self.assertEqual(result.text, "[REDACTED]\ufffd? [REDACTED]")
        body = json.loads(open_request.call_args.args[0].data)
        self.assertNotIn("test-groq-key", str(body))
        self.assertNotIn("test-gemini-key", str(body))
        self.assertNotIn("\x00", str(body))

    @patch.dict(os.environ, {"GROQ_API_KEY": "bad\nheader"})
    @patch("core.llm._open")
    def test_invalid_key_is_not_sent(self, open_request):
        open_request.return_value = gemini_response()
        self.assertEqual(llm.chat("s", "u", "groq").provider, "gemini")
        self.assertEqual(open_request.call_count, 1)

    @patch("core.llm.time.sleep")
    @patch("core.llm._open")
    def test_incomplete_read_retries_then_recovers(self, open_request, sleep):
        open_request.side_effect = [IncompleteRead(b"private"), groq_response()]
        self.assertEqual(llm.chat("s", "u", "groq").provider, "groq")
        sleep.assert_called_once_with(0.5)

    @patch("core.llm._open")
    def test_incomplete_groq_output_falls_back(self, open_request):
        for reason in ("length", "content_filter", None, "tool_calls"):
            with self.subTest(reason=reason):
                open_request.side_effect = [
                    response(
                        {
                            "choices": [
                                {
                                    "finish_reason": reason,
                                    "message": {"content": "partial"},
                                }
                            ]
                        }
                    ),
                    gemini_response(),
                ]
                self.assertEqual(llm.chat("s", "u", "groq").provider, "gemini")

    @patch("core.llm._open")
    def test_blocked_or_incomplete_gemini_fails_closed(self, open_request):
        for reason in ("MAX_TOKENS", "SAFETY", "RECITATION", None):
            with self.subTest(reason=reason):
                open_request.side_effect = [
                    http_error(401),
                    response(
                        {
                            "candidates": [
                                {
                                    "finishReason": reason,
                                    "content": {"parts": [{"text": "partial"}]},
                                }
                            ]
                        }
                    ),
                ]
                with self.assertRaisesRegex(llm.LLMError, "incomplete or blocked"):
                    llm.chat("s", "u", "groq")

    @patch("core.llm._open")
    def test_gemini_prompt_and_safety_blocks_fail_closed(self, open_request):
        candidate = {
            "finishReason": "STOP",
            "content": {"parts": [{"text": "blocked"}]},
        }
        for data in (
            {"promptFeedback": {"blockReason": "SAFETY"}, "candidates": [candidate]},
            {"candidates": [{**candidate, "safetyRatings": [{"blocked": True}]}]},
        ):
            with self.subTest(data=data):
                open_request.side_effect = [http_error(401), response(data)]
                with self.assertRaisesRegex(llm.LLMError, "incomplete or blocked"):
                    llm.chat("s", "u", "groq")

    @patch("core.llm._open")
    def test_groq_refusal_is_not_accepted(self, open_request):
        open_request.side_effect = [
            response(
                {
                    "choices": [
                        {
                            "finish_reason": "stop",
                            "message": {"content": "no", "refusal": "blocked"},
                        }
                    ]
                }
            ),
            gemini_response(),
        ]
        self.assertEqual(llm.chat("s", "u", "groq").provider, "gemini")

    @patch("core.llm._open")
    def test_oversized_outputs_fail_both_providers(self, open_request):
        text = "x" * (llm.MAX_OUTPUT_CHARS + 1)
        open_request.side_effect = [groq_response(text), gemini_response(text)]
        with self.assertRaisesRegex(llm.LLMError, "response exceeds output limit"):
            llm.chat("s", "u", "groq")
