"""Phase 7: onboarding profile, provider connections, connectors/MCP."""

import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from core.models import Connector, ProviderConnection, UserProfile
from core.secrets_box import decrypt_secret, encrypt_secret, masked


@override_settings(HIVORA_OWNER_USERNAME="owner")
class Phase7Base(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user(
            "owner", password="pw", is_staff=True
        )
        self.client = APIClient()
        self.client.force_authenticate(self.owner)


class ProfileTests(Phase7Base):
    def test_profile_created_empty_then_updated(self):
        response = self.client.get("/api/profile/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["display_name"], "")
        self.assertFalse(response.data["onboarding_completed"])
        response = self.client.patch(
            "/api/profile/",
            {
                "display_name": "Pawan",
                "answers": {"use_case": "coding", "interests": ["agents", "automation"]},
                "onboarding_completed": True,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["display_name"], "Pawan")
        profile = UserProfile.objects.get(user=self.owner)
        self.assertTrue(profile.onboarding_completed)
        self.assertEqual(profile.answers["use_case"], "coding")

    def test_tour_flag_and_replay_reset(self):
        self.client.patch("/api/profile/", {"tour_completed": True}, format="json")
        response = self.client.get("/api/profile/")
        self.assertTrue(response.data["tour_completed"])
        self.client.patch("/api/profile/", {"tour_completed": False}, format="json")
        self.assertFalse(UserProfile.objects.get(user=self.owner).tour_completed)

    def test_profile_rejects_bad_input(self):
        for payload in (
            {"display_name": 5},
            {"answers": {"x": {"nested": 1}}},
            {"onboarding_completed": "yes"},
            {"unknown": 1},
            {},
        ):
            response = self.client.patch("/api/profile/", payload, format="json")
            self.assertEqual(response.status_code, 400, payload)

    def test_profile_requires_owner(self):
        anon = APIClient()
        self.assertIn(anon.get("/api/profile/").status_code, (401, 403))


class ProviderConnectionTests(Phase7Base):
    def test_free_provider_key_encrypted_and_masked(self):
        response = self.client.post(
            "/api/provider-connections/",
            {"kind": "openrouter", "api_key": "sk-or-secret-1234567890"},
            format="json",
        )
        self.assertEqual(response.status_code, 201)
        self.assertTrue(response.data["has_key"])
        self.assertNotIn("sk-or-secret-1234567890", json.dumps(response.data))
        conn = ProviderConnection.objects.get(user=self.owner, kind="openrouter")
        self.assertNotIn("sk-or-secret", conn.api_key_encrypted)
        self.assertEqual(decrypt_secret(conn.api_key_encrypted), "sk-or-secret-1234567890")

    def test_predefined_kind_upserts_not_duplicates(self):
        self.client.post(
            "/api/provider-connections/",
            {"kind": "groq", "api_key": "gsk-first-key-1111"},
            format="json",
        )
        response = self.client.post(
            "/api/provider-connections/",
            {"kind": "groq", "api_key": "gsk-second-key-2222"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            ProviderConnection.objects.filter(user=self.owner, kind="groq").count(), 1
        )
        listing = self.client.get("/api/provider-connections/")
        self.assertNotIn("gsk-second", json.dumps(listing.data))

    def test_custom_provider_requires_name_and_url(self):
        response = self.client.post(
            "/api/provider-connections/", {"kind": "custom"}, format="json"
        )
        self.assertEqual(response.status_code, 400)
        response = self.client.post(
            "/api/provider-connections/",
            {
                "kind": "custom",
                "name": "My API",
                "base_url": "https://api.example.com/v1",
                "model": "some-model",
                "api_key": "custom-key-9999",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["name"], "My API")

    def test_coding_tool_kinds_and_delete(self):
        for kind in ("codex", "chatgpt", "cursor", "claude"):
            response = self.client.post(
                "/api/provider-connections/",
                {"kind": kind, "api_key": kind + "-key-123456"},
                format="json",
            )
            self.assertEqual(response.status_code, 201, kind)
        conn = ProviderConnection.objects.get(user=self.owner, kind="claude")
        response = self.client.delete(f"/api/provider-connections/{conn.pk}/")
        self.assertEqual(response.status_code, 204)
        self.assertFalse(ProviderConnection.objects.filter(pk=conn.pk).exists())

    def test_patch_can_clear_key_and_disable(self):
        created = self.client.post(
            "/api/provider-connections/",
            {"kind": "gemini", "api_key": "gem-key-123456"},
            format="json",
        ).data
        response = self.client.patch(
            f"/api/provider-connections/{created['id']}/",
            {"api_key": "", "enabled": False},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.data["has_key"])
        self.assertFalse(response.data["enabled"])

    def test_invalid_kind_and_url_rejected(self):
        self.assertEqual(
            self.client.post(
                "/api/provider-connections/", {"kind": "nope"}, format="json"
            ).status_code,
            400,
        )
        self.assertEqual(
            self.client.post(
                "/api/provider-connections/",
                {"kind": "custom", "name": "X", "base_url": "ftp://x"},
                format="json",
            ).status_code,
            400,
        )


class ConnectorTests(Phase7Base):
    def test_mcp_http_crud(self):
        response = self.client.post(
            "/api/connectors/",
            {"kind": "mcp", "name": "Docs MCP", "url": "https://mcp.example.com/mcp"},
            format="json",
        )
        self.assertEqual(response.status_code, 201)
        cid = response.data["id"]
        self.assertEqual(response.data["status"], "untested")
        response = self.client.patch(
            f"/api/connectors/{cid}/", {"enabled": False}, format="json"
        )
        self.assertFalse(response.data["enabled"])
        self.assertEqual(self.client.delete(f"/api/connectors/{cid}/").status_code, 204)
        self.assertEqual(Connector.objects.count(), 0)

    def test_stdio_stored_only(self):
        response = self.client.post(
            "/api/connectors/",
            {
                "kind": "mcp",
                "name": "Local",
                "transport": "stdio",
                "command": "npx",
                "args": ["-y", "some-mcp-server"],
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["status"], "stored")
        tested = self.client.post(f"/api/connectors/{response.data['id']}/test/", {}, format="json")
        self.assertEqual(tested.data["status"], "stored")
        self.assertIn("stored only", tested.data["last_error"])

    def test_connector_validation(self):
        for payload in (
            {"name": "No URL"},
            {"transport": "stdio", "name": "No command"},
            {"name": "Bad", "url": "not-a-url"},
            {"name": "Bad args", "url": "https://x.example.com", "args": "nope"},
        ):
            response = self.client.post("/api/connectors/", payload, format="json")
            self.assertEqual(response.status_code, 400, payload)

    @patch("core.onboarding_views._public_host", return_value=True)
    @patch("core.onboarding_views._mcp_call")
    def test_mcp_ping_counts_tools(self, mcp_call, _host):
        mcp_call.side_effect = [
            ({"result": {"protocolVersion": "2025-03-26"}}, "sess-1"),
            ({}, "sess-1"),  # notifications/initialized
            ({"result": {"tools": [{"name": "a"}, {"name": "b"}]}}, "sess-1"),
        ]
        created = self.client.post(
            "/api/connectors/",
            {"name": "Live MCP", "url": "https://mcp.example.com/mcp"},
            format="json",
        ).data
        response = self.client.post(f"/api/connectors/{created['id']}/test/", {}, format="json")
        self.assertEqual(response.data["status"], "ok")
        self.assertEqual(response.data["tools_count"], 2)

    @patch("core.onboarding_views._public_host", return_value=False)
    def test_mcp_ping_blocks_private_host(self, _host):
        created = self.client.post(
            "/api/connectors/",
            {"name": "Internal", "url": "http://127.0.0.1:8000/mcp"},
            format="json",
        ).data
        response = self.client.post(f"/api/connectors/{created['id']}/test/", {}, format="json")
        self.assertEqual(response.data["status"], "error")
        self.assertIn("public", response.data["last_error"])


class SecretsBoxTests(TestCase):
    def test_roundtrip_and_mask(self):
        cipher = encrypt_secret("sk-abcdef123456")
        self.assertNotIn("abcdef", cipher)
        self.assertEqual(decrypt_secret(cipher), "sk-abcdef123456")
        self.assertEqual(decrypt_secret("garbage"), "")
        self.assertEqual(masked("sk-abcdef123456"), "sk-••••3456")
        self.assertEqual(masked("short"), "••••")
        self.assertEqual(masked(""), "")
