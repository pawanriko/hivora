"""Automation chat: create/edit by instruction, provider or local parser.

All provider HTTP is mocked; no live keys are used. The local parser is
exercised with every provider key blanked out.
"""

import json
import os
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from core.llm import ChatResult, LLMError
from core.models import AuditEntry, Automation

NO_KEYS = {"GROQ_API_KEY": "", "GEMINI_API_KEY": "", "OPENROUTER_API_KEY": ""}


@override_settings(HIVORA_OWNER_USERNAME="owner")
class AutomationChatTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_agents", stdout=StringIO())

    def setUp(self):
        self.client = APIClient()
        self.client.force_login(
            get_user_model().objects.create_user(username="owner", is_staff=True)
        )

    def chat(self, message, automation_id=None):
        payload = {"message": message}
        if automation_id is not None:
            payload["automation_id"] = automation_id
        return self.client.post("/api/automation-chat/", payload, format="json")

    @patch.dict(os.environ, NO_KEYS, clear=True)
    def test_english_examples_create_edit_and_clarify(self):
        reply = self.chat("Create weekly database study notes with Exam Coach").json()
        self.assertEqual(reply["automation"]["steps"], ["exam-coach"])
        self.assertEqual(reply["automation"]["trigger"], "weekly")
        pk = reply["automation"]["id"]
        updated = self.chat("Rename to Morning Brief", pk).json()
        self.assertEqual(updated["automation"]["name"], "Morning Brief")
        self.assertIn("Updated", updated["reply"])
        self.assertIn("What would you like", self.chat("hi", pk).json()["reply"])
        self.assertIn("What should", self.chat("hi").json()["reply"])

    @patch.dict(os.environ, NO_KEYS, clear=True)
    def test_local_create_hinglish_daily_with_name_and_agent(self):
        response = self.chat(
            "Roz subah tech news ka summary banao with Researcher, "
            "naam Daily Tech rakho"
        )
        self.assertEqual(response.status_code, 201)
        data = response.json()
        self.assertEqual(data["mode"], "local-parser")
        self.assertIsNone(data["provider"])
        self.assertEqual(data["action"], "created")
        self.assertIn("local parser", data["reply"])
        self.assertIn("Created “Daily Tech”", data["reply"])
        automation = data["automation"]
        self.assertEqual(automation["name"], "Daily Tech")
        self.assertEqual(automation["trigger"], "daily")
        self.assertEqual(automation["steps"], ["researcher"])
        # No provider key: created disabled with a clear warning instead
        # of scheduling runs that can only fail.
        self.assertFalse(automation["enabled"])
        self.assertIsNone(automation["next_run_at"])
        self.assertEqual(data["code"], "provider_key_required")
        self.assertIn("Connect a free provider key", data["reply"])
        self.assertTrue(Automation.objects.filter(pk=automation["id"]).exists())
        self.assertTrue(
            AuditEntry.objects.filter(event="automation_created").exists()
        )

    @patch.dict(os.environ, NO_KEYS, clear=True)
    def test_local_create_hourly_and_weekly_keywords(self):
        hourly = self.chat("Har ghante server health report banao")
        self.assertEqual(hourly.json()["automation"]["trigger"], "hourly")
        weekly = self.chat("Create a weekly automation to revise DBMS notes")
        self.assertEqual(weekly.json()["automation"]["trigger"], "weekly")

    @patch.dict(os.environ, NO_KEYS, clear=True)
    def test_local_edit_rename_trigger_disable_and_steps(self):
        created = self.chat(
            "Roz tech news summary banao with Researcher, naam Daily Tech rakho"
        ).json()["automation"]

        renamed = self.chat("Naam badal ke Morning Brief kar do", created["id"])
        self.assertEqual(renamed.status_code, 200)
        self.assertEqual(renamed.json()["action"], "updated")
        self.assertEqual(renamed.json()["automation"]["name"], "Morning Brief")
        self.assertTrue(any("name" in c for c in renamed.json()["changes"]))

        retriggered = self.chat("Har ghante chala do", created["id"])
        self.assertEqual(retriggered.json()["automation"]["trigger"], "hourly")

        stepped = self.chat("Code Reviewer add karo", created["id"])
        self.assertEqual(
            stepped.json()["automation"]["steps"], ["researcher", "code-reviewer"]
        )
        unstepped = self.chat("Researcher hatao", created["id"])
        self.assertEqual(unstepped.json()["automation"]["steps"], ["code-reviewer"])

        disabled = self.chat("Band karo", created["id"])
        self.assertFalse(disabled.json()["automation"]["enabled"])
        self.assertIsNone(disabled.json()["automation"]["next_run_at"])
        enabled = self.chat("Chalu karo", created["id"])
        # Enabling without a provider key keeps it disabled, with a warning.
        self.assertFalse(enabled.json()["automation"]["enabled"])
        self.assertEqual(enabled.json()["code"], "provider_key_required")

        goal = self.chat(
            "Goal badal ke: weekly DBMS revision notes with practice questions",
            created["id"],
        )
        self.assertIn("DBMS revision", goal.json()["automation"]["goal"])

    @patch.dict(os.environ, {"GROQ_API_KEY": "test-key"}, clear=True)
    def test_provider_create_via_mocked_chain(self):
        spec = {
            "action": "create",
            "reply": "Done — weekly exam revision automation bana diya.",
            "name": "Exam Revision",
            "goal": "Prepare short DBMS revision notes and practice questions",
            "steps": ["exam-coach"],
            "trigger": "weekly",
            "model": "groq",
            "enabled": True,
            "changes": ["name: Exam Revision", "trigger: weekly"],
        }
        with patch(
            "core.llm.chat",
            return_value=ChatResult(
                text=json.dumps(spec), provider="groq", latency_ms=5,
                model="openai/gpt-oss-20b",
            ),
        ) as provider:
            response = self.chat("Har hafte DBMS revision ka automation banao")
        self.assertEqual(response.status_code, 201)
        data = response.json()
        self.assertEqual(data["mode"], "provider")
        self.assertEqual(data["provider"], "groq")
        self.assertEqual(data["model"], "openai/gpt-oss-20b")
        self.assertEqual(data["automation"]["name"], "Exam Revision")
        self.assertEqual(data["automation"]["steps"], ["exam-coach"])
        # The provider saw the agent catalogue, not any credential.
        sent = provider.call_args.args[1]
        self.assertIn("exam-coach", sent)
        self.assertNotIn("test-key", sent)

    @patch.dict(os.environ, {"GROQ_API_KEY": "test-key"}, clear=True)
    def test_provider_failure_falls_back_to_local_parser_labelled(self):
        with patch("core.llm.chat", side_effect=LLMError("unavailable")):
            response = self.chat("Roz tech news summary banao")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["mode"], "local-parser")
        self.assertIn("local parser", response.json()["reply"])

    @patch.dict(os.environ, {"GROQ_API_KEY": "test-key"}, clear=True)
    def test_provider_paid_model_rejected_no_create(self):
        spec = {
            "action": "create", "reply": "ok", "name": "Pricey",
            "goal": "Summarize news", "steps": [], "trigger": "daily",
            "model": "openai/gpt-5", "enabled": True, "changes": [],
        }
        with patch(
            "core.llm.chat",
            return_value=ChatResult(text=json.dumps(spec), provider="groq",
                                    latency_ms=5, model="openai/gpt-oss-20b"),
        ):
            response = self.chat("Roz news summary banao")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Automation.objects.count(), 0)

    @patch.dict(os.environ, NO_KEYS, clear=True)
    def test_paid_model_instruction_and_credential_rejected(self):
        paid = self.chat("Roz news summary banao, model gpt-5 use karo")
        self.assertEqual(paid.status_code, 400)
        credential = self.chat(
            "Roz news summary banao api_key: sk-1234567890abcdefghij"
        )
        self.assertEqual(credential.status_code, 400)
        self.assertNotIn("sk-1234567890", credential.content.decode())
        self.assertEqual(Automation.objects.count(), 0)

    @patch.dict(os.environ, NO_KEYS, clear=True)
    def test_unclear_instruction_asks_and_creates_nothing(self):
        for message in ("Automation banao", "hi", "Band karo"):
            response = self.chat(message)
            self.assertEqual(response.status_code, 200, message)
            self.assertEqual(response.json()["action"], "clarify")
            self.assertIsNone(response.json()["automation"])
        self.assertEqual(Automation.objects.count(), 0)

    @patch.dict(os.environ, NO_KEYS, clear=True)
    def test_unclear_edit_asks_and_changes_nothing(self):
        created = self.chat("Roz tech news summary banao").json()["automation"]
        response = self.chat("Kuch acha sa kar do isme", created["id"])
        self.assertEqual(response.json()["action"], "clarify")
        automation = Automation.objects.get(pk=created["id"])
        self.assertEqual(automation.trigger, "daily")

    def test_unauthorized_blocked(self):
        anonymous = APIClient()
        response = anonymous.post(
            "/api/automation-chat/",
            {"message": "Roz tech news summary banao"},
            format="json",
        )
        self.assertIn(response.status_code, (401, 403))
        self.assertEqual(Automation.objects.count(), 0)

    def test_non_owner_gets_own_workspace(self):
        other = APIClient()
        other.force_login(
            get_user_model().objects.create_user(username="intruder", is_staff=True)
        )
        response = other.post(
            "/api/automation-chat/",
            {"message": "Roz tech news summary banao"},
            format="json",
        )
        self.assertEqual(response.status_code, 201)
        automation = Automation.objects.get()
        self.assertEqual(automation.user.username, "intruder")

    @patch.dict(os.environ, NO_KEYS, clear=True)
    def test_bad_payloads_rejected(self):
        self.assertEqual(self.chat("").status_code, 400)
        self.assertEqual(
            self.client.post(
                "/api/automation-chat/",
                {"message": "Roz news banao", "automation_id": "x"},
                format="json",
            ).status_code,
            400,
        )
        self.assertEqual(self.chat("Roz news banao", 999999).status_code, 404)
        self.assertEqual(
            self.client.post(
                "/api/automation-chat/",
                {"message": "Roz news banao", "surprise": True},
                format="json",
            ).status_code,
            400,
        )
