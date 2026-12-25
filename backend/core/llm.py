"""Text-only free-tier provider adapter. Provider responses are never executed."""

import json
import os
import re
import time
from dataclasses import dataclass
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

GROQ_MODELS = frozenset({"openai/gpt-oss-20b", "openai/gpt-oss-120b"})
GEMINI_MODELS = frozenset({"gemini-3.5-flash-lite", "gemini-3.8-flash"})
DEFAULT_GROQ_MODEL = "openai/gpt-oss-20b"
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
# OpenRouter free models rotate; the free router and any ":free" variant are
# $0 models. Paid model IDs are rejected so a typo cannot spend credits.
DEFAULT_OPENROUTER_MODEL = "openrouter/free"
OPENROUTER_MODELS = frozenset({DEFAULT_OPENROUTER_MODEL})
_OPENROUTER_MODEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*:free$")


def _openrouter_model_allowed(model):
    return model == DEFAULT_OPENROUTER_MODEL or bool(
        isinstance(model, str) and _OPENROUTER_MODEL.fullmatch(model)
    )
PROVIDER_KEY_REQUIRED_CODE = "provider_key_required"
PROVIDER_KEY_REQUIRED_MESSAGE = (
    "Connect a free provider key first (OpenRouter, Groq or Gemini) "
    "in Connectors, then retry."
)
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
    model: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    usage: tuple[tuple[int | None, int | None], ...] = ()


class LLMError(Exception):
    """Safe, user-facing provider failure. Never contains provider response bodies."""

    def __init__(self, message, *, usage=(), code=None):
        super().__init__(message)
        self.usage = tuple(usage)
        self.code = code


class _ProviderError(Exception):
    """Internal error with a non-sensitive description."""

    def __init__(self, message, code="invalid_response", http_status=None, usage=()):
        super().__init__(message)
        self.code = code
        self.http_status = http_status
        self.usage = tuple(usage)


@dataclass(frozen=True)
class _Generation:
    text: str
    usage: tuple[tuple[int | None, int | None], ...]


def _token_count(value):
    # bool is an int subclass, but is not a reported token count.
    return value if type(value) is int and 0 <= value <= 2**31 - 1 else None


def _reported_usage(data, provider):
    if not isinstance(data, dict):
        return (None, None)
    usage = data.get("usageMetadata" if provider == "gemini" else "usage")
    if not isinstance(usage, dict):
        return (None, None)
    fields = ("prompt_tokens", "completion_tokens") if provider != "gemini" else (
        "promptTokenCount", "candidatesTokenCount"
    )
    return tuple(_token_count(usage.get(field)) for field in fields)


class RunCredentials(dict):
    """Shared only by the planner and workers of one run."""

    def __init__(self, credentials, *, remaining_tokens=None):
        super().__init__(credentials)
        self.rejected = {}
        self.remaining_tokens = remaining_tokens


def _remaining_after(remaining, receipts):
    """Check retries and provider fallbacks before starting another request."""
    if remaining is None:
        return None
    for prompt, completion in receipts:
        if prompt is None or completion is None:
            return 0
        remaining -= prompt + completion
    return max(remaining, 0)


def _http_classification(status, body=None):
    error = body.get("error") if isinstance(body, dict) else None
    error = error if isinstance(error, dict) else {}
    code = error.get("code")
    details = error.get("details")
    if code in ("invalid_api_key", "API_KEY_INVALID") or (
        isinstance(details, list) and any(
            isinstance(item, dict) and item.get("reason") == "API_KEY_INVALID"
            for item in details
        )
    ):
        return "invalid_key"
    if status == 402 or error.get("status") == "RESOURCE_EXHAUSTED":
        return "quota"
    if status == 400 and code in ("model_not_found", "model_decommissioned"):
        return "model_unavailable"
    if status in (401, 403):
        return "authentication"
    if status == 429:
        return "rate_limited"
    if status == 404:
        return "model_unavailable"
    if 500 <= status <= 599:
        return "provider_unavailable"
    return "http_error"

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


PROVIDER_ORDER = ("openrouter", "gemini", "groq")


