"""Google/GitHub OAuth sign-in for the single configured owner.

Plain authorization-code flow with PKCE and a session-bound state value.
No OAuth library is needed. A provider is only offered when its client
credentials AND the owner allowlist entry are configured:

- Google: GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, HIVORA_OWNER_EMAIL
  (the verified Google email must match HIVORA_OWNER_EMAIL)
- GitHub: GITHUB_CLIENT_ID, GITHUB_CLIENT_SECRET,
  HIVORA_OWNER_GITHUB_USERNAME (the GitHub login must match)

Anyone else who completes OAuth is rejected; OAuth never creates users
and never logs in as anyone other than the configured owner.
"""

import base64
import hashlib
import json
import os
import secrets
import time
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

from django.conf import settings
from django.contrib.auth import get_user_model, login
from django.db import transaction
from django.http import HttpResponseRedirect
from django.urls import reverse
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.cache import never_cache

from .audit import record_login
from .permissions import is_owner

PROVIDERS = {
    "google": {
        "client_id_env": "GOOGLE_CLIENT_ID",
        "client_secret_env": "GOOGLE_CLIENT_SECRET",
        "allowlist_env": "HIVORA_OWNER_EMAIL",
        "authorize_url": "https://accounts.google.com/o/oauth2/v2/auth",
        "token_url": "https://oauth2.googleapis.com/token",
        "userinfo_url": "https://openidconnect.googleapis.com/v1/userinfo",
        "scope": "openid email profile",
    },
    "github": {
        "client_id_env": "GITHUB_CLIENT_ID",
        "client_secret_env": "GITHUB_CLIENT_SECRET",
        "allowlist_env": "HIVORA_OWNER_GITHUB_USERNAME",
        "authorize_url": "https://github.com/login/oauth/authorize",
        "token_url": "https://github.com/login/oauth/access_token",
        "userinfo_url": "https://api.github.com/user",
        "scope": "read:user",
    },
}

SESSION_KEY = "hivora-oauth"
STATE_TTL_SECONDS = 600
TIMEOUT_SECONDS = 15
MAX_RESPONSE_BYTES = 262_144


def oauth_configured(provider):
    config = PROVIDERS.get(provider)
    if config is None:
        return False
    return all(
        os.getenv(config[key], "").strip()
        for key in ("client_id_env", "client_secret_env", "allowlist_env")
    )


def oauth_status():
    return {name: oauth_configured(name) for name in PROVIDERS}


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_open = build_opener(_NoRedirect()).open


class OAuthError(Exception):
    """Safe failure; never carries provider response bodies or secrets."""


def _request_json(request):
    try:
        with _open(request, timeout=TIMEOUT_SECONDS) as response:
            data = response.read(MAX_RESPONSE_BYTES + 1)
    except (HTTPError, URLError, HTTPException, OSError, ValueError) as error:
        raise OAuthError("provider request failed") from error
    if len(data) > MAX_RESPONSE_BYTES:
        raise OAuthError("provider response too large")
    try:
        parsed = json.loads(data)
    except (ValueError, RecursionError) as error:
        raise OAuthError("invalid provider response") from error
    if not isinstance(parsed, dict):
        raise OAuthError("invalid provider response")
    return parsed


def _exchange_code(provider, config, code, verifier, redirect_uri):
    body = urlencode(
        {
            "client_id": os.getenv(config["client_id_env"], "").strip(),
            "client_secret": os.getenv(config["client_secret_env"], "").strip(),
            "code": code,
            "code_verifier": verifier,
            "grant_type": "authorization_code",
            "redirect_uri": redirect_uri,
        }
    ).encode("utf-8")
    data = _request_json(
        Request(
            config["token_url"],
            data=body,
            headers={
                "Accept": "application/json",
                "Content-Type": "application/x-www-form-urlencoded",
                "User-Agent": "Hivora",
            },
            method="POST",
        )
    )
    token = data.get("access_token")
    if (
        not isinstance(token, str) or not token or not token.isascii()
        or not token.isprintable() or " " in token
    ):
        raise OAuthError("no access token returned")
    return token


def _fetch_identity(provider, config, token):
    data = _request_json(
        Request(
            config["userinfo_url"],
            headers={
                "Accept": "application/json",
                "Authorization": f"Bearer {token}",
                "User-Agent": "Hivora",
            },
            method="GET",
        )
    )
    if provider == "google":
        email = data.get("email")
        if (
            not isinstance(email, str)
            or data.get("email_verified") is not True
        ):
            raise OAuthError("google email is not verified")
        return email.strip().lower()
    login_name = data.get("login")
    if not isinstance(login_name, str) or not login_name:
        raise OAuthError("github login missing")
    return login_name.strip().lower()


def _redirect_uri(request, provider):
    return request.build_absolute_uri(
        reverse("oauth-callback", kwargs={"provider": provider})
    )


def _fail(provider):
    return HttpResponseRedirect(f"/?auth_error={provider}")


@method_decorator(never_cache, name="dispatch")
class OAuthStartView(View):
    def get(self, request, provider):
        config = PROVIDERS.get(provider)
        if config is None or not oauth_configured(provider):
            return _fail(provider if provider in PROVIDERS else "oauth")
        state = secrets.token_urlsafe(32)
        verifier = secrets.token_urlsafe(64)
        challenge = (
            base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
            .rstrip(b"=")
            .decode()
        )
        request.session[SESSION_KEY] = {
            "provider": provider,
            "state": state,
            "verifier": verifier,
            "expires": time.time() + STATE_TTL_SECONDS,
        }
        params = {
            "client_id": os.getenv(config["client_id_env"], "").strip(),
            "redirect_uri": _redirect_uri(request, provider),
            "response_type": "code",
            "scope": config["scope"],
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
        if provider == "google":
            params["access_type"] = "online"
            params["prompt"] = "select_account"
        return HttpResponseRedirect(
            config["authorize_url"] + "?" + urlencode(params)
        )


@method_decorator(never_cache, name="dispatch")
class OAuthCallbackView(View):
    def get(self, request, provider):
        config = PROVIDERS.get(provider)
        pending = request.session.pop(SESSION_KEY, None)
        if config is None or not oauth_configured(provider):
            return _fail(provider if provider in PROVIDERS else "oauth")
        code = request.GET.get("code", "")
        state = request.GET.get("state", "")
        if (
            "error" in request.GET
            or len(request.GET.getlist("state")) != 1
            or len(request.GET.getlist("code")) != 1
            or not state.isascii()
            or not code
            or not isinstance(pending, dict)
            or pending.get("expires", 0) <= time.time()
            or not pending.get("verifier")
            or pending.get("provider") != provider
            or not secrets.compare_digest(str(pending.get("state", "")), state)
        ):
            return _fail(provider)
        try:
            token = _exchange_code(
                provider,
                config,
                code,
                str(pending.get("verifier", "")),
                _redirect_uri(request, provider),
            )
            identity = _fetch_identity(provider, config, token)
        except OAuthError:
            return _fail(provider)
        allowed = os.getenv(config["allowlist_env"], "").strip().lower()
        if not allowed or not secrets.compare_digest(identity.encode(), allowed.encode()):
            return _fail(provider)
        owner = (
            get_user_model()
            .objects.filter(username=settings.HIVORA_OWNER_USERNAME)
            .first()
        )
        if owner is None or not is_owner(owner):
            return _fail(provider)
        with transaction.atomic():
            login(request, owner, backend="core.permissions.OwnerBackend")
            record_login(owner)
        return HttpResponseRedirect("/")
