"""Phase 6: OpenRouter provider, Google/GitHub OAuth, automation end-to-end.

All provider/OAuth HTTP is mocked; no live keys are used.
"""

import json
import os
import secrets
from io import BytesIO, StringIO
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from core import executor, llm, queue
from core.smoke import smoke_provider


def response(data):
    return BytesIO(json.dumps(data).encode())


def openrouter_response(text="OpenRouter answer", usage=None):
    data = {"choices": [{"finish_reason": "stop", "message": {"content": text}}]}
    if usage is not None:
        data["usage"] = usage
    return response(data)


@patch.dict(os.environ, {"OPENROUTER_API_KEY": "test-openrouter-key"}, clear=True)
class OpenRouterProviderTests(TestCase):
    @patch("core.llm._open")
    def test_openrouter_request_shape_and_usage(self, open_request):
        open_request.return_value = openrouter_response(
            usage={"prompt_tokens": 11, "completion_tokens": 5}
        )
        result = llm.chat("System", "User", "openrouter")
        self.assertEqual((result.provider, result.text), ("openrouter", "OpenRouter answer"))
        self.assertEqual(result.model, "openrouter/free")
        self.assertEqual((result.prompt_tokens, result.completion_tokens), (11, 5))
        request = open_request.call_args.args[0]
        self.assertEqual(request.full_url, "https://openrouter.ai/api/v1/chat/completions")
        self.assertEqual(request.get_header("Authorization"), "Bearer " + "test-openrouter-key")
        self.assertNotIn("test-openrouter-key", request.full_url)
        body = json.loads(request.data)
        self.assertEqual(body["model"], "openrouter/free")
        self.assertEqual(body["messages"][0], {"role": "system", "content": "System"})

    @patch.dict(os.environ, {"OPENROUTER_MODEL": "vendor/model:free"})
    @patch("core.llm._open")
    def test_free_variant_model_allowed(self, open_request):
        open_request.return_value = openrouter_response()
        result = llm.chat("s", "u")
        self.assertEqual(result.model, "vendor/model:free")

    @patch.dict(os.environ, {"OPENROUTER_MODEL": "openai/gpt-5"})
    @patch("core.llm._open")
    def test_paid_model_rejected_without_request(self, open_request):
        with self.assertRaises(llm.LLMError):
            llm.chat("s", "u")
        open_request.assert_not_called()

    @patch("core.llm._open")
    def test_smoke_openrouter(self, open_request):
        open_request.return_value = openrouter_response(
            "OK", usage={"prompt_tokens": 3, "completion_tokens": 1}
        )
        result = smoke_provider("openrouter")
        self.assertTrue(result["ok"])
        self.assertEqual(result["provider"], "openrouter")
        self.assertEqual(result["model"], "openrouter/free")
        self.assertEqual(result["prompt_tokens"], 3)

    def test_smoke_auto_picks_openrouter_when_only_key(self):
        with patch("core.llm._open", return_value=openrouter_response("OK")):
            result = smoke_provider("auto")
        self.assertEqual(result["provider"], "openrouter")
        self.assertTrue(result["ok"])


@patch.dict(
    os.environ,
    {
        "GROQ_API_KEY": "",
        "GEMINI_API_KEY": "",
        "OPENROUTER_API_KEY": "test-openrouter-key",
    },
    clear=True,
)
@override_settings(HIVORA_OWNER_USERNAME="owner")
class AutomationEndToEndTests(TestCase):
    """Real API -> queue -> planner/executor, provider HTTP mocked."""

    @classmethod
    def setUpTestData(cls):
        call_command("seed_agents", stdout=StringIO())

    def setUp(self):
        self.client = APIClient()
        self.client.force_login(
            get_user_model().objects.create_user(username="owner", is_staff=True)
        )
        self.enterContext(patch("core.queue.kick_worker"))
        self.enterContext(patch("core.views.kick_worker"))

    def test_automation_run_completes_via_openrouter(self):
        plan = json.dumps(
            {
                "tasks": [
                    {
                        "agent_slug": "orchestrator",
                        "title": "Plan",
                        "instruction": "Plan it.",
                        "wave": 1,
                    },
                    {
                        "agent_slug": "researcher",
                        "title": "Research",
                        "instruction": "Research it.",
                        "wave": 2,
                    },
                ]
            }
        )
        synthesis = json.dumps(
            {"summary": "Done.", "findings": ["Finding."], "approvals": []}
        )
        replies = [
            openrouter_response(plan, {"prompt_tokens": 10, "completion_tokens": 4}),
            openrouter_response("Research output.", {"prompt_tokens": 8, "completion_tokens": 3}),
            openrouter_response(synthesis, {"prompt_tokens": 6, "completion_tokens": 2}),
        ]
        with patch("core.llm._open", side_effect=replies) as open_request:
            created = self.client.post(
                "/api/runs/", {"goal": "Research free hosting"}, format="json"
            )
            self.assertEqual(created.status_code, 201, created.content)
            run_id, token = queue.claim_next()
            executor.execute_run(run_id, token)
        self.assertEqual(open_request.call_count, 3)
        for call in open_request.call_args_list:
            self.assertIn("openrouter.ai", call.args[0].full_url)
        detail = self.client.get(f"/api/runs/{run_id}/").json()
        self.assertEqual(detail["status"], "done")
        self.assertIn("Done.", detail["final_result"])
        self.assertTrue(detail["tasks"])
        self.assertTrue(all(t["status"] == "done" for t in detail["tasks"]))


