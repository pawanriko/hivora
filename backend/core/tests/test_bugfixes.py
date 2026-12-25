"""Bugfix regression tests (22 Dec 2026): saved keys, schedule time, MCP, chat."""

import json
import os
from datetime import datetime, time, timezone
from io import BytesIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from core import llm
from core.automation_chat import _extract_run_time
from core.models import Automation, Connector, ProviderConnection, UserProfile
from core.provider_keys import profile_context, provider_configured, saved_credentials
from core.queue import next_run_time
from core.secrets_box import key_unreadable


def chat_response(text="OK"):
    return BytesIO(json.dumps(
        {"choices": [{"finish_reason": "stop", "message": {"content": text}}]}
    ).encode())


@override_settings(HIVORA_OWNER_USERNAME="owner")
class SavedKeyTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user(
            "owner", password="pw", is_staff=True
        )
        self.client = APIClient()
        self.client.force_authenticate(self.owner)

    def save_key(self, kind="openrouter", key="sk-or-saved-key-123456"):
        return self.client.post(
            "/api/provider-connections/", {"kind": kind, "api_key": key}, format="json"
        )

    @patch.dict(os.environ, {}, clear=True)
    @patch("core.llm._open")
    def test_saved_openrouter_key_is_used_without_env(self, open_request):
        self.save_key()
        open_request.return_value = chat_response("saved works")
        result = llm.chat("s", "u", credentials=saved_credentials(self.owner))
        self.assertEqual(result.provider, "openrouter")
        self.assertEqual(result.text, "saved works")
        request = open_request.call_args.args[0]
        self.assertEqual(
            request.get_header("Authorization"), "Bearer sk-or-saved-key-123456"
        )

    @patch.dict(os.environ, {"GROQ_API_KEY": "env-groq", "OPENROUTER_API_KEY": "env-or"}, clear=True)
    @patch("core.llm._open")
    def test_hint_openrouter_tries_openrouter_first(self, open_request):
        open_request.return_value = chat_response()
        result = llm.chat("s", "u", "openrouter")
        self.assertEqual(result.provider, "openrouter")
        self.assertIn("openrouter.ai", open_request.call_args.args[0].full_url)

    @patch.dict(os.environ, {}, clear=True)
    @patch("core.llm._open")
    def test_saved_key_redacted_from_output(self, open_request):
        self.save_key()
        open_request.return_value = chat_response("echo sk-or-saved-key-123456 done")
        result = llm.chat("s", "u", credentials=saved_credentials(self.owner))
        self.assertNotIn("sk-or-saved-key-123456", result.text)
        self.assertIn("[REDACTED]", result.text)

    @patch.dict(os.environ, {}, clear=True)
    def test_health_does_not_disclose_saved_keys(self):
        self.save_key("groq", "gsk-saved-123456")
        configured = provider_configured(self.owner)
        self.assertTrue(configured["groq"])
        self.assertFalse(configured["openrouter"])
        response = APIClient().get("/api/health/")
        self.assertEqual(set(response.data), {"status", "version", "db"})

    @patch.dict(os.environ, {}, clear=True)
    @patch("core.llm._open")
    def test_connection_test_endpoint_uses_saved_key(self, open_request):
        created = self.save_key().data
        open_request.return_value = chat_response()
        response = self.client.post(
            f"/api/provider-connections/{created['id']}/test/", {}, format="json"
        )
        self.assertTrue(response.data["ok"])
        self.assertEqual(response.data["provider"], "openrouter")
        self.assertFalse(response.data["stored_only"])

    def test_coding_tool_test_is_stored_only(self):
        created = self.client.post(
            "/api/provider-connections/",
            {"kind": "claude", "api_key": "claude-key-123456"}, format="json",
        ).data
        self.assertTrue(created["stored_only"])
        response = self.client.post(
            f"/api/provider-connections/{created['id']}/test/", {}, format="json"
        )
        self.assertFalse(response.data["ok"])
        self.assertEqual(response.data["error"]["code"], "stored_only")

    def test_key_with_spaces_rejected_and_trimmed(self):
        bad = self.client.post(
            "/api/provider-connections/",
            {"kind": "groq", "api_key": "gsk has spaces"}, format="json",
        )
        self.assertEqual(bad.status_code, 400)
        ok = self.client.post(
            "/api/provider-connections/",
            {"kind": "groq", "api_key": "  gsk-clean-123456  "}, format="json",
        )
        self.assertEqual(ok.status_code, 201)

    def test_patch_kind_change_rejected(self):
        created = self.save_key().data
        response = self.client.patch(
            f"/api/provider-connections/{created['id']}/",
            {"kind": "groq"}, format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_unreadable_key_flagged(self):
        conn = ProviderConnection.objects.create(
            user=self.owner, kind="groq", api_key_encrypted="not-a-fernet-token"
        )
        self.assertTrue(key_unreadable(conn.api_key_encrypted))
        listing = self.client.get("/api/provider-connections/")
        row = next(r for r in listing.data if r["id"] == conn.pk)
        self.assertTrue(row["key_unreadable"])
        self.assertFalse(row["has_key"])
        response = self.client.post(
            f"/api/provider-connections/{conn.pk}/test/", {}, format="json"
        )
        self.assertEqual(response.data["error"]["code"], "key_unreadable")
        self.assertIn("Paste the key again", response.data["error"]["message"])

    def test_disabled_saved_key_not_used(self):
        self.save_key()
        ProviderConnection.objects.filter(user=self.owner).update(enabled=False)
        self.assertEqual(saved_credentials(self.owner), {})

    def test_profile_context_includes_answers(self):
        UserProfile.objects.create(
            user=self.owner, display_name="Pawan",
            answers={"use_case": ["Coding"], "work_type": "Student", "goal": "Exam prep"},
        )
        context = profile_context(self.owner)
        self.assertIn("Pawan", context)
        self.assertIn("Coding", context)
        self.assertIn("Exam prep", context)


@override_settings(HIVORA_OWNER_USERNAME="owner")
class ScheduleTimeTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user(
            "owner", password="pw", is_staff=True
        )
        self.client = APIClient()
        self.client.force_authenticate(self.owner)

    def test_next_run_at_ist_time_of_day(self):
        automation = Automation(
            name="x", goal="y", trigger="daily", enabled=True, run_time=time(9, 0)
        )
        # 2026-12-22 05:00 IST = 2026-12-21 23:30 UTC -> today 09:00 IST.
        from_time = datetime(2026, 12, 21, 23, 30, tzinfo=timezone.utc)
        self.assertEqual(
            next_run_time(automation, from_time=from_time),
            datetime(2026, 12, 22, 3, 30, tzinfo=timezone.utc),
        )
        # After 09:00 IST -> tomorrow.
        from_time = datetime(2026, 12, 22, 4, 0, tzinfo=timezone.utc)
        self.assertEqual(
            next_run_time(automation, from_time=from_time),
            datetime(2026, 12, 23, 3, 30, tzinfo=timezone.utc),
        )

    def test_hinglish_time_parser(self):
        cases = {
            "roz subah 9 baje summary banao": "09:00",
            "har din 9 am news": "09:00",
            "raat 10 baje report": "22:00",
            "shaam 7:30 baje": "19:30",
            "dopahar 1 baje": "13:00",
            "21:30 par chalao": "21:30",
            "roz 5 news articles lao": None,
        }
        for text, expected in cases.items():
            self.assertEqual(_extract_run_time(text), expected, text)

    @patch.dict(os.environ, {}, clear=True)
    def test_chat_create_with_time_sets_daily_9am(self):
        response = self.client.post(
            "/api/automation-chat/",
            {"message": "Roz subah 9 baje tech news ka summary banao, naam Daily Tech rakho"},
            format="json",
        )
        self.assertEqual(response.status_code, 201)
        automation = Automation.objects.get()
        self.assertEqual(automation.trigger, "daily")
        self.assertEqual(automation.run_time, time(9, 0))
        # No provider key in this test: saved disabled, not scheduled.
        self.assertFalse(automation.enabled)
        self.assertIsNone(automation.next_run_at)
        self.assertEqual(response.data["code"], "provider_key_required")
        self.assertEqual(response.data["automation"]["run_time"], "09:00")

    @patch.dict(os.environ, {}, clear=True)
    def test_chat_idempotency_no_duplicate(self):
        payload = {
            "message": "Roz exam revision notes banao, naam Revision rakho",
            "idempotency_key": "test-key-12345678",
        }
        first = self.client.post("/api/automation-chat/", payload, format="json")
        second = self.client.post("/api/automation-chat/", payload, format="json")
        self.assertEqual(first.status_code, 201)
        self.assertEqual(Automation.objects.count(), 1)
        self.assertEqual(second.data["automation"]["id"], first.data["automation"]["id"])

    def test_automation_api_run_time_roundtrip(self):
        response = self.client.post(
            "/api/automations/",
            {"name": "Morning", "goal": "News summary", "steps": [], "model": "",
             "trigger": "daily", "enabled": True, "run_time": "09:00"},
            format="json",
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["run_time"], "09:00")
        self.assertIsNotNone(response.data["next_run_at"])


@override_settings(HIVORA_OWNER_USERNAME="owner")
class McpFixTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user(
            "owner", password="pw", is_staff=True
        )
        self.client = APIClient()
        self.client.force_authenticate(self.owner)

    def make(self, **kwargs):
        defaults = {"user": self.owner, "name": "MCP", "url": "https://mcp.example.com/mcp"}
        defaults.update(kwargs)
        return Connector.objects.create(**defaults)

    @patch("core.onboarding_views._public_host", return_value=True)
    @patch("core.onboarding_views._mcp_call")
    def test_tools_list_failure_is_error_not_reachable(self, mcp_call, _host):
        from core.onboarding_views import _McpError
        mcp_call.side_effect = [
            ({"result": {}}, "s1"), ({}, "s1"),
            _McpError("MCP tools/list failed. The server did not return a valid list of tools."),
        ]
        conn = self.make()
        response = self.client.post(f"/api/connectors/{conn.pk}/test/", {}, format="json")
        self.assertEqual(response.data["status"], "error")
        self.assertIn("tools/list", response.data["last_error"])

    def test_disabled_connector_not_tested(self):
        conn = self.make(enabled=False)
        response = self.client.post(f"/api/connectors/{conn.pk}/test/", {}, format="json")
        self.assertEqual(response.data["status"], "error")
        self.assertIn("disabled", response.data["last_error"])

    def test_plugin_is_stored_only(self):
        conn = self.make(kind="plugin")
        response = self.client.post(f"/api/connectors/{conn.pk}/test/", {}, format="json")
        self.assertEqual(response.data["status"], "stored")

    @patch("core.onboarding_views._public_host", return_value=True)
    @patch("core.onboarding_views._mcp_call")
    def test_raw_exception_not_leaked(self, mcp_call, _host):
        mcp_call.side_effect = RuntimeError("secret internal detail xyz")
        conn = self.make()
        response = self.client.post(f"/api/connectors/{conn.pk}/test/", {}, format="json")
        self.assertEqual(response.data["status"], "error")
        self.assertNotIn("secret internal", response.data["last_error"])
