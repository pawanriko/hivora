from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import override_settings
from rest_framework.test import APIClient, APITestCase

from core.auth_views import ATTEMPTS, WINDOW_SECONDS, _digest
from core.models import RecoveryCode

AUTH = "/api/auth/"
OLD = "private-canyon-945!"
NEW = "dappled-lantern-836!"


@override_settings(HIVORA_OWNER_USERNAME="owner")
class RecoveryTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.code = self.signup("alice")

    def signup(self, username):
        response = self.client.post(
            AUTH + "signup/",
            {"username": username, "password": OLD,
             "email": f"{username}@example.com"},
            format="json",
        )
        self.assertIn("no-store", response["Cache-Control"])
        return response.json()["recovery_code"]

    def reset(self, code, username="alice", password=NEW, confirm=NEW):
        return self.client.post(
            AUTH + "recover/",
            dict(username=username, recovery_code=code, password=password, confirm=confirm),
            format="json",
        )

    def test_hash_only_and_single_use(self):
        self.assertEqual(RecoveryCode.objects.get().digest, _digest(self.code))
        session = self.client.get(AUTH + "session/")
        self.assertNotIn("recovery_code", session.json())
        self.assertIn("default-src 'self'", session["Content-Security-Policy"])
        self.client.logout()
        result = self.reset(self.code)
        self.assertIn("no-store", result["Cache-Control"])
        replacement = result.json()["recovery_code"]
        self.assertNotEqual(self.code, replacement)
        self.assertEqual(self.reset(self.code).status_code, 400)
        self.assertTrue(get_user_model().objects.get(username="alice").check_password(NEW))
        self.assertEqual(self.reset(replacement).status_code, 200)

    def test_cross_account_and_wrong_code(self):
        bob = self.signup("bob")
        self.assertEqual(self.reset(self.code, "bob").status_code, 400)
        self.assertEqual(self.reset(bob).status_code, 400)
        self.assertEqual(self.reset("wrong").status_code, 400)
        for user in get_user_model().objects.all():
            self.assertTrue(user.check_password(OLD))

    def test_regeneration_scoped_to_session(self):
        bob = self.signup("bob")
        replacement = self.client.post(
            AUTH + "regenerate/", {"username": "alice"}, format="json"
        ).json()["recovery_code"]
        self.client.logout()
        self.assertEqual(self.client.post(AUTH + "regenerate/").status_code, 403)
        self.assertEqual(self.reset(bob, "bob").status_code, 400)
        self.assertEqual(self.reset(replacement, "bob").status_code, 200)
        self.assertEqual(self.reset(self.code).status_code, 200)

    def test_validation_preserves_code(self):
        self.assertEqual(self.reset(self.code, confirm="oops").status_code, 400)
        self.assertEqual(self.reset(self.code, "alice", "123", "123").status_code, 400)
        self.assertEqual(self.reset(self.code).status_code, 200)

    def test_owner_excluded_even_with_code(self):
        owner = get_user_model().objects.create_user("owner", password=OLD, is_staff=True)
        self.client.force_login(owner)
        self.assertEqual(self.client.post(AUTH + "regenerate/").status_code, 403)
        RecoveryCode.objects.create(user=owner, digest=_digest(self.code))
        self.assertEqual(self.reset(self.code, "owner").status_code, 400)
        owner.refresh_from_db()
        self.assertTrue(owner.check_password(OLD))

    def test_csrf(self):
        self.client = APIClient(enforce_csrf_checks=True)
        self.assertEqual(self.reset(self.code).status_code, 403)

    def test_limit_across_usernames(self):
        for i in range(ATTEMPTS):
            self.assertEqual(self.reset("wrong", f"user{i}").status_code, 400)
        result = self.reset(self.code)
        self.assertEqual(result.status_code, 429)
        self.assertEqual(result["Retry-After"], str(WINDOW_SECONDS))
