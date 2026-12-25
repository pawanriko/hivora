"""Kai Builder: client, catalogue backfill, quota, routing, artifact."""

import io
import json
import os
from io import StringIO
from unittest.mock import patch
from urllib.error import HTTPError

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase, override_settings
from rest_framework.test import APIClient

from core import executor, kai, queue
from core.models import Agent, Automation, Run

NO_KEYS = {"GROQ_API_KEY": "", "GEMINI_API_KEY": "", "OPENROUTER_API_KEY": ""}
HTML = (
    "<!DOCTYPE html><html><head><title>Chai Cafe</title></head>"
    "<body><h1>Chai Cafe</h1></body></html>"
)


class FakeResponse:
    def __init__(self, payload):
        self.body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()

    def read(self, size=-1):
        return self.body if size < 0 else self.body[:size]

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def http_error(code):
    return HTTPError("https://kai.example", code, "error", {}, io.BytesIO(b"{}"))


@patch.dict(os.environ, {"KAI_SERVICE_TOKEN": "test-service-token"}, clear=False)
class KaiClientTests(SimpleTestCase):
    def test_unset_token_fails_closed_owner_detail_public_generic(self):
        with patch.dict(os.environ, {"KAI_SERVICE_TOKEN": ""}):
            with self.assertRaises(kai.KaiError) as owner_error:
                kai.build_website("Ek website banao", owner=True)
            self.assertIn("KAI_SERVICE_TOKEN", str(owner_error.exception))
            self.assertIn("both Render services", str(owner_error.exception))
            with self.assertRaises(kai.KaiError) as public_error:
                kai.build_website("Ek website banao", owner=False)
            self.assertIn("temporarily unavailable", str(public_error.exception))
            self.assertNotIn("KAI_SERVICE_TOKEN", str(public_error.exception))

    def test_success_pings_then_posts_with_bearer_and_extracts_html(self):
        calls = []

        def fake_open(request, timeout=None):
            calls.append(request)
            if request.full_url.endswith("/api/ping/"):
                return FakeResponse(b"ok")
            return FakeResponse(
                {"reply": f"Here you go:\n```html\n{HTML}\n```",
                 "model": "some-model", "provider": "groq"}
            )

        with patch.object(kai, "_open", fake_open):
            build = kai.build_website("Chai cafe website banao", owner=False)
        self.assertEqual(build.html, HTML)
        self.assertIn("Chai Cafe", build.summary)
        self.assertEqual(build.model, "some-model")
        self.assertTrue(calls[0].full_url.endswith("/api/ping/"))
        post = calls[1]
        self.assertTrue(post.full_url.endswith("/api/service/chat/"))
        self.assertEqual(post.headers["Authorization"], "Bearer test-service-token")
        payload = json.loads(post.data)
        self.assertIn("Chai cafe website banao", payload["message"])
        self.assertIn("single-file", payload["system"].lower() + "single-file")

    def test_cold_start_503_retries_once(self):
        attempts = {"posts": 0}

        def fake_open(request, timeout=None):
            if request.full_url.endswith("/api/ping/"):
                return FakeResponse(b"ok")
            attempts["posts"] += 1
            if attempts["posts"] == 1:
                raise http_error(503)
            return FakeResponse({"reply": HTML})

        with patch.object(kai, "_open", fake_open), patch.object(kai.time, "sleep"):
            build = kai.build_website("Website banao")
        self.assertEqual(build.html, HTML)
        self.assertEqual(attempts["posts"], 2)

    def test_auth_error_owner_detail_public_generic(self):
        def fake_open(request, timeout=None):
            if request.full_url.endswith("/api/ping/"):
                return FakeResponse(b"ok")
            raise http_error(401)

        with patch.object(kai, "_open", fake_open):
            with self.assertRaises(kai.KaiError) as owner_error:
                kai.build_website("Website banao", owner=True)
            self.assertIn("HTTP 401", str(owner_error.exception))
            with self.assertRaises(kai.KaiError) as public_error:
                kai.build_website("Website banao", owner=False)
            self.assertNotIn("401", str(public_error.exception))

    def test_no_html_and_oversize_are_clear_errors(self):
        with patch.object(
            kai, "_open",
            lambda request, timeout=None: FakeResponse({"reply": "Sorry, no site."}),
        ):
            with self.assertRaises(kai.KaiError) as error:
                kai.build_website("Website banao")
            self.assertIn("did not return a complete website", str(error.exception))

        big = "<!DOCTYPE html><html><body>" + "x" * (kai.MAX_ARTIFACT_BYTES + 1) + "</body></html>"
        with patch.object(
            kai, "_open",
            lambda request, timeout=None: FakeResponse({"reply": big}),
        ):
            with self.assertRaises(kai.KaiError) as error:
                kai.build_website("Website banao")
            self.assertIn("too large", str(error.exception))

    def test_base_url_must_be_fixed_https(self):
        for bad in ("http://kai.example", "https://127.0.0.1", "https://user:pw@kai.example"):
            with self.subTest(bad=bad), patch.dict(os.environ, {"KAI_BASE_URL": bad}):
                with self.assertRaises(kai.KaiError):
                    kai.base_url(owner=True)
        with patch.dict(os.environ, {"KAI_BASE_URL": "https://kai.example/"}):
            self.assertEqual(kai.base_url(), "https://kai.example")


