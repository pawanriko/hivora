"""Owner-invoked, single-request provider diagnostics. Never returns model text."""

import os
import time

from . import llm

PROVIDERS = ("auto", "groq", "gemini")
SYSTEM = "You are a connectivity check. Reply with OK only."
USER = "Reply OK."


def smoke_provider(provider):
    """Return a safe JSON-ready diagnostic. No retry, fallback, or user prompt."""
    started = time.monotonic()
    if provider not in PROVIDERS:
        raise ValueError("Provider must be auto, groq, or gemini.")
    if provider == "auto":
        provider = (
            "groq"
            if os.getenv("GROQ_API_KEY", "").strip()
            else ("gemini" if os.getenv("GEMINI_API_KEY", "").strip() else "groq")
        )
    model = llm.diagnostic_model(provider)
    prompt = completion = None
    error = None
    try:
        key, model, generate = llm._provider_config(provider)
        result = generate(SYSTEM, USER, key, model, diagnostic=True)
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
