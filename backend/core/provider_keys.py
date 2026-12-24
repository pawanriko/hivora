"""Resolve saved in-app provider keys for execution.

Multi-user app: saved enabled keys for the free providers
(openrouter/gemini/groq) feed core.llm.chat. Server env keys are the
owner's own fallback and are never spent on other users' runs.
Coding-tool and custom connections are stored-only (labelled as such
in the UI) and never used here.
"""

import os

from django.conf import settings
from django.contrib.auth import get_user_model

from .models import ProviderConnection, UserProfile
from .permissions import is_owner
from .secrets_box import decrypt_secret

FREE_KINDS = ("openrouter", "gemini", "groq")
_ENV_KEYS = {
    "openrouter": "OPENROUTER_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "groq": "GROQ_API_KEY",
}


def owner_user():
    username = getattr(settings, "HIVORA_OWNER_USERNAME", "") or ""
    if not username:
        return None
    try:
        return get_user_model().objects.filter(username=username).first()
    except Exception:
        return None


def saved_credentials(user):
    """{provider: {"key": ..., "model": ...}} for enabled saved free keys."""
    if user is None or not getattr(user, "pk", None):
        return {}
    credentials = {}
    rows = ProviderConnection.objects.filter(
        user=user, kind__in=FREE_KINDS, enabled=True
    )
    for conn in rows:
        key = decrypt_secret(conn.api_key_encrypted)
        if key:
            credentials[conn.kind] = {"key": key, "model": conn.model or ""}
    return credentials


def env_keys_allowed(user):
    """Server env provider keys belong to the owner alone.

    user=None is the server/CLI context (health, management command),
    never a public request path.
    """
    return user is None or is_owner(user)


def provider_configured(user=None):
    """{provider: bool} — saved key, or env key for the owner only."""
    saved = saved_credentials(user)
    allow_env = env_keys_allowed(user)
    return {
        kind: kind in saved
        or (allow_env and bool(os.getenv(_ENV_KEYS[kind], "").strip()))
        for kind in FREE_KINDS
    }


def any_provider_configured(user=None):
    return any(provider_configured(user).values())


def profile_context(user):
    """Short personalization block from onboarding answers, or ''."""
    if user is None or not getattr(user, "pk", None):
        return ""
    profile = UserProfile.objects.filter(user=user).first()
    if profile is None:
        return ""
    answers = profile.answers or {}
    parts = []
    if profile.display_name:
        parts.append(f"User name: {profile.display_name}")
    use_case = answers.get("use_case")
    if isinstance(use_case, list) and use_case:
        parts.append("Uses Hivora for: " + ", ".join(str(v) for v in use_case[:6]))
    elif isinstance(use_case, str) and use_case:
        parts.append("Uses Hivora for: " + use_case)
    if answers.get("work_type"):
        parts.append(f"Work type: {answers['work_type']}")
    if answers.get("goal"):
        parts.append(f"Goal: {answers['goal']}")
    if not parts:
        return ""
    return "User profile (personalize for this):\n" + "\n".join(parts)[:600]
