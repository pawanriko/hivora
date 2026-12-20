from io import StringIO

from django.core.management import call_command
from django.test import override_settings
from rest_framework.test import APITestCase

from core.models import Agent, ApprovalItem, Run, Task


@override_settings(STAFF_API=False)
class PublicEndpointTests(APITestCase):
    def test_health_without_seed_data(self):
        response = self.client.get("/api/health/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ok")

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
        response = self.client.post(
            "/api/runs/", {"goal": "Build a Django API"}, format="json"
        )
        self.assertEqual(response.status_code, 503)
        self.assertFalse(Run.objects.exists())
        self.assertFalse(Task.objects.exists())
        self.assertFalse(ApprovalItem.objects.exists())


@override_settings(STAFF_API=False)
class RunTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_agents", stdout=StringIO())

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

    def test_code_goal_has_ordered_work_review_and_pending_approval(self):
        data = self.create_run("Build a Django REST API with React")
        self.assertEqual(data["status"], "done")
        self.assertTrue(data["final_result"].strip())
        tasks = data["tasks"]
        self.assertEqual(tasks[0]["agent"]["slug"], "orchestrator")
        waves = {task["agent"]["slug"]: task["wave"] for task in tasks}
        self.assertLess(waves["code-builder"], waves["code-reviewer"])
        for task in tasks:
            self.assertEqual(task["status"], "done")
            self.assertTrue(task["output"].strip())
            self.assertNotIn("system_prompt", task["agent"])
        self.assertTrue(data["approvals"])
        for item in data["approvals"]:
            self.assertEqual(item["status"], "pending")
            self.assertTrue(item["action"].strip())

        run = Run.objects.get(pk=data["id"])
        self.assertLessEqual(run.created_at, run.finished_at)
        for task in run.tasks.all():
            self.assertLessEqual(run.created_at, task.started_at)
            self.assertLessEqual(task.started_at, task.finished_at)
            self.assertLessEqual(task.finished_at, run.finished_at)

    def test_exam_goal_routes_to_coach_without_code_work(self):
        data = self.create_run("Prepare BCA exam notes and PYQs for DBMS and Python")
        slugs = {task["agent"]["slug"] for task in data["tasks"]}
        self.assertIn("exam-coach", slugs)
        self.assertNotIn("code-builder", slugs)

    def test_parallel_specialists_then_review_and_separate_release_decisions(self):
        data = self.create_run("Design a UI, write React code, push and deploy it")
        waves = {task["agent"]["slug"]: task["wave"] for task in data["tasks"]}
        self.assertEqual(waves["ui-designer"], waves["code-builder"])
        self.assertLess(waves["code-builder"], waves["code-reviewer"])
        actions = [item["action"].lower() for item in data["approvals"]]
        self.assertTrue(
            any("push" in action and "deploy" not in action for action in actions)
        )
        self.assertTrue(
            any("deploy" in action and "push" not in action for action in actions)
        )
        self.assertTrue(all(item["status"] == "pending" for item in data["approvals"]))
        self.assertIn("mock", data["final_result"].lower())

    def test_substrings_do_not_trigger_unrelated_agents(self):
        data = self.create_run("Research an example of a quick reaction")
        slugs = {task["agent"]["slug"] for task in data["tasks"]}
        self.assertEqual(slugs, {"orchestrator", "researcher"})

    def test_remaining_specialist_routes(self):
        for goal, expected in (
            ("Create an Android game", {"game-dev", "code-reviewer"}),
            ("Analyze AdLens ad creatives", {"adlens-analyst"}),
            ("Design a UI mockup", {"ui-designer"}),
            ("Research free hosting options and cite sources", {"researcher"}),
            ("Build a BCA exam app", {"exam-coach", "code-builder", "code-reviewer"}),
        ):
            with self.subTest(goal=goal):
                data = self.create_run(goal)
                slugs = {task["agent"]["slug"] for task in data["tasks"]}
                self.assertTrue(expected <= slugs, slugs)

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

    def test_disabled_reviewer_cannot_be_bypassed(self):
        Agent.objects.filter(slug="code-reviewer").update(enabled=False)
        response = self.client.post(
            "/api/runs/", {"goal": "Build a Django app"}, format="json"
        )
        self.assertEqual(response.status_code, 503)
        self.assertFalse(Run.objects.exists())
        self.assertFalse(Task.objects.exists())
        self.assertFalse(ApprovalItem.objects.exists())

    def test_unknown_resources(self):
        self.assertEqual(self.client.get("/api/agents/no-such-agent/").status_code, 404)
        self.assertEqual(self.client.get("/api/runs/404/").status_code, 404)
        self.assertEqual(
            self.client.post("/api/approvals/404/approve/").status_code, 404
        )


@override_settings(STAFF_API=False)
class ApprovalTests(APITestCase):
    def setUp(self):
        self.run = Run.objects.create(goal="Build an app")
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
