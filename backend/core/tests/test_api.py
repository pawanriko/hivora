from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import override_settings
from rest_framework.test import APITestCase, APITransactionTestCase

from core.models import Agent, ApprovalItem, Run, Task
from core.queue import claim_next


@override_settings(HIVORA_OWNER_USERNAME="owner")
class PublicEndpointTests(APITestCase):
    def test_health_without_seed_data(self):
        response = self.client.get("/api/health/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ok")
        self.assertEqual(response.json()["version"], "0.14.0")

    def test_cors_preflight_only_allows_expected_origin(self):
        for origin, expected in (
            ("http://localhost:5173", "http://localhost:5173"),
            ("https://untrusted.example", None),
        ):
            with self.subTest(origin=origin):
                response = self.client.options(
                    "/api/runs/",
                    HTTP_ORIGIN=origin,
                    HTTP_ACCESS_CONTROL_REQUEST_METHOD="POST",
                    HTTP_ACCESS_CONTROL_REQUEST_HEADERS="content-type",
                )
                self.assertEqual(response.get("Access-Control-Allow-Origin"), expected)

    def test_unseeded_planner_does_not_leave_partial_data(self):
        self.client.force_login(
            get_user_model().objects.create_user(username="owner", is_staff=True)
        )
        response = self.client.post(
            "/api/runs/", {"goal": "Build a Django API"}, format="json"
        )
        self.assertEqual(response.status_code, 503)
        self.assertFalse(Run.objects.exists())
        self.assertFalse(Task.objects.exists())
        self.assertFalse(ApprovalItem.objects.exists())


@override_settings(HIVORA_OWNER_USERNAME="owner")
class RunTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_agents", stdout=StringIO())

    def setUp(self):
        self.client.force_login(
            get_user_model().objects.create_user(username="owner", is_staff=True)
        )
        self.kick = self.enterContext(patch("core.queue.kick_worker"))
        self.enterContext(patch("core.views.kick_worker"))

    def create_run(self, goal):
        response = self.client.post("/api/runs/", {"goal": goal}, format="json")
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()

    def test_agent_list_and_slug_detail_exclude_disabled_agents_and_prompts(self):
        Agent.objects.filter(slug="researcher").update(enabled=False)
        response = self.client.get("/api/agents/")
        self.assertEqual(response.status_code, 200)
        agents = response.json()
        self.assertEqual(len(agents), 7)
        self.assertNotIn("researcher", [agent["slug"] for agent in agents])
        for agent in agents:
            self.assertNotIn("system_prompt", agent)
        detail = self.client.get("/api/agents/code-builder/")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["name"], "Code Builder")
        self.assertNotIn("system_prompt", detail.json())
        self.assertEqual(self.client.get("/api/agents/researcher/").status_code, 404)

    def test_post_returns_queued_snapshot_and_defers_provider_calls(self):
        with (
            patch("core.llm.chat") as provider,
            self.captureOnCommitCallbacks(execute=True),
        ):
            data = self.create_run("  Build a Django REST API with React  ")
        self.assertEqual(data["status"], "queued")
        self.assertEqual(data["goal"], "Build a Django REST API with React")
        self.assertIsNone(data["finished_at"])
        self.assertEqual(data["final_result"], "")
        self.assertEqual(data["tasks"], [])
        self.assertEqual(data["approvals"], [])
        provider.assert_not_called()
        self.kick.assert_called()
        for key in ("active_key", "worker_token", "lease_expires_at"):
            self.assertNotIn(key, data)

    def test_missing_orchestrator_or_code_reviewer_prevents_enqueue(self):
        for slug in ("orchestrator", "code-reviewer"):
            with self.subTest(slug=slug):
                agent = Agent.objects.filter(slug=slug)
                agent.update(enabled=False)
                response = self.client.post(
                    "/api/runs/", {"goal": "Build a Django API"}, format="json"
                )
                self.assertEqual(response.status_code, 503)
                self.assertFalse(Run.objects.exists())
                agent.update(enabled=True)
        self.kick.assert_not_called()

    def test_list_and_detail_keep_runs_separate(self):
        first = self.create_run("Build a Django API")
        second = self.create_run("Prepare BCA exam notes")
        listing = self.client.get("/api/runs/")
        self.assertEqual(listing.status_code, 200)
        self.assertCountEqual(
            [row["id"] for row in listing.json()], [first["id"], second["id"]]
        )
        for run in (first, second):
            detail = self.client.get(f"/api/runs/{run['id']}/")
            self.assertEqual(detail.status_code, 200)
            self.assertEqual(detail.json(), run)

    def test_invalid_goals_create_no_runs(self):
        for body in (
            {},
            [],
            {"goal": None},
            {"goal": False},
            {"goal": "\u200b\ufeff"},
            {"goal": 123},
            {"goal": ["build"]},
            {"goal": "   \n\t"},
            {"goal": "x" * 4001},
            {"goal": "bad\x00text"},
        ):
            with self.subTest(body=str(body)[:60]):
                response = self.client.post("/api/runs/", body, format="json")
                self.assertEqual(response.status_code, 400)
        self.assertFalse(Run.objects.exists())

    def test_max_length_goal_is_accepted(self):
        goal = "x" * 4000
        self.assertEqual(self.create_run(goal)["goal"], goal)

    def test_unknown_resources(self):
        self.assertEqual(self.client.get("/api/agents/no-such-agent/").status_code, 404)
        self.assertEqual(self.client.get("/api/runs/404/").status_code, 404)
        self.assertEqual(
            self.client.post("/api/approvals/404/approve/").status_code, 404
        )


