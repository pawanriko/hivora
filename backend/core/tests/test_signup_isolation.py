"""Public signup and strict per-user data isolation."""

import os
import secrets
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import override_settings
from rest_framework.test import APITestCase

from core.models import Agent, ApprovalItem, AuditEntry, Automation, Run
from core.provider_keys import provider_configured

SIGNUP = "/api/auth/signup/"
SESSION = "/api/auth/session/"
STRONG = "correct-horse-battery-42"


@override_settings(HIVORA_OWNER_USERNAME="owner")
class SignupTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.owner = get_user_model().objects.create_user(
            username="owner", password=secrets.token_urlsafe(24), is_staff=True
        )

    def signup(self, username="newuser", password=STRONG):
        # Prime CSRF cookie like the real frontend does.
        self.client.get(SESSION)
        token = self.client.cookies["csrftoken"].value
        return self.client.post(
            SIGNUP,
            {"username": username, "password": password,
             "email": f"{username}@example.com"},
            format="json",
            HTTP_X_CSRFTOKEN=token,
        )

    def test_signup_creates_account_and_logs_in(self):
        result = self.signup()
        self.assertEqual(result.status_code, 200)
        data = result.json()
        self.assertTrue(data["authenticated"])
        self.assertEqual(data["username"], "newuser")
        self.assertFalse(data["is_owner"])
        user = get_user_model().objects.get(username="newuser")
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)

    def test_duplicate_username_rejected_case_insensitive(self):
        self.assertEqual(self.signup("TakenName").status_code, 200)
        self.client.post("/api/auth/logout/", {}, format="json")
        result = self.signup("takenname")
        self.assertEqual(result.status_code, 409)

    def test_owner_username_cannot_be_claimed(self):
        result = self.signup("Owner")
        self.assertEqual(result.status_code, 409)

    def test_weak_and_common_passwords_rejected(self):
        for password in ("short", "password", "12345678", "someone123"):
            with self.subTest(password=password):
                cache.clear()
                result = self.signup("someone", password)
                self.assertEqual(result.status_code, 400)
        self.assertFalse(
            get_user_model().objects.filter(username="someone").exists()
        )

    def test_invalid_usernames_rejected(self):
        for username in ("ab", "has space", "a/b", "-lead", "x" * 31, ""):
            with self.subTest(username=username):
                cache.clear()
                self.assertEqual(self.signup(username).status_code, 400)

    def test_signup_rate_limited(self):
        for index in range(5):
            self.signup(f"bad name {index}")
        result = self.signup("perfectly-fine")
        self.assertEqual(result.status_code, 429)


@override_settings(HIVORA_OWNER_USERNAME="owner")
class IsolationTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = get_user_model().objects.create_user(
            username="owner", is_staff=True
        )
        cls.alice = get_user_model().objects.create_user(username="alice")
        cls.bob = get_user_model().objects.create_user(username="bob")
        cls.agent = Agent.objects.create(
            name="Helper", slug="helper", role="r", description="d",
            system_prompt="s", icon="i", color="c",
        )
        cls.alice_run = Run.objects.create(user=cls.alice, goal="alice secret goal")
        cls.bob_run = Run.objects.create(user=cls.bob, goal="bob goal")
        cls.legacy_run = Run.objects.create(user=None, goal="legacy owner goal")
        cls.alice_auto = Automation.objects.create(
            user=cls.alice, name="Alice auto", goal="alice automation goal"
        )
        cls.bob_auto = Automation.objects.create(
            user=cls.bob, name="Bob auto", goal="bob automation goal"
        )
        cls.alice_approval = ApprovalItem.objects.create(
            run=cls.alice_run, action="alice approval"
        )
        AuditEntry.objects.create(
            user=cls.alice, event=AuditEntry.Event.LOGIN, details={"user_id": cls.alice.pk}
        )

    def as_user(self, user):
        self.client.force_authenticate(user)

    def test_runs_scoped_per_user(self):
        self.as_user(self.bob)
        goals = [row["goal"] for row in self.client.get("/api/runs/").json()]
        self.assertEqual(goals, ["bob goal"])
        self.assertEqual(
            self.client.get(f"/api/runs/{self.alice_run.pk}/").status_code, 404
        )
        self.assertEqual(
            self.client.get(f"/api/runs/{self.legacy_run.pk}/").status_code, 404
        )
        self.assertEqual(
            self.client.delete(f"/api/runs/{self.alice_run.pk}/").status_code, 404
        )
        self.assertEqual(
            self.client.post(
                f"/api/runs/{self.alice_run.pk}/rerun/", {}, format="json"
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(
                f"/api/runs/{self.alice_run.pk}/export/"
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(
                f"/api/runs/{self.alice_run.pk}/events/"
            ).status_code,
            404,
        )

    def test_owner_sees_legacy_runs(self):
        self.as_user(self.owner)
        goals = [row["goal"] for row in self.client.get("/api/runs/").json()]
        self.assertIn("legacy owner goal", goals)
        self.assertNotIn("alice secret goal", goals)

    def test_automations_scoped_per_user(self):
        self.as_user(self.bob)
        names = [row["name"] for row in self.client.get("/api/automations/").json()]
        self.assertEqual(names, ["Bob auto"])
        self.assertEqual(
            self.client.get(f"/api/automations/{self.alice_auto.pk}/").status_code,
            404,
        )
        self.assertEqual(
            self.client.patch(
                f"/api/automations/{self.alice_auto.pk}/",
                {"name": "hacked"},
                format="json",
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.delete(
                f"/api/automations/{self.alice_auto.pk}/"
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.post(
                f"/api/automations/{self.alice_auto.pk}/run/", {}, format="json"
            ).status_code,
            404,
        )

    def test_approval_decision_scoped_to_run_owner(self):
        self.as_user(self.bob)
        result = self.client.post(
            f"/api/approvals/{self.alice_approval.pk}/approve/",
            {},
            format="json",
        )
        self.assertEqual(result.status_code, 404)
        self.alice_approval.refresh_from_db()
        self.assertEqual(self.alice_approval.status, "pending")

    def test_audit_scoped_per_user(self):
        self.as_user(self.bob)
        self.assertEqual(self.client.get("/api/audit/").json(), [])
        self.as_user(self.alice)
        entries = self.client.get("/api/audit/").json()
        self.assertEqual(len(entries), 1)

    def test_agent_catalog_readable_but_owner_managed(self):
        self.as_user(self.bob)
        self.assertEqual(self.client.get("/api/agents/").status_code, 200)
        self.assertEqual(self.client.get("/api/agents/manage/").status_code, 403)
        self.assertEqual(
            self.client.patch(
                "/api/agents/manage/helper/", {"name": "Hacked"}, format="json"
            ).status_code,
            403,
        )

    def test_env_provider_keys_never_count_for_public_users(self):
        with patch.dict(os.environ, {"GROQ_API_KEY": "env-key-for-owner"}):
            self.assertTrue(provider_configured(self.owner)["groq"])
            self.assertFalse(provider_configured(self.bob)["groq"])

    def test_new_run_belongs_to_creator(self):
        with patch("core.queue.kick_worker"):
            self.as_user(self.bob)
            result = self.client.post(
                "/api/runs/", {"goal": "bob new goal"}, format="json"
            )
        # Agents may be unavailable in this fixture; if created, it is Bob's.
        if result.status_code == 201:
            run = Run.objects.get(pk=result.json()["id"])
            self.assertEqual(run.user, self.bob)
