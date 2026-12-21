"""Text-only free-tier provider adapter. Provider responses are never executed."""

import json
import os
import time
from dataclasses import dataclass
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

GROQ_MODELS = frozenset({"openai/gpt-oss-20b", "openai/gpt-oss-120b"})
GEMINI_MODELS = frozenset({"gemini-3.5-flash-lite", "gemini-3.8-flash"})
DEFAULT_GROQ_MODEL = "openai/gpt-oss-20b"
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
MAX_OUTPUT_CHARS = 16_000
MAX_RESPONSE_BYTES = 1_048_576
MAX_INPUT_CHARS = 100_000
TIMEOUT_SECONDS = 25
MAX_RETRIES = 2


@dataclass(frozen=True)
class ChatResult:
    text: str
    provider: str
    latency_ms: int


class LLMError(Exception):
    """Safe, user-facing provider failure. Never contains provider response bodies."""


class _ProviderError(Exception):
    """Internal error with a non-sensitive description."""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


# Do not forward credentials to a redirected URL.
_open = build_opener(_NoRedirect()).open


def _retry_delay(error, attempt):
    delay = 0.5 * (2**attempt)
    if isinstance(error, HTTPError) and error.headers:
        try:
            delay = max(delay, float(error.headers.get("Retry-After", "0")))
        except (ValueError, TypeError):
            pass
    return min(delay, 2.0)


def clean_text(value):
    """Make provider or parsed text safe for storage and redact configured secrets."""
    # PostgreSQL text cannot store NUL or invalid Unicode. Never persist or
    # forward configured secrets if a provider echoes them.
    value = value.encode("utf-8", "replace").decode("utf-8").replace("\x00", "\ufffd")
    secrets = {
        os.getenv(name, "").strip()
        for name in (
            "GROQ_API_KEY",
            "GEMINI_API_KEY",
            "DJANGO_SECRET_KEY",
            "DATABASE_URL",
            "HIVORA_OWNER_PASSWORD",
        )
    }
    for secret in sorted(secrets - {""}, key=len, reverse=True):
        value = value.replace(secret, "[REDACTED]")
    return value


def _request_json(url, headers, payload):
    request = Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    for attempt in range(MAX_RETRIES + 1):
        try:
            with _open(request, timeout=TIMEOUT_SECONDS) as response:
                data = response.read(MAX_RESPONSE_BYTES + 1)
            if len(data) > MAX_RESPONSE_BYTES:
                raise _ProviderError("response too large")
            try:
                return json.loads(data)
            except (ValueError, UnicodeDecodeError, RecursionError):
                raise _ProviderError("invalid response") from None
        except HTTPError as error:
            retryable = error.code in (408, 429, 500, 502, 503, 504)
            if not retryable or attempt == MAX_RETRIES:
                status = error.code
                error.close()
                raise _ProviderError(f"HTTP {status}") from None
            delay = _retry_delay(error, attempt)
            error.close()
        except (URLError, TimeoutError, OSError, HTTPException) as error:
            if attempt == MAX_RETRIES:
                raise _ProviderError("network or timeout error") from None
            delay = _retry_delay(error, attempt)
        time.sleep(delay)
    raise _ProviderError("request failed")


def _groq(system, user, key, model):
    data = _request_json(
        "https://api.groq.com/openai/v1/chat/completions",
        {"Authorization": f"Bearer {key}"},
        {
            "model": model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "max_completion_tokens": 2048,
        },
    )
    try:
        choice = data["choices"][0]
        if choice.get("finish_reason") != "stop":
            raise _ProviderError("incomplete or blocked response")
        message = choice["message"]
        if message.get("refusal"):
            raise _ProviderError("incomplete or blocked response")
        return message["content"]
    except (KeyError, IndexError, TypeError, AttributeError):
        raise _ProviderError("invalid response") from None


def _gemini(system, user, key, model):
    data = _request_json(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        {"x-goog-api-key": key},
        {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {"maxOutputTokens": 2048},
        },
    )
    try:
        if (data.get("promptFeedback") or {}).get("blockReason"):
            raise _ProviderError("incomplete or blocked response")
        candidate = data["candidates"][0]
        if candidate.get("finishReason") != "STOP":
            raise _ProviderError("incomplete or blocked response")
        if any(
            isinstance(rating, dict) and rating.get("blocked")
            for rating in (candidate.get("safetyRatings") or [])
        ):
            raise _ProviderError("incomplete or blocked response")
        parts = candidate["content"]["parts"]
        return "\n".join(
            part["text"]
            for part in parts
            if isinstance(part, dict)
            and isinstance(part.get("text"), str)
            and not part.get("thought")
        )
    except (KeyError, IndexError, TypeError, AttributeError):
        raise _ProviderError("invalid response") from None


def chat(system: str, user: str, model_hint: str | None = None) -> ChatResult:
    """Try Groq, then Gemini. Only explicitly allowlisted free model IDs are sent.

    Legacy provider hints are accepted. An exact allowlisted model hint can select
    that provider's model, while the provider order remains fixed.
    """
    started = time.monotonic()
    if not isinstance(system, str) or not isinstance(user, str):
        raise LLMError("System and user messages must be strings.")
    if len(system) > MAX_INPUT_CHARS or len(user) > MAX_INPUT_CHARS:
        raise LLMError("Prompt exceeds the configured size limit.")
    system, user = clean_text(system), clean_text(user)
    providers = (
        ("groq", "GROQ_API_KEY", "GROQ_MODEL", DEFAULT_GROQ_MODEL, GROQ_MODELS, _groq),
        (
            "gemini",
            "GEMINI_API_KEY",
            "GEMINI_MODEL",
            DEFAULT_GEMINI_MODEL,
            GEMINI_MODELS,
            _gemini,
        ),
    )
    failures = []
    for name, key_env, model_env, default, allowed, generate in providers:
        key = os.getenv(key_env, "").strip()
        model = (
            model_hint
            if isinstance(model_hint, str) and model_hint in allowed
            else (os.getenv(model_env, "").strip() or default)
        )
        if not key:
            failures.append(f"{name}: key not configured")
            continue
        if any(not 33 <= ord(character) <= 126 for character in key):
            failures.append(f"{name}: invalid key format")
            continue
        if model not in allowed:
            failures.append(f"{name}: model not on free allowlist")
            continue
        try:
            output = generate(system, user, key, model)
            if not isinstance(output, str) or not output.strip():
                raise _ProviderError("empty response")
            output = clean_text(output).strip()
            if len(output) > MAX_OUTPUT_CHARS:
                raise _ProviderError("response exceeds output limit")
            return ChatResult(
                text=output,
                provider=name,
                latency_ms=round((time.monotonic() - started) * 1000),
            )
        except _ProviderError as error:
            failures.append(f"{name}: {error}")
    raise LLMError("All providers unavailable (" + "; ".join(failures) + ").")
