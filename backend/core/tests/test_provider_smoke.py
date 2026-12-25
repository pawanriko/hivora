"""Usage accounting and one-shot diagnostic tests. No provider network is used."""

import json
import os
from io import BytesIO, StringIO
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase, override_settings
from rest_framework.test import APIClient, APIRequestFactory, force_authenticate

from core import llm
from core.smoke import smoke_provider
from core.smoke_views import ProviderSmokeView, _smoke_slot


def response(data):
    return BytesIO(json.dumps(data).encode())


def groq(usage=None, finish="stop"):
    data = {"choices": [{"finish_reason": finish, "message": {"content": "OK"}}]}
    if usage is not None:
        data["usage"] = usage
    return response(data)


def gemini(usage=None):
    data = {
        "candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": "OK"}]}}]
    }
    if usage is not None:
        data["usageMetadata"] = usage
    return response(data)


def http_error(status, data):
    return HTTPError(
        "https://example.invalid", status, "upstream secret", {}, response(data)
    )


@patch.dict(
    os.environ,
    {"GROQ_API_KEY": "test-groq-key", "GEMINI_API_KEY": "test-gemini-key"},
    clear=True,
)
class ProviderUsageTests(SimpleTestCase):
    @patch("core.llm._open")
    def test_groq_usage_and_model_are_reported(self, open_request):
        open_request.return_value = groq({"prompt_tokens": 12, "completion_tokens": 4})
        result = llm.chat("s", "u", "groq")
        self.assertEqual(result.model, llm.DEFAULT_GROQ_MODEL)
        self.assertEqual((result.prompt_tokens, result.completion_tokens), (12, 4))
        self.assertEqual(result.usage, ((12, 4),))

    @patch("core.llm._open")
    def test_missing_and_invalid_counts_are_never_estimated(self, open_request):
        open_request.return_value = groq(
            {"prompt_tokens": True, "completion_tokens": -1}
        )
        result = llm.chat("s", "u", "groq")
        self.assertEqual(result.usage, ((None, None),))
        self.assertIsNone(result.prompt_tokens)
        self.assertIsNone(result.completion_tokens)

    @patch("core.llm._open")
    def test_rejected_generation_usage_survives_fallback(self, open_request):
        open_request.side_effect = [
            groq({"prompt_tokens": 20, "completion_tokens": 6}, finish="length"),
            gemini({"promptTokenCount": 8, "candidatesTokenCount": 3}),
        ]
        result = llm.chat("s", "u", "groq")
        self.assertEqual(result.provider, "gemini")
        self.assertEqual(result.model, llm.DEFAULT_GEMINI_MODEL)
        self.assertEqual(result.usage, ((20, 6), (8, 3)))
        self.assertEqual((result.prompt_tokens, result.completion_tokens), (8, 3))

    @patch("core.llm._open")
    def test_partial_usage_and_failed_fallback_are_retained(self, open_request):
        open_request.side_effect = [
            groq({"prompt_tokens": 5}, finish="content_filter"),
            http_error(
                401,
                {"usageMetadata": {"promptTokenCount": 9}, "error": "test-gemini-key"},
            ),
        ]
        with self.assertRaises(llm.LLMError) as caught:
            llm.chat("s", "u", "groq")
        self.assertEqual(caught.exception.usage, ((5, None), (9, None)))
        self.assertNotIn("test-gemini-key", str(caught.exception))

    @patch("core.llm.time.sleep")
    @patch("core.llm._open")
    def test_retry_usage_includes_each_request(self, open_request, sleep):
        open_request.side_effect = [
            http_error(429, {"usage": {"prompt_tokens": 2, "completion_tokens": 0}}),
            URLError("private"),
            groq({"prompt_tokens": 10, "completion_tokens": 2}),
        ]
        result = llm.chat("s", "u", "groq")
        self.assertEqual(result.usage, ((2, 0), (None, None), (10, 2)))
        self.assertEqual(open_request.call_count, 3)

    @patch("core.llm._open")
    def test_smoke_is_one_fixed_call_with_no_fallback(self, open_request):
        open_request.return_value = gemini(
            {"promptTokenCount": 7, "candidatesTokenCount": 1}
        )
        result = smoke_provider("gemini")
        self.assertTrue(result["ok"])
        self.assertEqual(result["provider"], "gemini")
        self.assertEqual(result["model"], llm.DEFAULT_GEMINI_MODEL)
        self.assertEqual((result["prompt_tokens"], result["completion_tokens"]), (7, 1))
        self.assertIsNone(result["error"])
        request = open_request.call_args.args[0]
        body = json.loads(request.data)
        self.assertEqual(body["generationConfig"]["maxOutputTokens"], 256)
        self.assertEqual(body["contents"][0]["parts"][0]["text"], "Reply OK.")
        self.assertNotIn("OK", result.values())
        open_request.assert_called_once()

    @patch("core.llm.time.sleep")
    @patch("core.llm._open")
    def test_smoke_rate_limit_reports_safe_status_without_retry(
        self, open_request, sleep
    ):
        open_request.side_effect = http_error(
            429,
            {
                "error": {"message": "test-groq-key confidential"},
                "usage": {"prompt_tokens": 3},
            },
        )
        result = smoke_provider("groq")
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "rate_limited")
        self.assertEqual(result["error"]["http_status"], 429)
        self.assertEqual(result["prompt_tokens"], 3)
        self.assertIsNone(result["completion_tokens"])
        self.assertNotIn("confidential", json.dumps(result))
        self.assertNotIn("test-groq-key", json.dumps(result))
        open_request.assert_called_once()
        sleep.assert_not_called()

    @patch.dict(os.environ, {"GROQ_API_KEY": ""})
    @patch("core.llm._open")
    def test_auto_chooses_configured_provider_without_fallback(self, open_request):
        open_request.return_value = gemini()
        result = smoke_provider("auto")
        self.assertTrue(result["ok"])
        self.assertEqual(result["provider"], "gemini")
        self.assertIsNone(result["prompt_tokens"])
        open_request.assert_called_once()

    @patch.dict(os.environ, {"GROQ_MODEL": "test-groq-key"})
    @patch("core.llm._open")
    def test_invalid_model_is_never_echoed_or_requested(self, open_request):
        result = smoke_provider("groq")
        self.assertFalse(result["ok"])
        self.assertIsNone(result["model"])
        self.assertEqual(result["error"]["code"], "invalid_model")
        self.assertNotIn("test-groq-key", json.dumps(result))
        open_request.assert_not_called()

    @patch.dict(os.environ, {"GROQ_API_KEY": ""})
    @patch("core.llm._open")
    def test_missing_key_reports_known_model_without_network(self, open_request):
        result = smoke_provider("groq")
        self.assertFalse(result["ok"])
        self.assertEqual(result["model"], llm.DEFAULT_GROQ_MODEL)
        self.assertEqual(result["error"]["code"], "missing_key")
        open_request.assert_not_called()

    @patch("core.llm._open")
    def test_command_outputs_json_and_fails_on_error(self, open_request):
        open_request.side_effect = http_error(401, {"error": "secret"})
        output = StringIO()
        with self.assertRaises(CommandError):
            call_command("smoke_provider", provider="groq", stdout=output)
        result = json.loads(output.getvalue())
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "authentication")
        self.assertNotIn("secret", output.getvalue())
        open_request.assert_called_once()


