import importlib.util
import os
import secrets
from pathlib import Path
from unittest.mock import patch

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase

from hivora.config import database_config


def read_settings(**env):
    # Execute the real settings module without inheriting developer credentials.
    with patch.dict(os.environ, env, clear=True), patch("dotenv.load_dotenv"):
        spec = importlib.util.find_spec("hivora.settings")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return vars(module)


class ConfigurationTests(SimpleTestCase):
    def test_blank_secret_stops_startup(self):
        with self.assertRaisesMessage(ImproperlyConfigured, "DJANGO_SECRET_KEY"):
            read_settings(DJANGO_SECRET_KEY="  ")

    def test_debug_requires_explicit_opt_in(self):
        key = secrets.token_urlsafe(64)
        self.assertFalse(read_settings(DJANGO_SECRET_KEY=key)["DEBUG"])
        for value, expected in (("false", False), ("tru", False), ("TRUE", True)):
            config = read_settings(DJANGO_SECRET_KEY=key, DJANGO_DEBUG=value)
            self.assertIs(config["DEBUG"], expected)
            self.assertEqual(config["HIVORA_OWNER_USERNAME"], "")

    def test_local_sqlite_fallback_and_override(self):
        base = Path.cwd()
        self.assertEqual(database_config("", base)["NAME"], base / "db.sqlite3")
        db = database_config("sqlite:///other.sqlite3", base)
        self.assertEqual(db["NAME"], "other.sqlite3")

    def test_render_requires_hosts_postgres_and_tls(self):
        env = {"RENDER": "true", "DJANGO_SECRET_KEY": secrets.token_urlsafe(64)}
        with self.assertRaisesMessage(ImproperlyConfigured, "ALLOWED_HOSTS"):
            read_settings(**env)
        env["ALLOWED_HOSTS"] = "demo.example"
        for url in (
            "",
            "sqlite:///db.sqlite3",
            "postgres://db.example/main?sslmode=disable",
        ):
            with self.subTest(url=url), self.assertRaises(ImproperlyConfigured):
                read_settings(**env, DATABASE_URL=url)

    def test_render_configuration_preserves_neon_options(self):
        config = read_settings(
            DJANGO_SECRET_KEY=secrets.token_urlsafe(64),
            RENDER="true",
            DJANGO_DEBUG="true",
            ALLOWED_HOSTS="demo.example, api.example ",
            DATABASE_URL="postgresql://db.example/main?channel_binding=require",
        )
        self.assertTrue(config["SESSION_COOKIE_SECURE"])
        self.assertTrue(config["CSRF_COOKIE_SECURE"])
        self.assertFalse(config["DEBUG"])
        self.assertTrue(config["SECURE_SSL_REDIRECT"])
        self.assertEqual(config["ALLOWED_HOSTS"], ["demo.example", "api.example"])
        db = config["DATABASES"]["default"]
        self.assertEqual(db["ENGINE"], "django.db.backends.postgresql")
        self.assertEqual(db["OPTIONS"]["sslmode"], "require")
        self.assertEqual(db["OPTIONS"]["channel_binding"], "require")
        self.assertTrue(db["DISABLE_SERVER_SIDE_CURSORS"])
        self.assertEqual(config["SECURE_HSTS_SECONDS"], 31536000)
        self.assertFalse(config["SECURE_HSTS_INCLUDE_SUBDOMAINS"])
        self.assertFalse(config["SECURE_HSTS_PRELOAD"])
        # No SMTP configured on Render: mail is dropped, never crashes.
        self.assertFalse(config["HIVORA_EMAIL_CONFIGURED"])
        self.assertTrue(config["EMAIL_BACKEND"].endswith("dummy.EmailBackend"))

    def test_email_backend_selection_from_env(self):
        key = secrets.token_urlsafe(64)
        local = read_settings(DJANGO_SECRET_KEY=key)
        self.assertTrue(local["EMAIL_BACKEND"].endswith("console.EmailBackend"))
        smtp = read_settings(
            DJANGO_SECRET_KEY=key,
            EMAIL_HOST="smtp.example.com",
            EMAIL_HOST_USER="mailer@example.com",
        )
        self.assertTrue(smtp["EMAIL_BACKEND"].endswith("smtp.EmailBackend"))
        self.assertTrue(smtp["HIVORA_EMAIL_CONFIGURED"])
        self.assertEqual(smtp["EMAIL_PORT"], 587)
        self.assertTrue(smtp["EMAIL_USE_TLS"])
        self.assertFalse(smtp["EMAIL_USE_SSL"])
        self.assertEqual(smtp["DEFAULT_FROM_EMAIL"], "mailer@example.com")
        ssl = read_settings(
            DJANGO_SECRET_KEY=key,
            EMAIL_HOST="smtp.example.com",
            EMAIL_USE_SSL="true",
        )
        self.assertEqual(ssl["EMAIL_PORT"], 465)
        self.assertFalse(ssl["EMAIL_USE_TLS"])
        with self.assertRaises(ImproperlyConfigured):
            read_settings(
                DJANGO_SECRET_KEY=key,
                EMAIL_HOST="smtp.example.com",
                EMAIL_USE_TLS="true",
                EMAIL_USE_SSL="true",
            )
        with self.assertRaises(ImproperlyConfigured):
            read_settings(DJANGO_SECRET_KEY=key, EMAIL_PORT="not-a-port")
