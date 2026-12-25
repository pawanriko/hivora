from uuid import uuid4

from django.contrib.auth import get_user_model
from django.test import override_settings
from rest_framework.test import APIClient, APITestCase

from core.models import Agent, AuditEntry, Automation, Run
from core.planning import plan_from_steps
from core.tests import give_saved_key

LIST = "/api/templates/"
CLONE = LIST + "research/clone/"


@override_settings(HIVORA_OWNER_USERNAME="owner")
class CrewTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.alice = get_user_model().objects.create_user(username="alice")
        give_saved_key(cls.alice)
        cls.bob = get_user_model().objects.create_user(username="bob")
        cls.owner = get_user_model().objects.create_user(username="owner", is_staff=True)

    def setUp(self):
        self.client.force_authenticate(self.alice)

    def test_requires_authentication_and_csrf(self):
        client = APIClient(enforce_csrf_checks=True)
        self.assertEqual(client.get(LIST).status_code, 403)
        self.assertEqual(client.post(CLONE, {}).status_code, 403)
        client.force_login(self.alice)
        self.assertEqual(client.post(CLONE, {}).status_code, 403)
        self.assertFalse(Automation.objects.exists())

    def test_six_usable_crews_no_provider_calls(self):
        crews = self.client.get(LIST).json()
        self.assertEqual([c["slug"] for c in crews], [
            "blog-writer", "research", "code-review", "social-media",
            "study-notes", "daily-website-builder",
        ])
        self.assertFalse(Automation.objects.exists())
        for crew in crews:
            with self.subTest(slug=crew["slug"]):
                self.assertEqual(crew["unavailable"], [])
                response = self.client.post(f"{LIST}{crew['slug']}/clone/", {})
                self.assertEqual(response.status_code, 201)
                saved = response.json()
                self.assertEqual(saved["trigger"], crew["trigger"])
                if crew["trigger"] == "daily":
                    self.assertEqual(saved["run_time"], "09:00")
                    self.assertIsNotNone(saved["next_run_at"])
                else:
                    self.assertIsNone(saved["next_run_at"])
                self.assertEqual(saved["model"], "")
                self.assertTrue(saved["enabled"])
                for field in ("name", "goal", "steps"):
                    self.assertEqual(saved[field], crew[field])
                plan = plan_from_steps(saved["steps"], Agent.for_user(self.alice))
                self.assertEqual([step.agent_slug for step in plan], ["orchestrator", *crew["steps"]])
                self.assertEqual(self.client.post(f"/api/automations/{saved['id']}/run/", {}).status_code, 201)
                self.assertEqual(Run.objects.get(automation_id=saved["id"]).steps_snapshot, crew["steps"])
        self.assertEqual(Automation.objects.filter(user=self.alice).count(), 6)

    def test_clones_are_independent_and_retries_are_scoped(self):
        payload = {"idempotency_key": str(uuid4())}
        first = self.client.post(CLONE, payload).json()
        path = f"/api/automations/{first['id']}/"
        self.assertEqual(self.client.patch(path, {"goal": "Private edit"}).status_code, 200)
        retry = self.client.post(CLONE, payload)
        self.assertEqual(retry.status_code, 200)
        self.assertEqual(retry.json()["id"], first["id"])
        self.assertEqual(retry.json()["goal"], "Private edit")
        self.assertEqual(AuditEntry.objects.filter(
            user=self.alice, event=AuditEntry.Event.AUTOMATION_CREATED
        ).count(), 1)
        second = self.client.post(CLONE, {}).json()
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(first["goal"], second["goal"])
        for user in (self.bob, self.owner):
            self.client.force_authenticate(user)
            self.assertEqual(self.client.get(path).status_code, 404)
            self.assertEqual(self.client.patch(path, {"name": "Other"}).status_code, 404)
            self.assertEqual(self.client.post(path + "run/", {}).status_code, 404)
            self.assertNotIn("Private edit", str(self.client.get(LIST).json()))
        self.client.force_authenticate(self.bob)
        other = self.client.post(CLONE, payload).json()
        self.assertNotEqual(first["id"], other["id"])
        self.assertEqual(first["goal"], other["goal"])
        self.assertTrue(Automation.objects.filter(pk=other["id"], user=self.bob).exists())

    def test_availability_is_local_to_requesting_workspace(self):
        Agent.for_user(self.alice).filter(slug="researcher").update(enabled=False)
        research = next(c for c in self.client.get(LIST).json() if c["slug"] == "research")
        self.assertEqual(research["unavailable"], ["researcher"])
        self.assertEqual(self.client.post(CLONE, {}).status_code, 409)
        self.assertFalse(Automation.objects.exists())
        self.client.force_authenticate(self.bob)
        self.assertEqual(self.client.post(CLONE, {}).status_code, 201)

    def test_unknown_crew_and_overrides_rejected(self):
        self.assertEqual(self.client.post(LIST + "unknown/clone/", {}).status_code, 404)
        for data in ({"user": self.bob.pk}, {"steps": []}, {"idempotency_key": 8}, ["research"]):
            self.assertEqual(self.client.post(CLONE, data).status_code, 400)
        self.assertFalse(Automation.objects.exists())
