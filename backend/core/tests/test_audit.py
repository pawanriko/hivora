import json
import secrets
from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient, APITestCase

from core import executor, llm, queue
from core.audit import record_login
from core.models import Agent, ApprovalItem, AuditEntry, Run

AUDIT = "/api/audit/"


@override_settings(
    HIVORA_OWNER_USERNAME="owner",
    PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"],
)
class AuditTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_agents", stdout=StringIO())
        cls.password = secrets.token_urlsafe(32)
        cls.owner = get_user_model().objects.create_user(
            username="owner", password=cls.password, is_staff=True
        )

    def setUp(self):
        self.client.force_authenticate(self.owner)
        self.enterContext(patch("core.queue.kick_worker"))

    def test_audit_is_per_user_and_read_only(self):
        guest = APIClient()
        self.assertEqual(guest.get(AUDIT).status_code, 403)
        guest.force_authenticate(
            get_user_model().objects.create_superuser(username="other")
        )
        # Another user gets their own (empty) audit trail, never the owner's.
        other_response = guest.get(AUDIT)
        self.assertEqual(other_response.status_code, 200)
        self.assertEqual(other_response.json(), [])
        response = self.client.get(AUDIT)
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response["Cache-Control"])
        for method in ("post", "put", "patch", "delete"):
            with self.subTest(method=method):
                self.assertEqual(getattr(self.client, method)(AUDIT).status_code, 405)

    def test_only_successful_login_records_an_id_without_credentials(self):
        client = APIClient()
        credentials = {"username": self.owner.username, "password": "incorrect"}
        self.assertEqual(client.post("/api/auth/login/", credentials).status_code, 401)
        self.assertFalse(AuditEntry.objects.exists())
        credentials["password"] = self.password
        self.assertEqual(client.post("/api/auth/login/", credentials).status_code, 200)
        (entry,) = client.get(AUDIT).json()
        self.assertEqual(set(entry), {"event", "id", "created_at", "details"})
        self.assertEqual(entry["event"], "login")
        self.assertEqual(entry["details"], {"user_id": self.owner.pk})

    def test_creation_completion_and_deletion_keep_only_run_identifiers_and_status(
        self,
    ):
        response = self.client.post("/api/runs/", {"goal": "Research private notes"})
        self.assertEqual(response.status_code, 201)
        pk, token = queue.claim_next()
        tasks = [
            {
                "agent_slug": name,
                "wave": wave,
                "title": "Draft",
                "instruction": "Check data.",
            }
            for wave, name in enumerate(("orchestrator", "researcher"), start=1)
        ]
        responses = (
            json.dumps({"tasks": tasks}),
            "Private draft.",
            json.dumps({"summary": "Private result.", "findings": [], "approvals": []}),
        )
        with patch(
            "core.llm.chat",
            side_effect=[llm.ChatResult(t, "groq", 10) for t in responses],
        ):
            executor.execute_run(pk, token)
        self.assertEqual(self.client.delete(f"/api/runs/{pk}/").status_code, 204)
        events = self.client.get(AUDIT).json()
        self.assertEqual(
            [(e["event"], e["details"]) for e in events],
            [
                ("run_finished", {"run_id": pk, "status": "done"}),
                ("run_created", {"run_id": pk, "status": "queued"}),
            ],
        )

    def test_failure_and_expired_lease_are_recorded_once_per_run(self):
        first = queue.enqueue_run("First run")
        pk, token = queue.claim_next()
        queue._fail_run(pk, token, "Private error.")
        queue._fail_run(pk, token, "Late failure.")
        second = queue.enqueue_run("Second run")
        expired, _ = queue.claim_next()
        Run.objects.filter(pk=expired).update(
            lease_expires_at=timezone.now() - timedelta(seconds=1)
        )
        queue.reap_expired()
        queue.reap_expired()
        events = AuditEntry.objects.filter(event="run_finished")
        self.assertEqual(
            [entry.details for entry in events],
            [{"run_id": run.pk, "status": "failed"} for run in (second, first)],
        )

    def test_decisions_do_not_reappear_on_retries_or_conflicts(self):
        run = Run.objects.create(goal="Private goal")
        for choice, opposite, status in (
            ("approve", "reject", "approved"),
            ("reject", "approve", "rejected"),
        ):
            item = ApprovalItem.objects.create(run=run, action="Private action")
            url = f"/api/approvals/{item.pk}/"
            for _ in range(2):
                self.assertEqual(self.client.post(url + choice + "/").status_code, 200)
            self.assertEqual(self.client.post(url + opposite + "/").status_code, 409)
            self.assertEqual(
                AuditEntry.objects.first().details,
                {"run_id": run.pk, "approval_id": item.pk, "status": status},
            )
        self.assertEqual(AuditEntry.objects.filter(event="approval_decided").count(), 2)

    def test_agent_history_does_not_store_the_prompt_or_profile(self):
        data = {
            "name": "Writer",
            "slug": "copy-editor",
            "description": "Private profile",
            "role": "Copy editor",
            "system_prompt": "Confidential instructions.",
        }
        url = "/api/agents/manage/"
        result = self.client.post(url, data)
        self.assertEqual(result.status_code, 201)
        self.assertEqual(
            self.client.patch(url + "copy-editor/", {"enabled": False}).status_code, 200
        )
        self.assertEqual(
            self.client.patch(url + "copy-editor/", {"slug": "other"}).status_code, 400
        )
        entries = self.client.get(AUDIT).json()
        self.assertEqual(
            [e["event"] for e in entries], ["agent_edited", "agent_created"]
        )
        for e in entries:
            self.assertEqual(
                e["details"], {"agent_id": result.json()["id"], "slug": "copy-editor"}
            )

    def test_failed_audit_write_rolls_back_agent_update(self):
        path = "/api/agents/manage/researcher/"
        with (
            patch("core.views.record_agent", side_effect=RuntimeError),
            self.assertRaises(RuntimeError),
        ):
            self.client.patch(path, {"enabled": False})
        self.assertTrue(Agent.objects.get(slug="researcher").enabled)

    def test_bounded_newest_first_pagination(self):
        for _ in range(3):
            record_login(self.owner)
        events = self.client.get(AUDIT).json()
        ids = [e["id"] for e in events]
        self.assertEqual(ids, sorted(ids, reverse=True))
        self.assertEqual(
            self.client.get(AUDIT + "?offset=1&limit=1").json(), events[1:2]
        )
        for query in ("limit=0", "limit=101", "offset=-1", "limit=word"):
            self.assertEqual(self.client.get(AUDIT + "?" + query).status_code, 400)

    def test_normal_orm_mutations_cannot_rewrite_existing_entries(self):
        record_login(self.owner)
        entry = AuditEntry.objects.get()
        entry.details = {}
        with self.assertRaises(ValueError):
            entry.save()
        with self.assertRaises(ValueError):
            entry.delete()
        with self.assertRaises(ValueError):
            AuditEntry.objects.all().update(details={})
        with self.assertRaises(ValueError):
            AuditEntry.objects.all().delete()
        with self.assertRaises(ValueError):
            AuditEntry._base_manager.filter(pk=entry.pk).update(details={})
        with self.assertRaises(ValueError):
            AuditEntry._base_manager.all().delete()
        with self.assertRaises(ValueError):
            AuditEntry.objects.bulk_create([entry], update_conflicts=True)
        entry.refresh_from_db()
        self.assertEqual(entry.details, {"user_id": self.owner.pk})
