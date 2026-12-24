"""Owner-invoked, single-request provider diagnostics. Never returns model text."""

import time

from . import llm
from .provider_keys import env_keys_allowed, provider_configured, saved_credentials

PROVIDERS = ("auto", "groq", "gemini", "openrouter")
SYSTEM = "You are a connectivity check. Reply with OK only."
USER = "Reply OK."


def smoke_provider(provider, user=None, credential=None):
    """Return a safe JSON-ready diagnostic. No retry, fallback, or user prompt."""
    started = time.monotonic()
    if provider not in PROVIDERS:
        raise ValueError("Provider must be auto, groq, gemini, or openrouter.")
    credentials = saved_credentials(user)
    if provider == "auto":
        configured = provider_configured(user)
        provider = next(
            (name for name in llm.PROVIDER_ORDER if configured.get(name)),
            "openrouter",
        )
    credential = credential if credential is not None else credentials.get(provider)
    model = llm.diagnostic_model(provider, credential)
    prompt = completion = None
    error = None
    try:
        key, model, generate = llm._provider_config(
            provider, credential=credential,
            allow_env_keys=env_keys_allowed(user) or credential is not None,
        )
        result = generate(SYSTEM, USER, key, model, diagnostic=True, extra_secrets=tuple(c.get('key','') for c in credentials.values()))
        prompt, completion = result.usage[-1]
    except llm._ProviderError as exc:
        if exc.usage:
            prompt, completion = exc.usage[-1]
        error = {
            "code": exc.code,
            "message": str(exc),
            "http_status": exc.http_status,
        }
    return {
        "ok": error is None,
        "provider": provider,
        "model": model,
        "latency_ms": round((time.monotonic() - started) * 1000),
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "error": error,
    }
