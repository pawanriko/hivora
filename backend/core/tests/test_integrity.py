from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import override_settings
from rest_framework.test import APITestCase

from core.models import ApprovalItem, Run, Task
from core.orchestration import create_run


@override_settings(STAFF_API=False)
class IntegrityTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_agents", stdout=StringIO())

    def test_write_failure_rolls_back_run_and_tasks(self):
        with (
            patch.object(ApprovalItem.objects, "bulk_create", side_effect=RuntimeError),
            self.assertRaises(RuntimeError),
        ):
            create_run("Build a Django app")
        self.assertFalse(Run.objects.exists())
        self.assertFalse(Task.objects.exists())
        self.assertFalse(ApprovalItem.objects.exists())

    def test_invalid_approval_payload_does_not_change_status(self):
        item = create_run("Write code").approvals.get()
        url = f"/api/approvals/{item.pk}/approve/"
        for body in (b"{", b'{"decision":"reject"}', b"null", b"[]"):
            response = self.client.post(url, body, content_type="application/json")
            self.assertEqual(response.status_code, 400)
            item.refresh_from_db()
            self.assertEqual(item.status, "pending")
        self.assertEqual(self.client.post(url, {}, format="json").status_code, 200)

    def test_foreign_origin_cannot_write_decisions(self):
        item = create_run("Study DBMS").approvals.get()
        url = f"/api/approvals/{item.pk}/reject/"
        response = self.client.post(url, HTTP_ORIGIN="https://untrusted.example")
        self.assertEqual(response.status_code, 403)
        item.refresh_from_db()
        self.assertEqual(item.status, "pending")
        response = self.client.post(url, HTTP_ORIGIN="http://localhost:5173")
        self.assertEqual(response.status_code, 200)

    def test_negated_release_and_push_notifications_do_not_request_release(self):
        run = create_run("Build push notifications. Do not push or deploy.")
        self.assertEqual(run.approvals.count(), 1)
        self.assertIn("plan", run.approvals.get().action)

    def test_oversized_or_malformed_request_does_not_create_run(self):
        for body in (b"{", b'{"goal":"ok"}' + b" " * 65536):
            response = self.client.post(
                "/api/runs/", body, content_type="application/json"
            )
            self.assertEqual(response.status_code, 400)
        self.assertFalse(Run.objects.exists())

    def test_mixed_release_request_preserves_positive_action(self):
        run = create_run("Build my website and deploy without pushing")
        actions = list(run.approvals.values_list("action", flat=True))
        self.assertEqual(len(actions), 2)
        self.assertIn("deploy", actions[-1].lower())

    def test_deeply_nested_json_returns_bad_request(self):
        body = b'{"goal":' + b"[" * 16000 + b"]" * 16000 + b"}"
        response = self.client.post("/api/runs/", body, content_type="application/json")
        self.assertEqual(response.status_code, 400)
        self.assertFalse(Run.objects.exists())

    def test_run_history_is_bounded_and_newest_first(self):
        for goal in ("one", "two", "three"):
            Run.objects.create(goal=goal)
        result = self.client.get("/api/runs/?limit=1&offset=1").json()
        self.assertEqual([item["goal"] for item in result], ["two"])
        for query in ("limit=101", "offset=-1", "limit=abc"):
            self.assertEqual(self.client.get(f"/api/runs/?{query}").status_code, 400)

    @override_settings(STAFF_API=True)
    def test_hosted_api_is_staff_only_except_health(self):
        self.assertEqual(self.client.get("/api/health/").status_code, 200)
        self.assertEqual(self.client.get("/api/runs/").status_code, 403)
        user = get_user_model().objects.create_user(username="reader")
        self.client.force_authenticate(user=user)
        self.assertEqual(self.client.get("/api/agents/").status_code, 403)
        user.is_staff = True
        self.assertEqual(self.client.get("/api/agents/").status_code, 200)
