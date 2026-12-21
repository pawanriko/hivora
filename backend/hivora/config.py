"""Small, independently testable environment parsers."""

import dj_database_url
from django.core.exceptions import ImproperlyConfigured


def is_true(value):
    return value.strip().lower() in ("true", "1", "yes", "on")


def database_config(url, base_dir, *, hosted=False):
    url = url.strip()
    if not url and not hosted:
        return {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": base_dir / "db.sqlite3",
            "OPTIONS": {"transaction_mode": "IMMEDIATE", "timeout": 20},
        }
    try:
        db = dj_database_url.parse(url)
    except ValueError:
        raise ImproperlyConfigured("Invalid DATABASE_URL.") from None
    if db["ENGINE"] == "django.db.backends.sqlite3" and not hosted:
        db.setdefault("OPTIONS", {}).update(transaction_mode="IMMEDIATE", timeout=20)
        return db
    if db["ENGINE"] != "django.db.backends.postgresql" or not db["NAME"]:
        raise ImproperlyConfigured(
            "A PostgreSQL DATABASE_URL with a database name is required."
        )
    # Transaction poolers can switch server connections between transactions.
    db["DISABLE_SERVER_SIDE_CURSORS"] = True
    if hosted or db["HOST"] not in ("", "localhost", "127.0.0.1", "::1"):
        mode = db.setdefault("OPTIONS", {}).setdefault("sslmode", "require")
        if mode not in ("require", "verify-ca", "verify-full"):
            raise ImproperlyConfigured("Remote PostgreSQL requires TLS.")
    return db