@override_settings(HIVORA_OWNER_USERNAME="owner")
class ApprovalTests(APITestCase):
    def setUp(self):
        self.client.force_login(
            get_user_model().objects.create_user(username="owner", is_staff=True)
        )
        self.run = Run.objects.create(goal="Build an app", status=Run.Status.DONE)
        self.item = ApprovalItem.objects.create(run=self.run, action="Push changes")
        self.url = f"/api/approvals/{self.item.pk}/"

    def test_approve_is_idempotent_and_cannot_be_reversed(self):
        for _ in range(2):
            response = self.client.post(self.url + "approve/")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["status"], "approved")
        self.assertEqual(self.client.post(self.url + "reject/").status_code, 409)
        self.item.refresh_from_db()
        self.assertEqual(self.item.status, "approved")

    def test_rejection_persists_in_run_detail_and_blocks_approval(self):
        self.assertEqual(self.client.post(self.url + "reject/").status_code, 200)
        self.assertEqual(self.client.post(self.url + "approve/").status_code, 409)
        detail = self.client.get(f"/api/runs/{self.run.pk}/").json()
        self.assertEqual(detail["approvals"][0]["status"], "rejected")

    def test_get_cannot_decide_an_approval(self):
        for action in ("approve", "reject"):
            self.assertEqual(self.client.get(self.url + action + "/").status_code, 405)
        self.item.refresh_from_db()
        self.assertEqual(self.item.status, "pending")


@override_settings(HIVORA_OWNER_USERNAME="owner")
class EnqueueCommitTests(APITransactionTestCase):
    def test_immediate_worker_claim_cannot_change_creation_snapshot(self):
        self.client.force_login(
            get_user_model().objects.create_user(username="owner", is_staff=True)
        )
        call_command("seed_agents", stdout=StringIO())
        # A real commit invokes this synchronous claim before the view returns.
        with patch("core.queue.kick_worker", side_effect=claim_next) as kick:
            response = self.client.post(
                "/api/runs/", {"goal": "Build a Django app"}, format="json"
            )
        kick.assert_called_once()
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["status"], "queued")
        self.assertEqual(Run.objects.get(pk=response.json()["id"]).status, "running")
