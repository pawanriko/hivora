"""Email verification and password reset (required signup email, soft gate)."""

import re
from unittest.mock import patch
from urllib.parse import unquote

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.test import override_settings
from rest_framework.test import APITestCase

from core.models import UserProfile

SESSION = "/api/auth/session/"
SIGNUP = "/api/auth/signup/"
LOGIN = "/api/auth/login/"
RESET_REQUEST = "/api/auth/password-reset/request/"
RESET_CONFIRM = "/api/auth/password-reset/confirm/"
VERIFY = "/api/auth/email-verification/verify/"
RESEND = "/api/auth/email-verification/resend/"
STRONG = "correct-horse-battery-42"
NEW_STRONG = "another-strong-passphrase-7"


def token_from(message):
    match = re.search(r"token=([^\s]+)", message.body)
    assert match, message.body
    return unquote(match.group(1))


@override_settings(
    HIVORA_OWNER_USERNAME="owner",
    HIVORA_OWNER_EMAIL="owner@example.com",
    PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"],
)
class AccountEmailTests(APITestCase):
    def setUp(self):
        cache.clear()
        mail.outbox = []
        user_model = get_user_model()
        self.owner = user_model.objects.create_user(
            username="owner", password=STRONG, is_staff=True
        )
        self.alice = user_model.objects.create_user(
            username="alice", password=STRONG, email="alice@example.com"
        )
        self.no_email = user_model.objects.create_user(
            username="noemail", password=STRONG
        )

    def csrf(self):
        return self.client.get(SESSION).json()["csrfToken"]

    def post(self, path, payload):
        return self.client.post(
            path, payload, format="json", HTTP_X_CSRFTOKEN=self.csrf()
        )

    # --- signup with required email -------------------------------------
    def test_signup_with_email_stores_it_and_sends_verification(self):
        result = self.post(
            SIGNUP,
            {"username": "newuser", "password": STRONG, "email": "New@Example.COM"},
        )
        self.assertEqual(result.status_code, 200, result.content)
        data = result.json()
        self.assertEqual(data["email"], "New@example.com")
        self.assertFalse(data["email_verified"])
        # The recovery code is still issued alongside email verification.
        self.assertTrue(data["recovery_code"])
        user = get_user_model().objects.get(username="newuser")
        self.assertEqual(user.email, "New@example.com")
        self.assertFalse(user.hivora_profile.email_verified)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["New@example.com"])
        self.assertIn("/verify-email?token=", mail.outbox[0].body)

    def test_signup_without_email_is_rejected(self):
        for payload in (
            {"username": "plainuser", "password": STRONG},
            {"username": "plainuser", "password": STRONG, "email": ""},
            {"username": "plainuser", "password": STRONG, "email": None},
        ):
            result = self.post(SIGNUP, payload)
            self.assertEqual(result.status_code, 400, result.content)
            self.assertIn("required", result.json()["detail"])
        self.assertFalse(
            get_user_model().objects.filter(username="plainuser").exists()
        )
        self.assertEqual(mail.outbox, [])

    def test_existing_user_without_email_still_logs_in(self):
        # Accounts created before email was required are unaffected; the
        # banner prompts them to add one (see resend test below).
        result = self.post(
            LOGIN, {"username": "noemail", "password": STRONG}
        )
        self.assertEqual(result.status_code, 200, result.content)
        self.assertIsNone(result.json()["email"])
        self.assertFalse(result.json()["email_verified"])

    def test_anonymous_session_hides_email_fields(self):
        data = self.client.get(SESSION).json()
        self.assertFalse(data["authenticated"])
        self.assertIsNone(data["email"])
        self.assertFalse(data["email_verified"])

    def test_signup_rejects_invalid_and_duplicate_email(self):
        result = self.post(
            SIGNUP,
            {"username": "badmail", "password": STRONG, "email": "not-an-email"},
        )
        self.assertEqual(result.status_code, 400)
        self.assertFalse(get_user_model().objects.filter(username="badmail").exists())
        result = self.post(
            SIGNUP,
            {"username": "copycat", "password": STRONG, "email": "ALICE@example.com"},
        )
        self.assertEqual(result.status_code, 409)
        # The owner's configured recovery address cannot be claimed either.
        result = self.post(
            SIGNUP,
            {"username": "squatter", "password": STRONG, "email": "Owner@Example.com"},
        )
        self.assertEqual(result.status_code, 409)

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.dummy.EmailBackend")
    def test_signup_and_reset_survive_unconfigured_smtp(self):
        result = self.post(
            SIGNUP,
            {"username": "nomail", "password": STRONG, "email": "nomail@example.com"},
        )
        self.assertEqual(result.status_code, 200, result.content)
        self.client.post("/api/auth/logout/", {}, format="json")
        result = self.post(RESET_REQUEST, {"identifier": "alice"})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(mail.outbox, [])

    # --- verification ----------------------------------------------------
    def test_verify_flow_marks_profile_verified(self):
        self.post(
            SIGNUP,
            {"username": "verifyme", "password": STRONG, "email": "v@example.com"},
        )
        token = token_from(mail.outbox[0])
        result = self.post(VERIFY, {"token": token})
        self.assertEqual(result.status_code, 200, result.content)
        self.assertTrue(result.json()["email_verified"])
        profile = UserProfile.objects.get(user__username="verifyme")
        self.assertTrue(profile.email_verified)
        self.assertIsNotNone(profile.email_verified_at)

    def test_verify_rejects_invalid_and_expired_tokens(self):
        self.post(
            SIGNUP,
            {"username": "verifyme", "password": STRONG, "email": "v@example.com"},
        )
        token = token_from(mail.outbox[0])
        self.assertEqual(self.post(VERIFY, {"token": token + "x"}).status_code, 400)
        self.assertEqual(self.post(VERIFY, {"token": "garbage"}).status_code, 400)
        raw = self.client.post(
            VERIFY,
            data='{"token": "\\ud800"}',
            content_type="application/json",
            HTTP_X_CSRFTOKEN=self.csrf(),
        )
        self.assertEqual(raw.status_code, 400)
        with patch("core.account_email.VERIFY_MAX_AGE", -1):
            self.assertEqual(self.post(VERIFY, {"token": token}).status_code, 400)
        profile = UserProfile.objects.get(user__username="verifyme")
        self.assertFalse(profile.email_verified)

    def test_resend_requires_auth_and_can_set_email_for_existing_user(self):
        self.assertEqual(self.post(RESEND, {}).status_code, 403)
        self.client.force_login(self.no_email)
        self.assertEqual(self.post(RESEND, {}).status_code, 400)
        result = self.post(RESEND, {"email": "added@example.com"})
        self.assertEqual(result.status_code, 200, result.content)
        self.no_email.refresh_from_db()
        self.assertEqual(self.no_email.email, "added@example.com")
        self.assertEqual(len(mail.outbox), 1)
        # Immediate resend hits the per-account cooldown, no second mail.
        result = self.post(RESEND, {})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(len(mail.outbox), 1)

    def test_resend_rate_limited_and_verified_user_gets_no_mail(self):
        self.client.force_login(self.alice)
        for _ in range(5):
            self.assertEqual(self.post(RESEND, {}).status_code, 200)
        self.assertEqual(self.post(RESEND, {}).status_code, 429)
        cache.clear()
        UserProfile.objects.create(user=self.alice, email_verified=True)
        mail.outbox = []
        result = self.post(RESEND, {})
        self.assertEqual(result.status_code, 200)
        self.assertTrue(result.json()["email_verified"])
        self.assertEqual(mail.outbox, [])

    # --- password reset --------------------------------------------------
    def test_reset_request_is_enumeration_safe(self):
        bodies = []
        for identifier in ("ghost", "noemail", "alice", "alice@example.com"):
            result = self.post(RESET_REQUEST, {"identifier": identifier})
            self.assertEqual(result.status_code, 200)
            bodies.append(result.content)
        self.assertEqual(len(set(bodies)), 1)
        # Only alice has an address; the second ask hits the cooldown.
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["alice@example.com"])
        self.assertIn("/reset-password?token=", mail.outbox[0].body)

    def test_reset_request_reaches_owner_via_configured_email(self):
        result = self.post(RESET_REQUEST, {"identifier": "owner@example.com"})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["owner@example.com"])

    def test_reset_request_rate_limited(self):
        for _ in range(5):
            self.assertEqual(
                self.post(RESET_REQUEST, {"identifier": "ghost"}).status_code, 200
            )
        self.assertEqual(
            self.post(RESET_REQUEST, {"identifier": "ghost"}).status_code, 429
        )

    def test_reset_confirm_flow_and_token_single_use(self):
        self.post(RESET_REQUEST, {"identifier": "alice"})
        token = token_from(mail.outbox[0])
        weak = self.post(RESET_CONFIRM, {"token": token, "password": "short"})
        self.assertEqual(weak.status_code, 400)
        result = self.post(RESET_CONFIRM, {"token": token, "password": NEW_STRONG})
        self.assertEqual(result.status_code, 200, result.content)
        # Token dies with the password change; reuse is rejected.
        reuse = self.post(RESET_CONFIRM, {"token": token, "password": STRONG})
        self.assertEqual(reuse.status_code, 400)
        # Following the emailed link also verified the address.
        self.assertTrue(
            UserProfile.objects.get(user=self.alice).email_verified
        )
        old = self.post(LOGIN, {"username": "alice", "password": STRONG})
        self.assertEqual(old.status_code, 401)
        new = self.post(LOGIN, {"username": "alice", "password": NEW_STRONG})
        self.assertEqual(new.status_code, 200, new.content)

    def test_reset_confirm_rejects_invalid_and_expired_tokens(self):
        self.post(RESET_REQUEST, {"identifier": "alice"})
        token = token_from(mail.outbox[0])
        bad = self.post(
            RESET_CONFIRM, {"token": token + "x", "password": NEW_STRONG}
        )
        self.assertEqual(bad.status_code, 400)
        with patch("core.account_email.RESET_MAX_AGE", -1):
            expired = self.post(
                RESET_CONFIRM, {"token": token, "password": NEW_STRONG}
            )
        self.assertEqual(expired.status_code, 400)
        self.alice.refresh_from_db()
        self.assertTrue(self.alice.check_password(STRONG))
