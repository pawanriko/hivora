import hashlib
import secrets
from datetime import timedelta
from io import StringIO
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient, APITestCase

from core.models import Agent, AuditEntry, Automation, AutomationWebhook, Run
from core.tests import give_saved_key


@override_settings(HIVORA_OWNER_USERNAME="owner")
class WebhookTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.alice = get_user_model().objects.create_user(username="alice")
        give_saved_key(cls.alice)
        cls.bob = get_user_model().objects.create_user(username="bob")
        cls.owner = get_user_model().objects.create_user(username="owner", is_staff=True)
        cls.workflow = Automation.objects.create(
            user=cls.alice,
            name="Weekly research",
            goal="Review private notes",
            steps=["researcher"],
            model="gemini",
            trigger="weekly",
            next_run_at=timezone.now() + timedelta(days=3),
        )
        cls.url = f"/api/automations/{cls.workflow.pk}/webhook/"

    def setUp(self):
        self.client.force_authenticate(self.alice)
        self.external = APIClient(enforce_csrf_checks=True)
        self.kick = self.enterContext(patch("core.queue.kick_worker"))

    def issue(self, path=None):
        response = self.client.post(path or self.url, {})
        self.assertEqual(response.status_code, 201)
        self.assertIn("no-store", response["Cache-Control"])
        return response.json()

    def deliver(self, hook, data=None):
        return self.external.post(
            hook["path"], data, HTTP_AUTHORIZATION="Bearer " + hook["token"]
        )

    def test_rotation_revocation_and_one_time_disclosure(self):
        self.assertEqual(self.client.get(self.url).json(), {"path": None})
        first = self.issue()
        self.assertNotIn(first["token"], first["path"])
        self.assertEqual(self.client.get(self.url).json(), {"path": first["path"]})
        digest = AutomationWebhook.objects.get().digest
        self.assertEqual(digest, hashlib.sha256(first["token"].encode()).hexdigest())
        response = self.client.post(self.url, {})
        self.assertEqual(response.status_code, 200)
        second = response.json()
        self.assertEqual(first["path"], second["path"])
        self.assertNotEqual(first["token"], second["token"])
        self.assertEqual(self.deliver(first).status_code, 404)
        self.assertEqual(self.deliver(second, {}).status_code, 202)
        self.assertEqual(self.client.delete(self.url, {}).status_code, 204)
        self.assertEqual(self.client.get(self.url).json(), {"path": None})
        self.assertEqual(self.deliver(second).status_code, 404)
        self.assertEqual(Run.objects.count(), 1)
        audit = self.client.get("/api/audit/").json()
        self.assertEqual(
            [e["details"]["webhook"] for e in audit if "webhook" in e["details"]],
            ["revoked", "rotated", "created"],
        )
        for value in (digest, first["path"], first["token"], second["token"]):
            self.assertNotIn(value, str(audit))
            self.assertNotIn(value, str(self.client.get("/api/automations/").json()))
        self.assertNotEqual(self.issue()["path"], first["path"])

    def test_management_is_private_and_csrf_protected(self):
        self.assertEqual(self.external.get(self.url).status_code, 403)
        self.assertEqual(self.external.post(self.url, {}).status_code, 403)
        self.external.force_login(self.alice)
        self.assertEqual(self.external.post(self.url, {}).status_code, 403)
        self.assertEqual(self.external.delete(self.url).status_code, 403)
        self.assertEqual(self.client.post(self.url, {"user": self.bob.pk}).status_code, 400)
        hook = self.issue()
        for user in (self.owner, self.bob):
            self.client.force_authenticate(user)
            self.assertEqual(self.client.get(self.url).status_code, 404)
            self.assertEqual(self.client.post(self.url, {}).status_code, 404)
            self.assertEqual(self.client.delete(self.url).status_code, 404)
            self.assertEqual(self.client.get("/api/audit/").json(), [])
        self.assertEqual(self.deliver(hook).status_code, 202)

    def test_valid_token_only_queues_saved_owner_snapshot_and_preserves_schedule(self):
        hook = self.issue()
        # A browser cookie for an unrelated account grants no extra access
        # and cannot change the workspace billed for a valid request.
        self.external.force_login(self.bob)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.deliver(hook)
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json(), {"accepted": True})
        self.kick.assert_called_once_with()
        run = Run.objects.get()
        self.assertEqual(run.user, self.alice)
        self.assertEqual(run.automation, self.workflow)
        self.assertEqual(run.goal, self.workflow.goal)
        self.assertEqual(run.steps_snapshot, self.workflow.steps)
        self.assertEqual(run.provider_model, self.workflow.model)
        self.assertEqual(run.status, Run.Status.QUEUED)
        saved = Automation.objects.get(pk=self.workflow.pk)
        self.assertIsNotNone(saved.last_run_at)
        self.assertEqual(saved.next_run_at, self.workflow.next_run_at)
        self.assertEqual(AuditEntry.objects.get(
            event=AuditEntry.Event.AUTOMATION_RUN, user=self.alice
        ).details, {"automation_id": saved.pk, "run_id": run.pk, "trigger": "webhook"})
        self.assertEqual(self.external.get("/api/runs/").json(), [])
        self.assertEqual(self.external.get("/api/audit/").json(), [])

    def test_wrong_token_session_and_injected_overrides_cannot_trigger(self):
        first = self.issue()
        second_workflow = Automation.objects.create(user=self.bob, name="B", goal="Read")
        self.client.force_authenticate(self.bob)
        second = self.issue(f"/api/automations/{second_workflow.pk}/webhook/")
        self.assertNotEqual(first["path"], second["path"])
        self.external.force_login(self.alice)
        self.assertEqual(self.external.post(first["path"], {}).status_code, 404)
        for invalid in (
            {**first, "token": second["token"]},
            {**second, "token": first["token"]},
            {**first, "token": secrets.token_urlsafe(32)},
            {**first, "path": f"/api/webhooks/{uuid4()}/"},
        ):
            response = self.deliver(invalid)
            self.assertEqual(response.status_code, 404)
            self.assertNotIn(self.workflow.goal, str(response.json()))
        self.assertEqual(self.deliver({**first, "path": first["path"] + "?user=1"}).status_code, 400)
        for data in ({"goal": "Replace"}, {"steps": []}, {"user": self.bob.pk}, ["test"]):
            self.assertEqual(self.deliver(first, data).status_code, 400)
        self.assertFalse(Run.objects.exists())

    def test_disabled_workflow_unavailable_agent_and_inactive_account_do_not_queue(self):
        hook = self.issue()
        self.workflow.enabled = False
        self.workflow.save()
        self.assertEqual(self.deliver(hook).status_code, 409)
        self.workflow.enabled = True
        self.workflow.save()
        Agent.for_user(self.alice).filter(slug="researcher").update(enabled=False)
        response = self.deliver(hook)
        self.assertEqual(response.status_code, 409)
        self.assertNotIn("researcher", str(response.json()))
        self.alice.is_active = False
        self.alice.save()
        self.assertEqual(self.deliver(hook).status_code, 404)
        self.assertFalse(Run.objects.exists())
        self.assertEqual(AutomationWebhook.objects.get().window_count, 0)

    def test_deleted_or_reassigned_workflow_rejects_old_token(self):
        hook = self.issue()
        self.workflow.user = self.bob
        self.workflow.save()
        self.assertEqual(self.deliver(hook).status_code, 404)
        self.client.force_authenticate(self.bob)
        self.assertEqual(self.client.get(self.url).json(), {"path": None})
        new = self.issue()
        self.assertNotEqual(new["path"], hook["path"])
        self.workflow.delete()
        self.assertEqual(self.deliver(new).status_code, 404)
        self.assertFalse(AutomationWebhook.objects.exists())
        self.assertFalse(Run.objects.exists())

    def test_legacy_automation_requires_original_active_owner(self):
        call_command("seed_agents", stdout=StringIO())
        legacy = Automation.objects.create(name="Legacy", goal="Read")
        path = f"/api/automations/{legacy.pk}/webhook/"
        self.assertEqual(self.client.post(path, {}).status_code, 404)
        self.client.force_authenticate(self.owner)
        hook = self.issue(path)
        self.assertEqual(self.deliver(hook).status_code, 202)
        self.assertEqual(Run.objects.get().user, self.owner)
        with override_settings(HIVORA_OWNER_USERNAME="another-owner"):
            self.assertEqual(self.deliver(hook).status_code, 404)
        self.assertEqual(Run.objects.count(), 1)
        legacy.refresh_from_db()
        self.assertIsNone(legacy.user_id)

    @patch("core.webhooks.LIMIT", 1)
    def test_rate_limit_survives_rotation_and_expires(self):
        hook = self.issue()
        self.assertEqual(self.deliver(hook).status_code, 202)
        rotated = self.client.post(self.url, {}).json()
        response = self.deliver(rotated)
        self.assertEqual(response.status_code, 429)
        self.assertTrue(1 <= int(response["Retry-After"]) <= 60)
        self.assertEqual(Run.objects.count(), 1)
        AutomationWebhook.objects.update(window_start=timezone.now() - timedelta(minutes=1))
        self.assertEqual(self.deliver(rotated).status_code, 202)
        self.assertEqual(Run.objects.count(), 2)

    def test_rotation_between_initial_check_and_lock_invalidates_delivery(self):
        hook = self.issue()
        with patch("core.webhooks._empty_request", side_effect=lambda _: AutomationWebhook.objects.update(
            digest=secrets.token_hex(32)
        )):
            self.assertEqual(self.deliver(hook).status_code, 404)
        self.assertFalse(Run.objects.exists())

    def test_failed_audit_rolls_back_changes_and_does_not_wake_worker(self):
        hook = self.issue()
        with patch("core.webhooks.AuditEntry.objects.create", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                self.client.delete(self.url)
            with self.captureOnCommitCallbacks(execute=True), self.assertRaises(RuntimeError):
                self.deliver(hook)
        self.assertTrue(AutomationWebhook.objects.exists())
        self.assertFalse(Run.objects.exists())
        self.kick.assert_not_called()
