"""Test package.

Most tests act as the workspace owner with the provider HTTP layer mocked,
so give the owner a dummy env provider key by default: run/automation
creation now preflights for a usable key and would otherwise refuse to
queue anything. Env keys count only for the owner, so public-user tests
are unaffected. Tests for the no-key behaviour blank the provider env
vars explicitly (patch.dict), which overrides this default.

The cache is cleared before every test so per-user throttles (auth,
run/automation creation) cannot leak allowance between tests that reuse
the same owner account id. Production never imports this package.
"""

import os

os.environ.setdefault("GROQ_API_KEY", "test-owner-groq-key")

from django.core.cache import cache  # noqa: E402
from django.test import TransactionTestCase  # noqa: E402

_pre_setup = TransactionTestCase.__dict__["_pre_setup"].__func__


@classmethod
def _pre_setup_with_clean_cache(cls):
    cache.clear()
    return _pre_setup(cls)


TransactionTestCase._pre_setup = _pre_setup_with_clean_cache


def give_saved_key(user, kind="groq"):
    """Connect a dummy saved provider key so run-gate preflight passes."""
    from core.models import ProviderConnection
    from core.secrets_box import encrypt_secret

    return ProviderConnection.objects.create(
        user=user,
        kind=kind,
        api_key_encrypted=encrypt_secret("test-saved-provider-key"),
        enabled=True,
    )