GOOGLE_ENV = {
    "GOOGLE_CLIENT_ID": "test-google-id",
    "GOOGLE_CLIENT_SECRET": "test-google-secret",
    "HIVORA_OWNER_EMAIL": "owner@example.com",
}
GITHUB_ENV = {
    "GITHUB_CLIENT_ID": "test-github-id",
    "GITHUB_CLIENT_SECRET": "test-github-secret",
    "HIVORA_OWNER_GITHUB_USERNAME": "pawanriko",
}


@override_settings(
    HIVORA_OWNER_USERNAME="owner",
    PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"],
    CACHES={
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "oauth-tests",
        }
    },
)
class OAuthTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.password = secrets.token_urlsafe(24)
        cls.owner = get_user_model().objects.create_user(
            username="owner", password=cls.password, is_staff=True
        )

    def setUp(self):
        cache.clear()
        self.client = APIClient(enforce_csrf_checks=True)

    def start(self, provider):
        response = self.client.get(f"/api/auth/oauth/{provider}/start/")
        self.assertEqual(response.status_code, 302)
        return response["Location"]

    def callback(self, provider, location, identity):
        query = parse_qs(urlsplit(location).query)
        state = query["state"][0]
        token = {"access_token": "test-token"}
        with patch(
            "core.oauth_views._exchange_code", return_value="test-token"
        ) as exchange, patch(
            "core.oauth_views._fetch_identity", return_value=("123", identity)
        ):
            response = self.client.get(
                f"/api/auth/oauth/{provider}/callback/",
                {"code": "test-code", "state": state},
            )
        exchange.assert_called_once()
        self.assertEqual(token["access_token"], "test-token")
        return response

    def test_session_reports_oauth_unconfigured_by_default(self):
        with patch.dict(os.environ, {}, clear=True):
            session = self.client.get("/api/auth/session/").json()
        self.assertEqual(session["oauth"], {"google": False, "github": False})

    def test_unconfigured_provider_redirects_to_login_with_error(self):
        with patch.dict(os.environ, {}, clear=True):
            response = self.client.get("/api/auth/oauth/google/start/")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], "/?auth_error=google")
        self.assertFalse(self.client.get("/api/auth/session/").json()["authenticated"])

    @patch.dict(os.environ, GOOGLE_ENV, clear=True)
    def test_google_owner_login(self):
        location = self.start("google")
        self.assertTrue(location.startswith("https://accounts.google.com/"))
        query = parse_qs(urlsplit(location).query)
        self.assertEqual(query["code_challenge_method"], ["S256"])
        self.assertIn("/api/auth/oauth/google/callback/", query["redirect_uri"][0])
        response = self.callback("google", location, "owner@example.com")
        self.assertEqual(response["Location"], "/")
        session = self.client.get("/api/auth/session/").json()
        self.assertTrue(session["authenticated"])
        self.assertEqual(session["username"], "owner")
        self.assertTrue(session["oauth"]["google"])
        # Logout still works after OAuth login.
        logout = self.client.post(
            "/api/auth/logout/", {}, format="json",
            HTTP_X_CSRFTOKEN=session["csrfToken"],
        )
        self.assertEqual(logout.status_code, 200)
        self.assertFalse(logout.json()["authenticated"])

    @patch.dict(os.environ, GOOGLE_ENV, clear=True)
    def test_google_member_signup(self):
        location = self.start("google")
        response = self.callback("google", location, "someone-else@example.com")
        self.assertEqual(response["Location"], "/")
        session = self.client.get("/api/auth/session/").json()
        self.assertTrue(session["authenticated"])
        self.assertFalse(session["is_owner"])

    @patch.dict(os.environ, GITHUB_ENV, clear=True)
    def test_github_owner_login_case_insensitive(self):
        location = self.start("github")
        self.assertTrue(location.startswith("https://github.com/login/oauth/authorize"))
        response = self.callback("github", location, "pawanriko")
        self.assertEqual(response["Location"], "/")
        self.assertTrue(self.client.get("/api/auth/session/").json()["authenticated"])

    @patch.dict(os.environ, GITHUB_ENV, clear=True)
    def test_github_member_signup(self):
        location = self.start("github")
        response = self.callback("github", location, "not-pawan")
        self.assertEqual(response["Location"], "/")
        session = self.client.get("/api/auth/session/").json()
        self.assertTrue(session["authenticated"])
        self.assertFalse(session["is_owner"])

    @patch.dict(os.environ, GOOGLE_ENV, clear=True)
    def test_bad_state_rejected_without_token_exchange(self):
        self.start("google")
        with patch("core.oauth_views._exchange_code") as exchange:
            response = self.client.get(
                "/api/auth/oauth/google/callback/",
                {"code": "test-code", "state": "wrong-state"},
            )
        exchange.assert_not_called()
        self.assertEqual(response["Location"], "/?auth_error=google")

    def test_owner_password_login_still_works(self):
        token = self.client.get("/api/auth/session/").json()["csrfToken"]
        response = self.client.post(
            "/api/auth/login/",
            {"username": "owner", "password": self.password},
            format="json",
            HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["authenticated"])

    def test_unauthorized_still_blocked(self):
        self.assertEqual(self.client.get("/api/runs/").status_code, 403)
        self.assertEqual(self.client.get("/api/agents/").status_code, 403)