@override_settings(HIVORA_OWNER_USERNAME="owner")
class KaiWorkspaceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_agents", stdout=StringIO())
        cls.owner = get_user_model().objects.create_user(
            username="owner", is_staff=True
        )
        cls.alice = get_user_model().objects.create_user(username="alice")

    def setUp(self):
        self.client = APIClient()
        self.client.force_authenticate(self.alice)

    def test_existing_member_catalogue_backfills_kai_builder(self):
        # Simulate a pre-Kai catalogue: only one built-in row exists.
        Agent.objects.create(
            member=self.alice, slug="researcher", name="Researcher",
            role="Research analyst", description="Old row",
            system_prompt="Old prompt", icon="search", color="#0369A1",
        )
        slugs = set(Agent.for_user(self.alice).values_list("slug", flat=True))
        self.assertIn("kai-builder", slugs)
        self.assertEqual(len(slugs), 9)
        kai_agent = Agent.for_user(self.alice).get(slug="kai-builder")
        self.assertIn("kai-ai-02i0.onrender.com", kai_agent.description)
        # A disabled Kai Builder is never resurrected by the backfill.
        Agent.for_user(self.alice).filter(slug="kai-builder").update(enabled=False)
        Agent.for_user(self.alice)
        self.assertFalse(
            Agent.for_user(self.alice).get(slug="kai-builder").enabled
        )

    @patch.dict(os.environ, NO_KEYS, clear=True)
    def test_kai_only_run_needs_no_provider_key_and_stores_artifact(self):
        run = queue.enqueue_run(
            "Ek website banao mere cafe ke liye",
            user=self.alice, steps=["kai-builder"],
        )
        run_id, token = queue.claim_next()
        self.assertEqual(run_id, run.pk)
        build = kai.KaiBuild(html=HTML, summary="Chai Cafe site ready.")
        with patch("core.kai.build_website", return_value=build) as kai_call, \
                patch("core.llm.chat") as llm_call:
            executor.execute_run(run_id, token)
        llm_call.assert_not_called()
        self.assertFalse(kai_call.call_args.kwargs["owner"])
        run.refresh_from_db()
        self.assertEqual(run.status, Run.Status.DONE)
        self.assertIn("Chai Cafe site ready", run.final_result)
        self.assertIn("kai-ai-02i0.onrender.com", run.final_result)
        task = run.tasks.get(agent__slug="kai-builder")
        self.assertEqual(task.artifact_kind, "html")
        self.assertEqual(task.artifact_text, HTML)
        self.assertLessEqual(len(task.output), 16_000)
        detail = self.client.get(f"/api/runs/{run.pk}/").json()
        kai_task = next(
            t for t in detail["tasks"] if t["agent"]["slug"] == "kai-builder"
        )
        self.assertEqual(kai_task["artifact"], {"kind": "html", "html": HTML})
        exported = self.client.get(f"/api/runs/{run.pk}/export/?format=md")
        self.assertIn("Artifact: html", exported.content.decode())

    @patch.dict(os.environ, NO_KEYS, clear=True)
    def test_mixed_and_goal_only_runs_still_preflight_provider_key(self):
        with self.assertRaises(queue.ProviderKeyRequired):
            queue.enqueue_run(
                "Research karke website banao", user=self.alice,
                steps=["researcher", "kai-builder"],
            )
        with self.assertRaises(queue.ProviderKeyRequired):
            queue.enqueue_run("Summarize my notes", user=self.alice)

    @patch.dict(os.environ, NO_KEYS, clear=True)
    def test_kai_failure_is_graceful_and_on_the_task(self):
        run = queue.enqueue_run(
            "Website banao", user=self.alice, steps=["kai-builder"]
        )
        run_id, token = queue.claim_next()
        error = kai.KaiError("Kai Builder is temporarily unavailable.")
        with patch("core.kai.build_website", side_effect=error):
            with self.assertRaises(kai.KaiError):
                executor.execute_run(run_id, token)
        task = run.tasks.get(agent__slug="kai-builder")
        self.assertIn("temporarily unavailable", task.output)
        self.assertEqual(task.artifact_text, "")

    def test_daily_quota_blocks_public_user_not_owner(self):
        for index in range(kai.DAILY_LIMIT):
            Run.objects.create(
                user=self.alice, goal=f"Website {index}",
                steps_snapshot=["kai-builder"], status=Run.Status.DONE,
            )
        with self.assertRaises(kai.KaiQuotaExceeded):
            queue.enqueue_run(
                "Ek aur website banao", user=self.alice, steps=["kai-builder"]
            )
        response = self.client.post(
            "/api/automation-chat/",
            {"message": "Ek website banao mere cafe ke liye"},
            format="json",
        )
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.json()["code"], "kai_daily_quota")
        # Owner is unlimited.
        for index in range(kai.DAILY_LIMIT + 1):
            Run.objects.create(
                user=self.owner, goal=f"Owner website {index}",
                steps_snapshot=["kai-builder"], status=Run.Status.DONE,
            )
        run = queue.enqueue_run(
            "Owner website banao", user=self.owner, steps=["kai-builder"]
        )
        self.assertEqual(run.steps_snapshot, ["kai-builder"])

    @patch.dict(os.environ, NO_KEYS, clear=True)
    def test_chat_direct_build_enqueues_kai_run_idempotently(self):
        payload = {
            "message": "Ek website banao mere cafe ke liye",
            "idempotency_key": "chat-build-1234",
        }
        first = self.client.post("/api/automation-chat/", payload, format="json")
        self.assertEqual(first.status_code, 201, first.content)
        data = first.json()
        self.assertEqual(data["kind"], "run")
        self.assertIsNone(data["automation"])
        self.assertEqual(data["run"]["status"], "queued")
        run = Run.objects.get(pk=data["run"]["id"])
        self.assertEqual(run.steps_snapshot, ["kai-builder"])
        self.assertEqual(run.user, self.alice)
        retry = self.client.post("/api/automation-chat/", payload, format="json")
        self.assertEqual(retry.json()["run"]["id"], run.pk)
        self.assertEqual(Run.objects.filter(user=self.alice).count(), 1)
        self.assertFalse(Automation.objects.exists())

    @patch.dict(os.environ, NO_KEYS, clear=True)
    def test_chat_scheduled_build_creates_kai_automation_enabled_without_key(self):
        response = self.client.post(
            "/api/automation-chat/",
            {"message": "Roz subah 9 baje ek fresh website banao cafe ke liye"},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        automation = response.json()["automation"]
        self.assertEqual(automation["steps"], ["kai-builder"])
        self.assertEqual(automation["trigger"], "daily")
        self.assertTrue(automation["enabled"])
        self.assertFalse(Run.objects.exists())

    @patch.dict(os.environ, NO_KEYS, clear=True)
    def test_chat_build_question_is_answered_not_built(self):
        response = self.client.post(
            "/api/automation-chat/",
            {"message": "How do I build a website for my cafe?"},
            format="json",
        )
        self.assertEqual(response.json()["kind"], "answer")
        self.assertFalse(Run.objects.exists())
        self.assertFalse(Automation.objects.exists())

    @patch.dict(os.environ, NO_KEYS, clear=True)
    def test_kai_only_automation_api_create_stays_enabled_without_key(self):
        response = self.client.post(
            "/api/automations/",
            {
                "name": "Daily site", "goal": "Roz ek fresh website banao",
                "steps": ["kai-builder"], "trigger": "daily",
                "run_time": "09:00", "enabled": True,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertTrue(response.json()["enabled"])
        self.assertNotIn("warning", response.json())

    @patch.dict(os.environ, NO_KEYS, clear=True)
    def test_daily_website_builder_crew_clones_daily_kai_automation(self):
        response = self.client.post(
            "/api/templates/daily-website-builder/clone/", {}, format="json"
        )
        self.assertEqual(response.status_code, 201, response.content)
        saved = response.json()
        self.assertEqual(saved["name"], "Daily Website Builder")
        self.assertEqual(saved["steps"], ["kai-builder"])
        self.assertEqual(saved["trigger"], "daily")
        self.assertEqual(saved["run_time"], "09:00")
        self.assertTrue(saved["enabled"])
        self.assertIsNotNone(saved["next_run_at"])
