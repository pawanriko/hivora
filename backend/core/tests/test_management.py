import secrets
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import override_settings
from rest_framework.test import APITestCase

from core.models import Agent, ApprovalItem, Run, Task

MANAGE = "/api/agents/manage/"
CUSTOM = {
    "slug": "proof-reader",
    "name": "Proofreader",
    "role": "Editor",
    "description": "Checks grammar and style.",
    "system_prompt": "Read the user's text. Return concise feedback on grammar and style.",
}


@override_settings(HIVORA_OWNER_USERNAME="owner")
class ManagementTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_agents", stdout=StringIO())
        cls.owner = get_user_model().objects.create_user(
            username="owner", is_staff=True
        )

    def setUp(self):
        self.client.force_login(self.owner)
        self.kick = self.enterContext(patch("core.queue.kick_worker"))
        self.enterContext(patch("core.views.kick_worker"))

    def test_create_edit_disable_and_reenable_without_exposing_the_prompt(self):
        response = self.client.post(MANAGE, CUSTOM, format="json")
        self.assertEqual(response.status_code, 201, response.content)
        saved = response.json()
        self.assertEqual(saved["model"], "groq")
        self.assertEqual(saved["system_prompt"], CUSTOM["system_prompt"])
        path = MANAGE + saved["slug"] + "/"
        public = "/api/agents/" + saved["slug"] + "/"
        self.assertNotIn("system_prompt", self.client.get(public).json())
        edit = {
            "name": "Copy editor",
            "system_prompt": "Check tone.",
            "enabled": False,
            "model": "gemini",
        }
        changed = self.client.patch(path, edit, format="json")
        self.assertEqual(changed.status_code, 200, changed.content)
        self.assertEqual(changed.json()["id"], saved["id"])
        for key, value in edit.items():
            self.assertEqual(changed.json()[key], value)
        self.assertIn(changed.json(), self.client.get(MANAGE).json())
        self.assertEqual(self.client.get(public).status_code, 404)
        self.assertNotIn(
            saved["id"], [a["id"] for a in self.client.get("/api/agents/").json()]
        )
        self.assertEqual(
            self.client.patch(path, {"enabled": True}, format="json").status_code, 200
        )
        self.assertEqual(self.client.get(public).json()["name"], "Copy editor")

    def test_duplicate_reserved_and_invalid_slug_cannot_be_created(self):
        before = Agent.objects.count()
        for slug in (
            "researcher",
            "goal",
            "final",
            "manage",
            "invalid path",
            "a/b",
            "UPPER",
            "x" * 51,
        ):
            with self.subTest(slug=slug):
                result = self.client.post(
                    MANAGE, dict(CUSTOM, slug=slug), format="json"
                )
                self.assertEqual(result.status_code, 400)
        self.assertEqual(Agent.objects.count(), before)

    def test_invalid_agent_edits_are_atomic(self):
        path = MANAGE + "researcher/"
        agent = Agent.objects.get(slug="researcher")
        original_name = agent.name
        for invalid in (
            {"slug": "moved"},
            {"id": 42},
            {"role": " "},
            {"color": "red"},
            {"icon": "a b"},
            {"model": "not-an-allowed-model"},
            {"sort_order": -1},
            {"system_prompt": "x" * 8001},
            {"system_prompt": "bad\x00text"},
        ):
            with self.subTest(field=next(iter(invalid))):
                result = self.client.patch(
                    path, {"name": "New", **invalid}, format="json"
                )
                self.assertEqual(result.status_code, 400)
        agent.refresh_from_db()
        self.assertEqual(agent.name, original_name)
        self.assertEqual(agent.slug, "researcher")

    def test_history_filters_are_applied_before_pagination(self):
        first = Run.objects.create(goal="Build Django API", status="done")
        Run.objects.create(goal="Fix Django job", status="failed")
        Run.objects.create(goal="Study ER diagrams", status="done")
        latest = Run.objects.create(goal="Review Django code", status="done")
        query = {"search": "DJANGO", "status": "done", "limit": 1}
        for offset, expected in enumerate((latest, first)):
            items = self.client.get("/api/runs/", {**query, "offset": offset}).json()
            self.assertEqual([i["id"] for i in items], [expected.pk])
            self.assertNotIn("tasks", items[0])
        for invalid in ({"status": "working"}, {"search": "x" * 201}):
            self.assertEqual(self.client.get("/api/runs/", invalid).status_code, 400)

    def test_rerun_copies_only_goal_and_does_not_change_previous_work(self):
        prior = Run.objects.create(
            goal="Build API", status="done", final_result="Old draft"
        )
        ApprovalItem.objects.create(run=prior, action="Push", status="approved")
        Task.objects.create(
            run=prior, agent=Agent.objects.get(slug="code-builder"), status="done"
        )
        with self.captureOnCommitCallbacks(execute=True):
            result = self.client.post(f"/api/runs/{prior.pk}/rerun/", {}, format="json")
        self.assertEqual(result.status_code, 201, result.content)
        created = result.json()
        self.assertNotEqual(created["id"], prior.pk)
        self.assertEqual(created["goal"], prior.goal)
        self.assertEqual(created["status"], "queued")
        self.assertEqual(created["tasks"], [])
        self.assertEqual(created["approvals"], [])
        self.assertEqual(created["final_result"], "")
        self.kick.assert_called_once()
        prior.refresh_from_db()
        self.assertEqual(prior.status, "done")
        self.assertEqual(prior.approvals.get().status, "approved")
        self.assertEqual(prior.tasks.count(), 1)

    def test_cannot_delete_queued_or_running_work(self):
        for state in ("queued", "running"):
            run = Run.objects.create(goal="Study BCA", status=state)
            response = self.client.delete(f"/api/runs/{run.pk}/")
            self.assertEqual(response.status_code, 409)
            self.assertTrue(Run.objects.filter(pk=run.pk, status=state).exists())

    def test_delete_terminal_run_cascades_only_to_its_tasks_and_approvals(self):
        keep = Run.objects.create(goal="Keep", status="done")
        agent = Agent.objects.get(slug="researcher")
        for status in ("failed", "done"):
            run = Run.objects.create(goal="Remove", status=status)
            Task.objects.create(run=run, agent=agent)
            ApprovalItem.objects.create(run=run, action="Deploy")
            path = f"/api/runs/{run.pk}/"
            self.assertEqual(self.client.delete(path).status_code, 204)
            self.assertEqual(self.client.get(path).status_code, 404)
            self.assertFalse(Task.objects.filter(run=run).exists())
            self.assertFalse(ApprovalItem.objects.filter(run=run).exists())
        self.assertEqual(Run.objects.get().pk, keep.pk)
        self.assertTrue(Agent.objects.filter(pk=agent.pk).exists())

    def test_create_only_seeding_keeps_customizations(self):
        Agent.objects.filter(slug="researcher").update(
            name="Source verifier", system_prompt="Check dates."
        )
        Agent.objects.filter(slug="ui-designer").delete()
        call_command("seed_agents", "--create-only", stdout=StringIO())
        self.assertEqual(Agent.objects.count(), 8)
        researcher = Agent.objects.get(slug="researcher")
        self.assertEqual(researcher.name, "Source verifier")
        self.assertEqual(researcher.system_prompt, "Check dates.")

    def test_configured_secret_cannot_be_saved_or_returned_by_agent_management(self):
        secret = secrets.token_urlsafe(32)
        with patch.dict("os.environ", {"GROQ_API_KEY": secret}):
            rejected = self.client.post(
                MANAGE, dict(CUSTOM, system_prompt="Use " + secret), format="json"
            )
            self.assertEqual(rejected.status_code, 400)
            self.assertNotIn(secret, rejected.content.decode())
            self.assertFalse(Agent.objects.filter(slug=CUSTOM["slug"]).exists())
            Agent.objects.filter(slug="researcher").update(
                system_prompt="Legacy " + secret
            )
            self.assertNotIn(secret, self.client.get(MANAGE).content.decode())

    def test_unsupported_agent_changes_and_rerun_injection_are_rejected(self):
        for route in (MANAGE, "/api/agents/researcher/"):
            self.assertEqual(
                self.client.patch(
                    route, {"name": "Changed"}, format="json"
                ).status_code,
                405,
            )
        run = Run.objects.create(goal="Initial goal", status="done")
        response = self.client.post(
            f"/api/runs/{run.pk}/rerun/", {"goal": "Other goal"}, format="json"
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Run.objects.count(), 1)
        self.kick.assert_not_called()
