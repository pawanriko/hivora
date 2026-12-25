"""Provider-key preflight gate, usage accounting and creation throttles.

A user without a usable provider key (saved in-app key, or server env
keys for the owner only) must not be able to queue runs that can only
fail, and missing-key attempts must not count as provider calls.
"""

import json
import os
from datetime import timedelta
from io import BytesIO, StringIO
from unittest.mock import patch
from urllib.error import HTTPError

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from core import executor, llm
from core.llm import ChatResult
from core.models import Automation, Run, Task
from core.queue import claim_next, enqueue_due_automations
from core.views import PostUserRateThrottle

NO_KEYS = {"GROQ_API_KEY": "", "GEMINI_API_KEY": "", "OPENROUTER_API_KEY": ""}


@override_settings(HIVORA_OWNER_USERNAME="owner")
class RunGateTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_agents", stdout=StringIO())

    def setUp(self):
        self.owner = get_user_model().objects.create_user(
            username="owner", is_staff=True
        )
        self.bob = get_user_model().objects.create_user(username="bob")
        self.client = APIClient()
        self.enterContext(patch("core.queue.kick_worker"))
        self.enterContext(patch("core.views.kick_worker"))

    def as_bob_with_saved_key(self):
        self.client.force_authenticate(self.bob)
        response = self.client.post(
            "/api/provider-connections/",
            {"kind": "groq", "api_key": "gsk-bob-saved-key"},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)

    def test_public_user_without_key_cannot_queue_run(self):
        # Server env keys exist in tests but belong to the owner only.
        self.client.force_authenticate(self.bob)
        response = self.client.post(
            "/api/runs/", {"goal": "Prepare study notes"}, format="json"
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data["code"], "provider_key_required")
        self.assertEqual(response.data["detail"], llm.PROVIDER_KEY_REQUIRED_MESSAGE)
        self.assertFalse(Run.objects.exists())

    @patch.dict(os.environ, NO_KEYS, clear=True)
    def test_owner_without_any_key_cannot_queue_run(self):
        self.client.force_authenticate(self.owner)
        response = self.client.post(
            "/api/runs/", {"goal": "Prepare study notes"}, format="json"
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data["code"], "provider_key_required")
        self.assertFalse(Run.objects.exists())

    def test_public_user_with_saved_key_can_queue_run(self):
        self.as_bob_with_saved_key()
        response = self.client.post(
            "/api/runs/", {"goal": "Prepare study notes"}, format="json"
        )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(Run.objects.get().user, self.bob)

    def test_rerun_without_key_is_refused(self):
        original = Run.objects.create(user=self.bob, goal="Old goal")
        self.client.force_authenticate(self.bob)
        response = self.client.post(
            f"/api/runs/{original.pk}/rerun/", {}, format="json"
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data["code"], "provider_key_required")
        self.assertEqual(Run.objects.count(), 1)

    def test_automation_create_without_key_saved_disabled_with_warning(self):
        self.client.force_authenticate(self.bob)
        response = self.client.post(
            "/api/automations/",
            {
                "name": "Daily notes",
                "goal": "Summarise tech news",
                "steps": [],
                "model": "auto",
                "trigger": "daily",
                "enabled": True,
                "run_time": "09:00",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        # model="auto" is accepted as the default provider chain.
        self.assertEqual(response.data["model"], "")
        self.assertFalse(response.data["enabled"])
        self.assertIsNone(response.data["next_run_at"])
        self.assertEqual(response.data["code"], "provider_key_required")
        self.assertIn("Connect a free provider key", response.data["warning"])
        automation = Automation.objects.get()
        self.assertFalse(automation.enabled)
        self.assertIsNone(automation.next_run_at)

        # Enabling it again without a key keeps it disabled, with a warning.
        patched = self.client.patch(
            f"/api/automations/{automation.pk}/",
            {"enabled": True},
            format="json",
        )
        self.assertEqual(patched.status_code, 200, patched.content)
        self.assertFalse(patched.data["enabled"])
        self.assertEqual(patched.data["code"], "provider_key_required")

    def test_automation_manual_run_without_key_is_refused(self):
        automation = Automation.objects.create(
            user=self.bob, name="Notes", goal="Summarise tech news"
        )
        self.client.force_authenticate(self.bob)
        response = self.client.post(
            f"/api/automations/{automation.pk}/run/", {}, format="json"
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data["code"], "provider_key_required")
        self.assertFalse(Run.objects.exists())

    def test_due_automation_without_key_skips_slot_without_run(self):
        automation = Automation.objects.create(
            user=self.bob,
            name="Daily notes",
            goal="Summarise tech news",
            trigger=Automation.Trigger.DAILY,
            enabled=True,
            next_run_at=timezone.now() - timedelta(minutes=5),
        )
        created = enqueue_due_automations()
        self.assertEqual(created, [])
        self.assertFalse(Run.objects.exists())
        automation.refresh_from_db()
        # Slot consumed, automation stays enabled for when a key arrives.
        self.assertTrue(automation.enabled)
        self.assertGreater(automation.next_run_at, timezone.now())

    def test_executor_preflight_fails_fast_without_counting_usage(self):
        Run.objects.create(user=self.bob, goal="Prepare study notes")
        run_id, token = claim_next()
        with self.assertRaises(llm.LLMError) as caught:
            executor.execute_run(run_id, token)
        self.assertEqual(caught.exception.code, "provider_key_required")
        self.assertEqual(str(caught.exception), llm.PROVIDER_KEY_REQUIRED_MESSAGE)
        run = Run.objects.get(pk=run_id)
        self.assertEqual(run.usage_calls, 0)
        self.assertFalse(Task.objects.filter(run=run).exists())

    def test_account_ignores_zero_call_failures_but_counts_receipts(self):
        run = Run.objects.create(user=self.owner, goal="Prepare study notes")
        run_id, token = claim_next()
        from core.models import Agent

        task = Task.objects.create(
            run=run, agent=Agent.objects.get(slug="orchestrator"), title="Plan"
        )
        credentials = llm.RunCredentials({})
        executor._account(
            run_id,
            token,
            task,
            llm.LLMError(
                llm.PROVIDER_KEY_REQUIRED_MESSAGE,
                code=llm.PROVIDER_KEY_REQUIRED_CODE,
            ),
            credentials,
        )
        run.refresh_from_db()
        task.refresh_from_db()
        self.assertEqual((run.usage_calls, task.usage_calls), (0, 0))

        executor._account(
            run_id,
            token,
            task,
            llm.LLMError("All providers unavailable (groq: HTTP 429).", usage=((3, 2),)),
            credentials,
        )
        run.refresh_from_db()
        self.assertEqual(run.usage_calls, 1)
        self.assertEqual((run.prompt_tokens, run.completion_tokens), (3, 2))

    def test_chat_create_accepts_auto_model_from_provider_spec(self):
        self.as_bob_with_saved_key()
        spec = {
            "action": "create",
            "reply": "Created it.",
            "name": "Daily notes",
            "goal": "Summarise tech news",
            "steps": [],
            "trigger": "daily",
            "model": "auto",
            "enabled": True,
            "run_time": "09:00",
            "changes": [],
        }
        with patch(
            "core.llm.chat",
            return_value=ChatResult(
                text=json.dumps(spec), provider="groq", latency_ms=1,
                model=llm.DEFAULT_GROQ_MODEL,
            ),
        ):
            response = self.client.post(
                "/api/automation-chat/",
                {"message": "Roz subah 9 baje tech news summary banao"},
                format="json",
            )
        self.assertEqual(response.status_code, 201, response.content)
        automation = Automation.objects.get()
        self.assertEqual(automation.model, "")
        self.assertTrue(automation.enabled)
        self.assertIsNotNone(automation.next_run_at)


class MissingKeyMessageTests(TestCase):
    @patch("core.llm._open")
    def test_mixed_failures_humanise_missing_keys(self, open_request):
        open_request.side_effect = HTTPError(
            "https://api.groq.com/openai/v1/chat/completions",
            429,
            "rate limited",
            {},
            BytesIO(b'{"error": {"code": "rate_limit"}}'),
        )
        with patch("core.llm.time.sleep"):
            with self.assertRaises(llm.LLMError) as caught:
                llm.chat(
                    "s",
                    "u",
                    credentials={"groq": {"key": "gsk-test", "model": ""}},
                    allow_env_keys=False,
                )
        message = str(caught.exception)
        self.assertIn("openrouter: no key connected", message)
        self.assertIn("gemini: no key connected", message)
        self.assertNotIn("missing_key", message)
        self.assertNotIn("key not configured", message)


@override_settings(HIVORA_OWNER_USERNAME="owner")
class CreationThrottleTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_agents", stdout=StringIO())

    def setUp(self):
        self.bob = get_user_model().objects.create_user(username="bob")
        self.client = APIClient()
        self.client.force_authenticate(self.bob)
        self.enterContext(patch("core.queue.kick_worker"))
        self.enterContext(patch("core.views.kick_worker"))
        response = self.client.post(
            "/api/provider-connections/",
            {"kind": "groq", "api_key": "gsk-bob-saved-key"},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)

    def test_run_creation_throttled_per_user_reads_are_not(self):
        rates = {"run_create": "2/min", "automation_create": "30/min",
                 "automation_chat": "30/min"}
        with patch.object(PostUserRateThrottle, "THROTTLE_RATES", rates):
            for index in range(2):
                response = self.client.post(
                    "/api/runs/", {"goal": f"Goal {index}"}, format="json"
                )
                self.assertEqual(response.status_code, 201, response.content)
            throttled = self.client.post(
                "/api/runs/", {"goal": "Goal 3"}, format="json"
            )
            self.assertEqual(throttled.status_code, 429)
            self.assertEqual(Run.objects.count(), 2)
            # Reads stay unthrottled even after the creation budget is spent.
            self.assertEqual(self.client.get("/api/runs/").status_code, 200)

    def test_throttle_rates_configured_for_creation_scopes(self):
        rates = settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]
        for scope in ("run_create", "automation_create", "automation_chat"):
            self.assertIn(scope, rates)


class SecurityHeaderTests(TestCase):
    def test_csp_header_is_enforced_and_restrictive(self):
        response = APIClient().get("/api/health/")
        csp = response.headers["Content-Security-Policy"]
        self.assertIn("default-src 'self'", csp)
        self.assertIn("script-src 'self'", csp)
        self.assertIn("connect-src 'self'", csp)
        self.assertIn("object-src 'none'", csp)
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertNotIn("Content-Security-Policy-Report-Only", response.headers)

    def test_csrf_cookie_is_httponly(self):
        self.assertTrue(settings.CSRF_COOKIE_HTTPONLY)
        response = APIClient().get("/api/auth/session/")
        cookie = response.cookies["csrftoken"]
        self.assertTrue(cookie["httponly"])
        # The frontend still receives the token in the session JSON.
        self.assertTrue(response.json()["csrfToken"])