def clean_text(value, extra_secrets=()):
    """Make provider or parsed text safe for storage and redact configured secrets."""
    # PostgreSQL text cannot store NUL or invalid Unicode. Never persist or
    # forward configured secrets if a provider echoes them.
    value = value.encode("utf-8", "replace").decode("utf-8").replace("\x00", "\ufffd")
    secrets = {
        os.getenv(name, "").strip()
        for name in (
            "GROQ_API_KEY",
            "GEMINI_API_KEY",
            "OPENROUTER_API_KEY",
            "GOOGLE_CLIENT_SECRET",
            "GITHUB_CLIENT_SECRET",
            "DJANGO_SECRET_KEY",
            "DATABASE_URL",
            "HIVORA_OWNER_PASSWORD",
            "HIVORA_KEY_ENCRYPTION_SECRET",
            "KAI_SERVICE_TOKEN",
        )
    } | {str(secret).strip() for secret in extra_secrets if secret}
    for secret in sorted(secrets - {""}, key=len, reverse=True):
        value = value.replace(secret, "[REDACTED]")
    return value


def failure_reason(code, status):
    if code == "authentication":
        return "invalid or missing key" if status == 401 else "access denied, check key permissions and region"
    return {
        "invalid_key": "invalid API key",
        "quota": "quota exhausted or billing required",
        "rate_limited": "rate limit or quota reached",
        "model_unavailable": "model or endpoint unavailable",
        "provider_unavailable": "provider unavailable",
    }.get(code, "request rejected")


def _error_details(error, provider):
    # Error bodies may contain credentials or prompts. Extract bounded numeric
    # counters and fixed categories only and discard the body without exposing any upstream text.
    try:
        body = error.read(65_537)
        if len(body) <= 65_536:
            data = json.loads(body)
            return _reported_usage(data, provider), _http_classification(error.code, data)
    except (ValueError, UnicodeDecodeError, RecursionError, OSError, HTTPException, AttributeError):
        pass
    return (None, None), _http_classification(error.code)


def _request_json(url, headers, payload, *, provider, retries=MAX_RETRIES, remaining_tokens=None):
    request = Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    prior_usage = ()
    for attempt in range(retries + 1):
        attempt_usage = (None, None)
        try:
            with _open(request, timeout=TIMEOUT_SECONDS) as response:
                data = response.read(MAX_RESPONSE_BYTES + 1)
            if len(data) > MAX_RESPONSE_BYTES:
                raise _ProviderError(
                    "response too large", "response_too_large", usage=prior_usage + ((None, None),)
                )
            try:
                return json.loads(data), prior_usage
            except (ValueError, UnicodeDecodeError, RecursionError):
                raise _ProviderError(
                    "invalid response", usage=prior_usage + ((None, None),)
                ) from None
        except HTTPError as error:
            attempt_usage, category = _error_details(error, provider)
            retryable = category not in ("quota", "invalid_key") and error.code in (408, 429, 500, 502, 503, 504)
            if not retryable or attempt == retries:
                status = error.code
                error.close()
                raise _ProviderError(
                    f"HTTP {status} — {failure_reason(category, status)}", category, status,
                    prior_usage + (attempt_usage,),
                ) from None
            delay = _retry_delay(error, attempt)
            error.close()
        except (URLError, TimeoutError, OSError, HTTPException) as error:
            if attempt == retries:
                timed_out = isinstance(error, TimeoutError) or isinstance(
                    getattr(error, "reason", None), TimeoutError
                )
                raise _ProviderError(
                    "network or timeout error", "timeout" if timed_out else "network_error",
                    usage=prior_usage + ((None, None),),
                ) from None
            delay = _retry_delay(error, attempt)
        prior_usage += (attempt_usage,)
        if _remaining_after(remaining_tokens, prior_usage) == 0:
            raise _ProviderError("retry stopped by run limit", usage=prior_usage)
        time.sleep(delay)
    raise _ProviderError("request failed")


def _parse_groq(data):
    try:
        choice = data["choices"][0]
        if choice.get("finish_reason") != "stop":
            raise _ProviderError("incomplete or blocked response", "blocked_response")
        message = choice["message"]
        if message.get("refusal"):
            raise _ProviderError("incomplete or blocked response", "blocked_response")
        return message["content"]
    except (KeyError, IndexError, TypeError, AttributeError):
        raise _ProviderError("invalid response") from None


# OpenRouter returns the OpenAI chat-completions shape, same as Groq.
_parse_openrouter = _parse_groq


