"""Session-bound OAuth with PKCE and persistent provider identities."""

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
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.http import HttpResponseRedirect
from django.urls import reverse
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.cache import never_cache

from .audit import record_login
from .models import OAuthIdentity
from .permissions import is_owner

PROVIDERS = {
    "google": {
        "client_id_env": "GOOGLE_CLIENT_ID",
        "client_secret_env": "GOOGLE_CLIENT_SECRET",
        "owner_env": "HIVORA_OWNER_EMAIL",
        "authorize_url": "https://accounts.google.com/o/oauth2/v2/auth",
        "token_url": "https://oauth2.googleapis.com/token",
        "userinfo_url": "https://openidconnect.googleapis.com/v1/userinfo",
        "scope": "openid email profile",
    },
    "github": {
        "client_id_env": "GITHUB_CLIENT_ID",
        "client_secret_env": "GITHUB_CLIENT_SECRET",
        "owner_env": "HIVORA_OWNER_GITHUB_USERNAME",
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
        for key in ("client_id_env", "client_secret_env")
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
        subject = data.get("sub")
        if not isinstance(subject, str) or not 1 <= len(subject) <= 255 or not subject.strip():
            raise OAuthError("missing Google subject")
        email = email.strip().lower()
        try:
            validate_email(email)
        except ValidationError as error:
            raise OAuthError("invalid email") from error
        return subject, email
    login_name = data.get("login")
    subject = data.get("id")
    if not isinstance(login_name, str) or not login_name.strip() or type(subject) is not int or subject <= 0:
        raise OAuthError("invalid GitHub identity")
    return str(subject), login_name.strip().lower()


class AccountConflict(OAuthError):
    pass


def _resolve_user(provider, subject, name):
    configured = os.getenv(PROVIDERS[provider]["owner_env"], "").strip().lower()
    owner_match = bool(configured and name == configured)
    users = get_user_model().objects
    binding = OAuthIdentity.objects.select_related("user").filter(
        provider=provider, subject=subject
    ).first()
    if binding:
        user = binding.user
        if not user.is_active or owner_match != is_owner(user):
            raise OAuthError("identity mismatch")
        if not owner_match and (user.is_staff or user.is_superuser or
                                user.username == settings.HIVORA_OWNER_USERNAME):
            raise OAuthError("restricted account")
        return user

    if owner_match:
        user = users.filter(username=settings.HIVORA_OWNER_USERNAME).first()
        if user is None or not is_owner(user):
            raise OAuthError("owner unavailable")
    else:
        # GitHub profile emails have no verification flag. Never use them.
        email = name if provider == "google" else ""
        if email and (users.filter(email__iexact=email).exists() or
                      users.filter(username__iexact=email).exists()):
            raise AccountConflict()
        username = f"{provider}-{secrets.token_hex(10)}"
        if username.lower() == settings.HIVORA_OWNER_USERNAME.lower():
            raise OAuthError("reserved username")
        user = users.create_user(username=username, email=email, password=None)
    # Unique constraints pin the first owner subject and roll back racing signups.
    OAuthIdentity.objects.create(provider=provider, subject=subject, user=user)
    return user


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
            subject, name = _fetch_identity(provider, config, token)
            with transaction.atomic():
                user = _resolve_user(provider, subject, name)
        except AccountConflict:
            return _fail("account_exists")
        except (OAuthError, IntegrityError):
            return _fail(provider)
        login(request, user, backend="core.permissions.OwnerBackend")
        record_login(user)
        return HttpResponseRedirect("/")