@override_settings(HIVORA_OWNER_USERNAME="owner")
class SmokePermissionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = get_user_model().objects.create_user(
            username="owner", is_staff=True
        )
        cls.other = get_user_model().objects.create_user(
            username="other", is_staff=True
        )

    def request(self, data, user=None):
        request = APIRequestFactory().post("/api/providers/smoke/", data, format="json")
        if user:
            force_authenticate(request, user=user)
        return ProviderSmokeView.as_view()(request)

    @patch("core.smoke_views.smoke_provider")
    def test_only_authenticated_can_trigger_a_call(self, smoke):
        self.assertIn(
            self.request({"provider": "groq"}, None).status_code, (401, 403)
        )
        smoke.assert_not_called()
        smoke.return_value = {"ok": True}
        # Other users may smoke-test their own saved keys.
        self.assertEqual(
            self.request({"provider": "groq"}, self.other).status_code, 200
        )
        self.assertEqual(
            self.request({"provider": "groq"}, self.owner).status_code, 200
        )

    @patch("core.smoke_views.smoke_provider")
    def test_bad_or_extra_fields_are_rejected(self, smoke):
        for data in (
            {},
            {"provider": "unknown"},
            {"provider": []},
            {"provider": "groq", "prompt": "arbitrary"},
        ):
            self.assertEqual(self.request(data, self.owner).status_code, 400)
        smoke.assert_not_called()

    @patch("core.smoke_views.smoke_provider", return_value={"ok": True})
    def test_real_url_and_csrf(self, smoke):
        client = APIClient(enforce_csrf_checks=True)
        path = "/api/providers/smoke/"
        self.assertEqual(client.post(path, {"provider": "auto"}).status_code, 403)
        client.force_login(self.owner)
        self.assertEqual(client.post(path, {"provider": "auto"}).status_code, 403)
        client.get("/api/auth/session/")
        self.assertEqual(
            client.post(
                path,
                {"provider": "auto"},
                HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value,
            ).status_code,
            200,
        )
        smoke.assert_called_once_with("auto", self.owner)

    @patch("core.smoke_views.smoke_provider")
    def test_busy_diagnostics_do_not_start_another_call(self, smoke):
        with _smoke_slot:
            self.assertEqual(
                self.request({"provider": "groq"}, self.owner).status_code, 429
            )
        smoke.assert_not_called()

    @patch.dict(os.environ, {"GROQ_API_KEY": "example", "GEMINI_API_KEY": "example",
                            "OPENROUTER_API_KEY": "example"}, clear=True)
    @patch("core.llm._open")
    def test_all_checks_only_accessible_keys(self, send):
        self.assertEqual(self.request({"provider": "all"}, self.other).data, {"providers": {}})
        send.side_effect = [
            http_error(403, {"error": {"message": "sensitive"}}),
            http_error(400, {"error": {"details": [{"reason": "API_KEY_INVALID"}]}}),
            groq(),
        ]
        result = self.request({"provider": "all"}, self.owner).data
        self.assertEqual(send.call_count, 3)
        self.assertEqual({k: v["status"] for k, v in result["providers"].items()},
                         {"openrouter": "access-denied", "gemini": "invalid-key", "groq": "ok"})
        for value in ("sensitive", "example", "OK"):
            self.assertNotIn(value, str(result))

    @patch.dict(os.environ, {"OPENROUTER_API_KEY": "example", "GROQ_API_KEY": "example"}, clear=True)
    @patch("core.llm._open")
    def test_auth_rejection_is_scoped_to_one_run(self, send):
        send.side_effect = [http_error(403, {}), groq(), groq(), groq()]
        keys = llm.RunCredentials({})
        for _ in range(2):
            self.assertEqual(llm.chat("s", "u", credentials=keys).provider, "groq")
        self.assertEqual(llm.chat("s", "u", credentials=llm.RunCredentials({})).provider, "openrouter")
        self.assertEqual(send.call_count, 4)

    @patch.dict(os.environ, {"GROQ_API_KEY": "example"}, clear=True)
    @patch("core.llm._open")
    def test_distinguish_quota_model_and_bad_request(self, send):
        for status, code in [(402, "quota"), (404, "model_unavailable"), (400, "http_error")]:
            send.side_effect = http_error(status, {})
            self.assertEqual(smoke_provider("groq")["error"]["code"], code)