def _parse_gemini(data):
    try:
        if (data.get("promptFeedback") or {}).get("blockReason"):
            raise _ProviderError("incomplete or blocked response", "blocked_response")
        candidate = data["candidates"][0]
        if candidate.get("finishReason") != "STOP":
            raise _ProviderError("incomplete or blocked response", "blocked_response")
        if any(
            isinstance(rating, dict) and rating.get("blocked")
            for rating in (candidate.get("safetyRatings") or [])
        ):
            raise _ProviderError("incomplete or blocked response", "blocked_response")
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


def _generation(data, prior_usage, provider, parse, extra_secrets=()):
    usage = prior_usage + (_reported_usage(data, provider),)
    try:
        output = parse(data)
        if not isinstance(output, str) or not output.strip():
            raise _ProviderError("empty response")
        output = clean_text(output, extra_secrets).strip()
        if len(output) > MAX_OUTPUT_CHARS:
            raise _ProviderError("response exceeds output limit", "response_too_large")
        return _Generation(output, usage)
    except _ProviderError as error:
        error.usage = usage
        raise


def _groq(system, user, key, model, *, diagnostic=False, extra_secrets=(), remaining_tokens=None):
    data, prior = _request_json(
        "https://api.groq.com/openai/v1/chat/completions",
        {"Authorization": f"Bearer {key}"},
        {
            "model": model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "max_completion_tokens": 256 if diagnostic else 2048,
        },
        provider="groq", retries=0 if diagnostic else MAX_RETRIES,
        remaining_tokens=remaining_tokens,
    )
    return _generation(data, prior, "groq", _parse_groq, extra_secrets)


def _gemini(system, user, key, model, *, diagnostic=False, extra_secrets=(), remaining_tokens=None):
    data, prior = _request_json(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        {"x-goog-api-key": key},
        {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {"maxOutputTokens": 256 if diagnostic else 2048},
        },
        provider="gemini", retries=0 if diagnostic else MAX_RETRIES,
        remaining_tokens=remaining_tokens,
    )
    return _generation(data, prior, "gemini", _parse_gemini, extra_secrets)


def _openrouter(system, user, key, model, *, diagnostic=False, extra_secrets=(), remaining_tokens=None):
    data, prior = _request_json(
        "https://openrouter.ai/api/v1/chat/completions",
        {
            "Authorization": f"Bearer {key}",
            "HTTP-Referer": "https://hivora.onrender.com",
            "X-Title": "Hivora",
        },
        {
            "model": model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "max_tokens": 256 if diagnostic else 2048,
        },
        provider="openrouter", retries=0 if diagnostic else MAX_RETRIES,
        remaining_tokens=remaining_tokens,
    )
    return _generation(data, prior, "openrouter", _parse_openrouter, extra_secrets)


def _provider_config(name, model_hint=None, credential=None, allow_env_keys=True):
    if name == "groq":
        key_env, model_env, default, allowed, generate = (
            "GROQ_API_KEY", "GROQ_MODEL", DEFAULT_GROQ_MODEL, GROQ_MODELS, _groq
        )
    elif name == "gemini":
        key_env, model_env, default, allowed, generate = (
            "GEMINI_API_KEY", "GEMINI_MODEL", DEFAULT_GEMINI_MODEL, GEMINI_MODELS, _gemini
        )
    elif name == "openrouter":
        key_env, model_env, default, allowed, generate = (
            "OPENROUTER_API_KEY", "OPENROUTER_MODEL",
            DEFAULT_OPENROUTER_MODEL, OPENROUTER_MODELS, _openrouter,
        )
    else:
        raise _ProviderError("unknown provider", "invalid_provider")
    # A saved (in-app) credential wins over the server env key.
    credential = credential or {}
    key = (credential.get("key") or "").strip() or (
        os.getenv(key_env, "").strip() if allow_env_keys else ""
    )
    hint_ok = isinstance(model_hint, str) and (
        model_hint in allowed
        or (name == "openrouter" and _openrouter_model_allowed(model_hint))
    )
    saved_model = (credential.get("model") or "").strip()
    saved_ok = saved_model in allowed or (
        name == "openrouter" and _openrouter_model_allowed(saved_model)
    )
    model = model_hint if hint_ok else (
        saved_model if saved_ok else (os.getenv(model_env, "").strip() or default)
    )
    if not key:
        raise _ProviderError("no key connected", "missing_key")
    if any(not 33 <= ord(character) <= 126 for character in key):
        raise _ProviderError("invalid key format", "invalid_key")
    if model not in allowed and not (
        name == "openrouter" and _openrouter_model_allowed(model)
    ):
        raise _ProviderError("model not on free allowlist", "invalid_model")
    return key, model, generate


