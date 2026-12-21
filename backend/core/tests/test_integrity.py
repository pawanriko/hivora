from django.contrib.auth import get_user_model
from django.test import override_settings
from rest_framework.test import APITestCase

from core.models import ApprovalItem, Run
from core.routing import approval_actions


@override_settings(HIVORA_OWNER_USERNAME="owner")
class IntegrityTests(APITestCase):
    def setUp(self):
        self.client.force_login(
            get_user_model().objects.create_user(username="owner", is_staff=True)
        )

    def make_approval(self):
        run = Run.objects.create(goal="Build a Django app", status=Run.Status.DONE)
        return ApprovalItem.objects.create(run=run, action="Accept the proposed plan")

    def test_invalid_approval_payload_does_not_change_status(self):
        item = self.make_approval()
        url = f"/api/approvals/{item.pk}/approve/"
        for body in (b"{", b'{"decision":"reject"}', b"null", b"[]"):
            response = self.client.post(url, body, content_type="application/json")
            self.assertEqual(response.status_code, 400)
            item.refresh_from_db()
            self.assertEqual(item.status, "pending")
        self.assertEqual(self.client.post(url, {}, format="json").status_code, 200)

    def test_negated_release_and_push_notifications_do_not_request_release(self):
        actions = approval_actions("Build push notifications. Do not push or deploy.")
        self.assertEqual(actions, ["Accept the proposed plan"])

    def test_oversized_or_malformed_request_does_not_create_run(self):
        for body in (b"{", b'{"goal":"ok"}' + b" " * 65536):
            response = self.client.post(
                "/api/runs/", body, content_type="application/json"
            )
            self.assertEqual(response.status_code, 400)
        self.assertFalse(Run.objects.exists())

    def test_mixed_release_request_preserves_positive_action(self):
        actions = approval_actions("Build my website and deploy without pushing")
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
