import base64
import hashlib
import json
import os
import secrets
from io import BytesIO
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from core.models import Agent, Automation, ProviderConnection, Run, Task
from core.oauth_views import PROVIDERS, SESSION_KEY


@override_settings(HIVORA_OWNER_USERNAME="owner", ALLOWED_HOSTS=["hivora.onrender.com"])
class OAuthFlowTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user("owner", is_staff=True)
        env = {key: secrets.token_urlsafe() for config in PROVIDERS.values()
               for key in (config["client_id_env"], config["client_secret_env"])}
        env.update(HIVORA_OWNER_EMAIL="owner@example.org", HIVORA_OWNER_GITHUB_USERNAME="Owner")
        self.enterContext(patch.dict(os.environ, env))
        self.enterContext(patch("core.views.kick_worker"))
        self.http = self.enterContext(patch("core.oauth_views._open"))

    def get(self, path, params=None):
        return self.client.get(path, params, secure=True, HTTP_HOST="hivora.onrender.com")

    def start(self, provider):
        location = self.get(f"/api/auth/oauth/{provider}/start/")["Location"]
        self.assertTrue(location.startswith(PROVIDERS[provider]["authorize_url"] + "?"))
        self.query = parse_qs(urlsplit(location).query)
        return {"state": self.query["state"][0], "code": secrets.token_urlsafe()}

    def callback(self, provider, params):
        return self.get(f"/api/auth/oauth/{provider}/callback/", params)["Location"]

    def responses(self, identity):
        self.token = secrets.token_urlsafe()
        self.http.side_effect = [
            BytesIO(json.dumps(data).encode())
            for data in ({"access_token": self.token}, identity)
        ]

    def test_exchange_and_replay(self):
        for provider, identity in [
            ("google", {"sub": "123", "email": "Owner@example.org", "email_verified": True}),
            ("github", {"id": 42, "login": "OWNER"}),
        ]:
            with self.subTest(provider=provider):
                self.http.reset_mock()
                self.responses(identity)
                params = self.start(provider)
                uri = f"https://hivora.onrender.com/api/auth/oauth/{provider}/callback/"
                self.assertEqual(self.query["redirect_uri"], [uri])
                self.assertEqual(self.callback(provider, params), "/")
                exchange, profile = [call.args[0] for call in self.http.call_args_list]
                self.assertEqual(exchange.full_url, PROVIDERS[provider]["token_url"])
                body = parse_qs(exchange.data.decode())
                self.assertEqual(body["redirect_uri"], [uri])
                self.assertEqual(body["code"], [params["code"]])
                verifier = body["code_verifier"][0].encode()
                challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier).digest())
                self.assertEqual(self.query["code_challenge"], [challenge.rstrip(b"=").decode()])
                self.assertEqual(profile.full_url, PROVIDERS[provider]["userinfo_url"])
                self.assertEqual(profile.get_header("Authorization"), "Bearer " + self.token)
                self.assertTrue(self.get("/api/auth/session/").json()["is_owner"])
                self.assertEqual(self.callback(provider, params), f"/?auth_error={provider}")
                self.assertEqual(self.http.call_count, 2)
                self.client.logout()

    def test_invalid_callbacks_never_exchange(self):
        for extra in [{"state": ["x", "y"]}, {"state": "ñ"}, {"error": "access_denied"}, {"code": ["a", "b"]}]:
            params = self.start("google")
            self.assertEqual(self.callback("google", params | extra), "/?auth_error=google")
        self.assertEqual(self.callback("github", self.start("google")), "/?auth_error=github")
        params = self.start("github")
        session = self.client.session
        session[SESSION_KEY]["expires"] = 1
        session.save()
        self.assertEqual(self.callback("github", params), "/?auth_error=github")
        self.http.assert_not_called()

    def test_invalid_identity_and_revoked_owner(self):
        for identity in [{"sub": "123", "email": "owner@example.org", "email_verified": "true"},
                         {"email": "é@example.org", "email_verified": True}]:
            self.responses(identity)
            self.assertEqual(self.callback("google", self.start("google")), "/?auth_error=google")
        self.owner.is_staff = False
        self.owner.save()
        self.responses({"id": 42, "login": "owner"})
        self.assertEqual(self.callback("github", self.start("github")), "/?auth_error=github")
        self.assertFalse(self.get("/api/auth/session/").json()["authenticated"])
        self.assertEqual(get_user_model().objects.count(), 1)

    def test_provider_failure(self):
        for failure in [TimeoutError(), BytesIO(b"bad json"), BytesIO(b"{}")]:
            self.http.side_effect = [failure]
            self.assertEqual(self.callback("github", self.start("github")), "/?auth_error=github")
            self.assertFalse(self.get("/api/auth/session/").json()["authenticated"])

    def test_partial_configuration(self):
        for provider, config in PROVIDERS.items():
            for key in ("client_id_env", "client_secret_env"):
                with patch.dict(os.environ, {config[key]: " "}):
                    self.assertFalse(self.get("/api/auth/session/").json()["oauth"][provider])
                    self.assertEqual(self.get(f"/api/auth/oauth/{provider}/start/")["Location"],
                                     f"/?auth_error={provider}")
                    self.assertEqual(self.callback(provider, {}), f"/?auth_error={provider}")
        self.http.assert_not_called()

    def sign_in(self, provider, identity):
        self.responses(identity)
        self.assertEqual(self.callback(provider, self.start(provider)), "/")
        return get_user_model().objects.get(pk=self.client.session["_auth_user_id"])

    def test_google_signup_and_return_without_owner_setting(self):
        os.environ.pop("HIVORA_OWNER_EMAIL")
        profile = {"sub": "501", "email": "New@example.org", "email_verified": True}
        user = self.sign_in("google", profile)
        self.assertEqual(user.email, "new@example.org")
        self.assertFalse(user.has_usable_password() or user.is_staff or user.is_superuser)
        self.client.logout()
        self.assertEqual(self.sign_in("google", profile), user)

    def test_github_rename_and_private_email(self):
        os.environ.pop("HIVORA_OWNER_GITHUB_USERNAME")
        user = self.sign_in("github", {"id": 22, "login": "member"})
        self.assertFalse(user.email or user.has_usable_password() or user.is_staff)
        self.client.logout()
        self.assertEqual(self.sign_in("github", {
            "id": 22, "login": "renamed", "email": "owner@example.org",
        }), user)

    def test_owner_workspace_and_recycled_github_name(self):
        run = Run.objects.create(user=self.owner, goal="existing")
        auto = Automation.objects.create(user=self.owner, name="existing", goal="existing")
        for provider, profile in [
            ("github", {"id": 11, "login": "Owner"}),
            ("google", {"sub": "11", "email": "owner@example.org", "email_verified": True}),
        ]:
            self.assertEqual(self.sign_in(provider, profile), self.owner)
            self.assertEqual(self.get(f"/api/runs/{run.pk}/").status_code, 200)
            self.assertEqual(self.get(f"/api/automations/{auto.pk}/").status_code, 200)
            self.client.logout()
        self.responses({"id": 12, "login": "owner"})
        self.assertEqual(self.callback("github", self.start("github")), "/?auth_error=github")
        self.assertEqual(get_user_model().objects.count(), 1)

    def test_google_conflict_never_links_password_account(self):
        get_user_model().objects.create_user("existing", "Member@example.org", secrets.token_urlsafe())
        for verified, error in [(False, "google"), (True, "account_exists")]:
            self.responses({"sub": "777", "email": "member@example.org", "email_verified": verified})
            self.assertEqual(self.callback("google", self.start("google")), "/?auth_error=" + error)
            self.assertNotIn("_auth_user_id", self.client.session)
        self.assertEqual(get_user_model().objects.count(), 2)

    def test_cross_provider_workspace_isolation(self):
        alice = self.sign_in("github", {"id": 51, "login": "alice"})
        run = Run.objects.create(user=alice, goal="private")
        auto = Automation.objects.create(user=alice, name="private", goal="private")
        ProviderConnection.objects.create(user=alice, kind="groq", name="private")
        Agent.for_user(alice).update(name="private")
        Agent.objects.create(slug="owner-custom", name="private")
        self.client.logout()
        bob = self.sign_in("google", {"sub": "51", "email": "bob@example.org", "email_verified": True})
        self.assertNotEqual(alice, bob)
        for path in ("runs", "automations", "provider-connections"):
            self.assertEqual(self.get(f"/api/{path}/").json(), [])
        self.assertEqual(self.get(f"/api/runs/{run.pk}/").status_code, 404)
        self.assertEqual(self.get(f"/api/automations/{auto.pk}/").status_code, 404)
        self.assertEqual(self.get("/api/agents/owner-custom/").status_code, 404)
        agents = self.get("/api/agents/").json()
        self.assertTrue(agents)
        self.assertNotIn("private", [agent["name"] for agent in agents])

    def test_historical_task_hides_owner_edits(self):
        member = self.sign_in("github", {"id": 71, "login": "member"})
        run = Run.objects.create(user=member, goal="past work")
        agent = Agent.objects.create(slug="researcher", name="owner edit")
        Task.objects.create(run=run, agent=agent, title="past task")
        task = self.get(f"/api/runs/{run.pk}/").json()["tasks"][0]
        self.assertEqual(task["agent"]["slug"], "researcher")
        self.assertNotEqual(task["agent"]["name"], "owner edit")

    def test_inactive_and_missing_subject_rejected(self):
        profile = {"id": 71, "login": "member"}
        member = self.sign_in("github", profile)
        self.client.logout()
        member.is_active = False
        member.save()
        for identity in (profile, {"login": "member"}, {"id": True, "login": "owner"}):
            self.responses(identity)
            self.assertEqual(self.callback("github", self.start("github")), "/?auth_error=github")
            self.assertNotIn("_auth_user_id", self.client.session)