def diagnostic_model(name, credential=None):
    """Report an allowlisted configured model even when the key is missing."""
    saved = ((credential or {}).get("model") or "").strip()
    if saved:
        allowed = {"groq": GROQ_MODELS, "gemini": GEMINI_MODELS}.get(name)
        if allowed is not None and saved in allowed:
            return saved
        if name == "openrouter" and _openrouter_model_allowed(saved):
            return saved
    if name == "groq":
        model = os.getenv("GROQ_MODEL", "").strip() or DEFAULT_GROQ_MODEL
        return model if model in GROQ_MODELS else None
    if name == "gemini":
        model = os.getenv("GEMINI_MODEL", "").strip() or DEFAULT_GEMINI_MODEL
        return model if model in GEMINI_MODELS else None
    if name == "openrouter":
        model = os.getenv("OPENROUTER_MODEL", "").strip() or DEFAULT_OPENROUTER_MODEL
        return model if _openrouter_model_allowed(model) else None
    return None


def _hint_provider(model_hint):
    if model_hint in PROVIDER_ORDER:
        return model_hint
    if model_hint in GROQ_MODELS:
        return "groq"
    if model_hint in GEMINI_MODELS:
        return "gemini"
    if _openrouter_model_allowed(model_hint):
        return "openrouter"
    return None


def chat(system: str, user: str, model_hint: str | None = None, credentials=None, allow_env_keys: bool = True) -> ChatResult:
    """Try OpenRouter, then Gemini, then Groq (the UI order).

    A provider/model hint moves that provider to the front. ``credentials``
    maps provider name -> {"key": saved_key, "model": saved_model} from the
    user's in-app connections; saved keys win over server env keys, which
    remain the fallback. Only allowlisted free model IDs are sent.
    """
    started = time.monotonic()
    if not isinstance(system, str) or not isinstance(user, str):
        raise LLMError("System and user messages must be strings.")
    if len(system) > MAX_INPUT_CHARS or len(user) > MAX_INPUT_CHARS:
        raise LLMError("Prompt exceeds the configured size limit.")
    remaining = credentials.remaining_tokens if isinstance(credentials, RunCredentials) else None
    rejected = credentials.rejected if isinstance(credentials, RunCredentials) else {}
    credentials = credentials or {}
    saved_secrets = tuple(
        (cred or {}).get("key", "") for cred in credentials.values()
    )
    system = clean_text(system, saved_secrets)
    user = clean_text(user, saved_secrets)
    order = list(dict.fromkeys(PROVIDER_ORDER))
    preferred = _hint_provider(model_hint)
    if preferred:
        order.remove(preferred)
        order.insert(0, preferred)
    failures = []
    failure_codes = []
    usage = ()
    for name in order:
        if name in rejected:
            code, failure = rejected[name]
            failure_codes.append(code)
            failures.append(failure)
            continue
        try:
            key, model, generate = _provider_config(
                name, model_hint, credentials.get(name),
                allow_env_keys=allow_env_keys,
            )
            result = generate(
                system, user, key, model, extra_secrets=saved_secrets,
                remaining_tokens=remaining,
            )
            usage += result.usage
            prompt, completion = result.usage[-1]
            return ChatResult(
                text=result.text,
                provider=name,
                latency_ms=round((time.monotonic() - started) * 1000),
                model=model, prompt_tokens=prompt, completion_tokens=completion,
                usage=usage,
            )
        except _ProviderError as error:
            failure_codes.append(error.code)
            if error.code == "missing_key":
                # Never surface the internal code; say what to do instead.
                failures.append(f"{name}: no key connected")
            else:
                failures.append(f"{name}: {error} ({error.code})")
            if error.http_status in (401, 403) or error.code == "invalid_key":
                rejected[name] = (error.code, failures[-1])
            usage += error.usage
            remaining = _remaining_after(remaining, error.usage)
            if remaining == 0:
                break
    if failure_codes and all(code == "missing_key" for code in failure_codes):
        # No provider was contacted, so usage stays empty and callers must
        # not count a provider call for this attempt.
        raise LLMError(
            PROVIDER_KEY_REQUIRED_MESSAGE,
            usage=usage,
            code=PROVIDER_KEY_REQUIRED_CODE,
        )
    raise LLMError("All providers unavailable (" + "; ".join(failures) + ").", usage=usage)
