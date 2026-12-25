import json
import secrets
from io import StringIO
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from rest_framework.test import APIClient, APITestCase

from core.llm import clean_text
from core.models import Agent, ApprovalItem, Run

SESSION = "/api/auth/session/"
LOGIN = "/api/auth/login/"
LOGOUT = "/api/auth/logout/"


@override_settings(
    HIVORA_OWNER_USERNAME="owner",
    PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"],
    CACHES={
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "session-tests",
        }
    },
)
class SessionTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.password = secrets.token_urlsafe(32)
        cls.owner = get_user_model().objects.create_user(
            username="owner", password=cls.password, is_staff=True
        )
        cls.other = get_user_model().objects.create_superuser(
            username="another", password=cls.password
        )

    def setUp(self):
        cache.clear()
        self.client = APIClient(enforce_csrf_checks=True)
        self.token = self.client.get(SESSION).json()["csrfToken"]
        self.credentials = {"username": self.owner.username, "password": self.password}
        self.enterContext(patch("core.queue.kick_worker"))

    def login(self):
        result = self.client.post(
            LOGIN, self.credentials, format="json", HTTP_X_CSRFTOKEN=self.token
        )
        self.assertEqual(result.status_code, 200, result.content)
        self.assertTrue(result.json()["authenticated"])
        self.assertEqual(result.json()["username"], self.owner.username)
        self.assertNotIn(self.password, result.content.decode())
        return result.json()["csrfToken"]

    def test_anonymous_access_limited_to_health_and_session_bootstrap(self):
        self.assertEqual(self.client.get("/api/health/").status_code, 200)
        session = self.client.get(SESSION).json()
        self.assertFalse(session["authenticated"])
        self.assertIsNone(session["username"])
        self.assertTrue(self.token)
        for method, path in [
            ("get", "/api/agents/"),
            ("get", "/api/agents/researcher/"),
            ("get", "/api/agents/manage/"),
            ("post", "/api/agents/manage/"),
            ("patch", "/api/agents/manage/researcher/"),
            ("get", "/api/runs/"),
            ("post", "/api/runs/"),
            ("get", "/api/runs/1/"),
            ("delete", "/api/runs/1/"),
            ("post", "/api/runs/1/rerun/"),
            ("post", "/api/approvals/1/approve/"),
            ("post", "/api/approvals/1/reject/"),
            ("post", LOGOUT),
        ]:
            with self.subTest(method=method, path=path):
                result = getattr(self.client, method)(path, HTTP_X_CSRFTOKEN=self.token)
                self.assertEqual(result.status_code, 403)

    def test_login_requires_csrf_even_for_anonymous_visitors(self):
        for extra in (
            {},
            {
                "HTTP_X_CSRFTOKEN": self.token,
                "HTTP_ORIGIN": "https://untrusted.example",
            },
        ):
            response = self.client.post(LOGIN, self.credentials, format="json", **extra)
            self.assertEqual(response.status_code, 403)
        self.assertFalse(self.client.get(SESSION).json()["authenticated"])

    def test_session_rotation_logout_and_old_cookie_invalidation(self):
        token = self.login()
        self.assertEqual(self.client.get("/api/runs/").status_code, 200)
        self.assertTrue(self.client.get(SESSION).json()["authenticated"])
        session_id = self.client.cookies[settings.SESSION_COOKIE_NAME].value
        for headers in ({}, {"HTTP_X_CSRFTOKEN": self.token}):
            self.assertEqual(
                self.client.post(LOGOUT, {}, format="json", **headers).status_code, 403
            )
        self.assertEqual(self.client.get("/api/runs/").status_code, 200)
        logged_out = self.client.post(LOGOUT, {}, format="json", HTTP_X_CSRFTOKEN=token)
        self.assertEqual(logged_out.status_code, 200)
        self.assertFalse(logged_out.json()["authenticated"])
        self.assertEqual(self.client.get("/api/runs/").status_code, 403)
        self.client.cookies[settings.SESSION_COOKIE_NAME] = session_id
        self.assertEqual(self.client.get("/api/runs/").status_code, 403)

    def test_protected_mutations_reject_missing_and_cross_origin_csrf(self):
        token = self.login()
        run = Run.objects.create(goal="Build a Django API", status="done")
        item = ApprovalItem.objects.create(run=run, action="Review result")
        decision = f"/api/approvals/{item.pk}/reject/"
        for method, path in [
            ("post", decision),
            ("post", "/api/runs/"),
            ("post", f"/api/runs/{run.pk}/rerun/"),
            ("delete", f"/api/runs/{run.pk}/"),
            ("post", "/api/agents/manage/"),
            ("patch", "/api/agents/manage/researcher/"),
        ]:
            for headers in (
                {},
                {"HTTP_X_CSRFTOKEN": token, "HTTP_ORIGIN": "https://untrusted.example"},
            ):
                with self.subTest(method=method, path=path, headers=list(headers)):
                    result = getattr(self.client, method)(
                        path, {}, format="json", **headers
                    )
                    self.assertEqual(result.status_code, 403)
        item.refresh_from_db()
        self.assertEqual(item.status, "pending")
        result = self.client.post(decision, {}, format="json", HTTP_X_CSRFTOKEN=token)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["status"], "rejected")

    def test_wrong_password_and_unknown_name_get_same_response(self):
        errors = []
        for payload in (
            dict(self.credentials, password=secrets.token_urlsafe()),
            dict(self.credentials, username="unknown"),
        ):
            result = self.client.post(
                LOGIN, payload, format="json", HTTP_X_CSRFTOKEN=self.token
            )
            self.assertEqual(result.status_code, 401)
            self.assertNotIn(self.password, result.content.decode())
            errors.append(result.content)
        self.assertEqual(len(set(errors)), 1)
        # Other active accounts are regular users now (public signup).
        self.assertTrue(
            self.client.login(username=self.other.username, password=self.password)
        )
        session = self.client.get(SESSION).json()
        self.assertTrue(session["authenticated"])
        self.assertFalse(session["is_owner"])

    def test_revoke_staff_access_for_an_already_logged_in_owner(self):
        self.login()
        self.owner.is_staff = False
        self.owner.save(update_fields=["is_staff"])
        # Losing staff loses owner rights, not the account itself.
        self.assertEqual(self.client.get("/api/agents/").status_code, 200)
        self.assertEqual(self.client.get("/api/agents/manage/").status_code, 403)
        session = self.client.get(SESSION).json()
        self.assertTrue(session["authenticated"])
        self.assertFalse(session["is_owner"])

    def test_inactive_owner_cannot_sign_in(self):
        self.owner.is_active = False
        self.owner.save(update_fields=["is_active"])
        result = self.client.post(
            LOGIN, self.credentials, format="json", HTTP_X_CSRFTOKEN=self.token
        )
        self.assertEqual(result.status_code, 401)
        self.assertFalse(self.client.get(SESSION).json()["authenticated"])

    @override_settings(HIVORA_OWNER_USERNAME="")
    def test_missing_owner_pin_fails_closed(self):
        # No owner pin: nobody is owner, accounts still work as users.
        self.assertTrue(self.client.login(**self.credentials))
        session = self.client.get(SESSION).json()
        self.assertTrue(session["authenticated"])
        self.assertFalse(session["is_owner"])
        self.assertEqual(self.client.get("/api/agents/manage/").status_code, 403)

    def test_malformed_unicode_in_login_fields_returns_bad_request(self):
        for payload in (
            rb'{"username":"\ud800","password":"ignored"}',
            rb'{"username":"owner","password":"\udfff"}',
            rb'{"username":"owner","\ud800":"ignored"}',
        ):
            with self.subTest(payload=payload):
                result = self.client.post(
                    LOGIN,
                    payload,
                    content_type="application/json",
                    HTTP_X_CSRFTOKEN=self.token,
                )
                self.assertEqual(result.status_code, 400)
        self.assertFalse(self.client.get(SESSION).json()["authenticated"])

    def test_sensitive_responses_are_not_cacheable(self):
        self.login()
        for path in (SESSION, "/api/runs/", "/api/agents/", "/api/agents/manage/"):
            with self.subTest(path=path):
                result = self.client.get(path)
                self.assertEqual(result.status_code, 200)
                self.assertIn("no-store", result.get("Cache-Control", ""))

    def test_django_admin_cannot_create_extra_users_or_mutate_agents(self):
        self.owner.is_superuser = True
        self.owner.save(update_fields=["is_superuser"])
        self.login()
        agent = Agent.objects.create(name="Proofreader", slug="proofreader")
        self.assertEqual(self.client.get("/admin/auth/user/").status_code, 404)
        self.assertEqual(self.client.get("/admin/core/agent/").status_code, 200)
        token = self.client.get(SESSION).json()["csrfToken"]
        response = self.client.post(
            f"/admin/core/agent/{agent.pk}/change/",
            {"name": "Changed"},
            format="multipart",
            HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(response.status_code, 403)
        agent.refresh_from_db()
        self.assertEqual(agent.name, "Proofreader")

    def test_login_payload_validation(self):
        for body in ([], {}, {"username": "owner"}, {"username": [], "password": 123}):
            result = self.client.post(
                LOGIN, body, format="json", HTTP_X_CSRFTOKEN=self.token
            )
            self.assertEqual(result.status_code, 400)
        self.assertFalse(self.client.get(SESSION).json()["authenticated"])

    def test_success_does_not_reset_other_attempts(self):
        for _ in range(9):
            result = self.client.post(
                LOGIN, {"username": "another", "password": "wrong"},
                format="json", HTTP_X_CSRFTOKEN=self.token,
            )
            self.assertEqual(result.status_code, 401)
        token = self.login()
        result = self.client.post(
            LOGIN, self.credentials, format="json", HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(result.status_code, 429)

    def test_signup_rejects_invalid_unicode_and_reserved_owner(self):
        for username, password, status in [
            ("member", chr(0xD800), 400), ("Reserved", self.password, 409),
        ]:
            with self.settings(HIVORA_OWNER_USERNAME="reserved"):
                result = self.client.post(
                    "/api/auth/signup/",
                    json.dumps({"username": username, "password": password,
                                "email": f"{username}@example.com"}),
                    content_type="application/json", HTTP_X_CSRFTOKEN=self.token,
                )
                self.assertEqual(result.status_code, status)

    def test_login_throttle_reserves_attempts_before_password_verification(self):
        with patch("core.auth_views.authenticate", return_value=None) as authenticate:
            for _ in range(10):
                result = self.client.post(
                    LOGIN, self.credentials, format="json", HTTP_X_CSRFTOKEN=self.token
                )
                self.assertEqual(result.status_code, 401)
            limited = self.client.post(
                LOGIN, self.credentials, format="json", HTTP_X_CSRFTOKEN=self.token
            )
        self.assertEqual(limited.status_code, 429)
        self.assertGreater(int(limited["Retry-After"]), 0)
        self.assertEqual(authenticate.call_count, 10)


@override_settings(
    HIVORA_OWNER_USERNAME="owner",
    PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"],
)
class OwnerProvisioningTests(TestCase):
    def bootstrap(self, password):
        out = StringIO()
        with patch.dict("os.environ", {"HIVORA_OWNER_PASSWORD": password}):
            call_command("bootstrap_owner", stdout=out)
        self.assertNotIn(password, out.getvalue())

    def test_redeployment_preserves_existing_owner_and_password(self):
        password = secrets.token_urlsafe(32)
        self.bootstrap(password)
        self.bootstrap(secrets.token_urlsafe(32))
        user = get_user_model().objects.get()
        self.assertTrue(user.is_active and user.is_staff and user.is_superuser)
        self.assertNotEqual(user.password, password)
        self.assertTrue(user.check_password(password))

    def test_redeployment_cannot_silently_change_owner(self):
        self.bootstrap(secrets.token_urlsafe(32))
        with (
            override_settings(HIVORA_OWNER_USERNAME="new-owner"),
            self.assertRaises(CommandError),
        ):
            self.bootstrap(secrets.token_urlsafe(32))
        self.assertEqual(get_user_model().objects.get().username, "owner")

    def test_weak_or_missing_password_cannot_bootstrap(self):
        for password in ("", secrets.token_urlsafe(5), "0" * 20):
            with self.assertRaises(CommandError):
                self.bootstrap(password)
        self.assertFalse(get_user_model().objects.exists())

    def test_configured_bootstrap_password_is_removed_from_provider_text(self):
        password = secrets.token_urlsafe(32)
        with patch.dict("os.environ", {"HIVORA_OWNER_PASSWORD": password}):
            self.assertNotIn(password, clean_text("Response " + password))