@override_settings(HIVORA_OWNER_USERNAME="owner")
class AutomationCrudTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_agents", stdout=StringIO())

    def setUp(self):
        self.client = APIClient()
        self.client.force_login(
            get_user_model().objects.create_user(username="owner", is_staff=True)
        )
        self.enterContext(patch("core.queue.kick_worker"))
        self.enterContext(patch("core.views.kick_worker"))
        self.payload = {
            "name": "Daily brief",
            "goal": "Research free hosting options",
            "steps": ["researcher"],
            "model": "openrouter",
            "trigger": "daily",
            "enabled": True,
        }

    def create(self):
        response = self.client.post("/api/automations/", self.payload, format="json")
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()

    def test_create_list_edit_delete(self):
        created = self.create()
        self.assertEqual(created["steps"], ["researcher"])
        self.assertIsNotNone(created["next_run_at"])
        listed = self.client.get("/api/automations/").json()
        self.assertEqual([item["id"] for item in listed], [created["id"]])

        edited = self.client.patch(
            f"/api/automations/{created['id']}/",
            {
                "name": "Weekly brief",
                "goal": "Research databases",
                "steps": ["researcher", "exam-coach"],
                "model": "openrouter/free",
                "trigger": "weekly",
                "enabled": False,
            },
            format="json",
        )
        self.assertEqual(edited.status_code, 200, edited.content)
        self.assertEqual(edited.json()["name"], "Weekly brief")
        self.assertEqual(edited.json()["steps"], ["researcher", "exam-coach"])
        self.assertFalse(edited.json()["enabled"])
        self.assertIsNone(edited.json()["next_run_at"])

        deleted = self.client.delete(f"/api/automations/{created['id']}/")
        self.assertEqual(deleted.status_code, 204)
        self.assertEqual(self.client.get("/api/automations/").json(), [])

    def test_validation_rejects_bad_steps_model_and_fields(self):
        for change in (
            {"steps": ["no-such-agent"]},
            {"steps": ["orchestrator"]},
            {"steps": ["researcher", "researcher"]},
            {"model": "openai/gpt-5"},
            {"trigger": "every-minute"},
            {"name": ""},
            {"surprise": True},
        ):
            with self.subTest(change=change):
                response = self.client.post(
                    "/api/automations/", {**self.payload, **change}, format="json"
                )
                self.assertEqual(response.status_code, 400, response.content)

    def test_run_automation_end_to_end_mocked_provider(self):
        created = self.create()
        synthesis = json.dumps(
            {"summary": "Brief done.", "findings": ["F."], "approvals": []}
        )
        replies = [
            openrouter_response("Research output.", {"prompt_tokens": 5, "completion_tokens": 2}),
            openrouter_response(synthesis, {"prompt_tokens": 4, "completion_tokens": 2}),
        ]
        env = {"OPENROUTER_API_KEY": "test-openrouter-key"}
        with patch.dict(os.environ, env, clear=True), patch(
            "core.llm._open", side_effect=replies
        ) as open_request:
            started = self.client.post(
                f"/api/automations/{created['id']}/run/", {}, format="json"
            )
            self.assertEqual(started.status_code, 201, started.content)
            run_id, token = queue.claim_next()
            executor.execute_run(run_id, token)
        # Steps snapshot: no planner call, researcher + synthesis only.
        self.assertEqual(open_request.call_count, 2)
        detail = self.client.get(f"/api/runs/{run_id}/").json()
        self.assertEqual(detail["status"], "done")
        self.assertIn("Brief done.", detail["final_result"])
        automation = self.client.get(f"/api/automations/{created['id']}/").json()
        self.assertIsNotNone(automation["last_run_at"])
        self.assertIsNotNone(automation["next_run_at"])

    def test_due_automation_enqueues_once(self):
        from datetime import timedelta

        from django.utils import timezone

        from core.models import Automation, Run
        from core.queue import enqueue_due_automations

        created = self.create()
        Automation.objects.filter(pk=created["id"]).update(
            next_run_at=timezone.now() - timedelta(minutes=5)
        )
        runs = enqueue_due_automations()
        self.assertEqual(len(runs), 1)
        self.assertEqual(Run.objects.count(), 1)
        self.assertEqual(enqueue_due_automations(), [])
        self.assertEqual(Run.objects.count(), 1)

    def test_unauthorized_cannot_use_automations(self):
        self.client.logout()
        self.assertEqual(self.client.get("/api/automations/").status_code, 403)
        self.assertEqual(
            self.client.post("/api/automations/", self.payload, format="json").status_code,
            403,
        )
