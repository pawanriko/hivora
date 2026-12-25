"""Same-origin JSON endpoints for Django sessions (owner + public users)."""

import hashlib
import secrets
import threading

from django.conf import settings
from django.contrib.auth import (
    authenticate,
    get_user_model,
    login,
    logout,
    update_session_auth_hash,
)
from django.contrib.auth.password_validation import validate_password
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import JsonResponse
from django.middleware.csrf import get_token
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from .account_email import (
    effective_email,
    email_verified,
    mark_email_verified,
    normalize_email,
    send_account_email,
    user_for_token,
)
from .audit import record_login
from .models import RecoveryCode, UserProfile
from .oauth_views import oauth_status
from .permissions import is_owner

_attempt_lock = threading.Lock()
ATTEMPTS = 10
WINDOW_SECONDS = 60


def _session(request):
    signed_in = bool(request.user.is_authenticated and request.user.is_active)
    return Response(
        {
            "authenticated": signed_in,
            "username": request.user.get_username() if signed_in else None,
            "is_owner": is_owner(request.user),
            # Own address only, so the UI can offer verification/resend.
            "email": effective_email(request.user) or None if signed_in else None,
            "email_verified": email_verified(request.user) if signed_in else False,
            "csrfToken": get_token(request),
            "oauth": oauth_status(),
        }
    )


def csrf_failure(request, reason=""):
    return JsonResponse(
        {"detail": "CSRF verification failed. Refresh and try again."}, status=403
    )


def _reserve_attempt(key, limit=ATTEMPTS):
    # Reserve before hashing, so concurrent login requests share the limit.
    # Do not trust client-supplied forwarding headers for rate limiting.
    with _attempt_lock:
        if cache.add(key, 1, timeout=WINDOW_SECONDS):
            return True
        try:
            return cache.incr(key) <= limit
        except ValueError:  # Window expired between add() and incr().
            cache.set(key, 1, timeout=WINDOW_SECONDS)
            return True


def _rate_limited(what):
    return Response(
        {"detail": f"Too many {what} attempts. Try again in one minute."},
        status=429,
        headers={"Retry-After": str(WINDOW_SECONDS)},
    )


def _client_key(prefix, request):
    return prefix + request.META.get("REMOTE_ADDR", "unknown")


@method_decorator(never_cache, name="dispatch")
class SessionView(APIView):
    permission_classes = (AllowAny,)

    def get(self, request):
        return _session(request)


@method_decorator(never_cache, name="dispatch")
@method_decorator(csrf_protect, name="dispatch")
class LoginView(APIView):
    # DRF session authentication alone skips CSRF for anonymous clients.
    permission_classes = (AllowAny,)
    authentication_classes = ()

    def post(self, request):
        data = request.data
        if (
            not isinstance(data, dict)
            or set(data) != {"username", "password"}
            or any(
                not isinstance(data[field], str)
                or not 0 < len(data[field]) <= limit
                or "\x00" in data[field]
                or any(0xD800 <= ord(char) <= 0xDFFF for char in data[field])
                for field, limit in (("username", 150), ("password", 1024))
            )
        ):
            return Response({"detail": "Supply a username and password."}, status=400)
        key = "hivora-login:" + request.META.get("REMOTE_ADDR", "unknown")
        if not _reserve_attempt(key):
            return Response(
                {"detail": "Too many login attempts. Try again in one minute."},
                status=429,
                headers={"Retry-After": str(WINDOW_SECONDS)},
            )
        user = authenticate(
            request, username=data["username"], password=data["password"]
        )
        if user is None:
            return Response({"detail": "Invalid username or password."}, status=401)
        with transaction.atomic():
            login(request, user)
            record_login(user)
        # A member login must not clear failed attempts against other accounts.
        return _session(request)


@method_decorator(never_cache, name="dispatch")
@method_decorator(csrf_protect, name="dispatch")
class LogoutView(APIView):
    def post(self, request):
        logout(request)
        return _session(request)


SIGNUP_ATTEMPTS = 5
_USERNAME_RE = None


def _valid_username(value):
    import re

    global _USERNAME_RE
    if _USERNAME_RE is None:
        _USERNAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{2,29}$")
    return bool(_USERNAME_RE.fullmatch(value))


@method_decorator(never_cache, name="dispatch")
@method_decorator(csrf_protect, name="dispatch")
class SignupView(APIView):
    """Public account creation. New users get their own empty workspace."""

    permission_classes = (AllowAny,)
    authentication_classes = ()

    def post(self, request):
        data = request.data
        if (
            not isinstance(data, dict)
            or not {"username", "password"} <= set(data) <= {
                "username",
                "password",
                "email",
            }
            or not isinstance(data.get("username"), str)
            or not isinstance(data.get("password"), str)
            or not 0 < len(data["password"]) <= 1024
            or "\x00" in data["password"]
            or any(0xD800 <= ord(c) <= 0xDFFF for c in data["password"])
        ):
            return Response(
                {"detail": "Supply a username and password."}, status=400
            )
        if not _reserve_attempt(_client_key("hivora-signup:", request), SIGNUP_ATTEMPTS):
            return _rate_limited("signup")
        username = data["username"].strip()
        if not _valid_username(username):
            return Response(
                {
                    "detail": "Username must be 3-30 characters: letters, "
                    "numbers, dot, dash or underscore."
                },
                status=400,
            )
        # Email is required at signup (product decision 2026-12-25) and
        # must be unique so password reset by email is unambiguous. A
        # verification link is sent, but unverified users are not locked
        # out (soft gate: banner + resend). Existing accounts without an
        # email keep working and can add one from the banner. The
        # recovery code is issued either way.
        if data.get("email") in (None, ""):
            return Response(
                {"detail": "An email address is required to create an account."},
                status=400,
            )
        email = normalize_email(data["email"])
        if email is None:
            return Response(
                {"detail": "That email address does not look valid."},
                status=400,
            )
        user_model = get_user_model()
        candidate = user_model(username=username, email=email)
        try:
            validate_password(data["password"], user=candidate)
        except ValidationError as exc:
            return Response({"detail": " ".join(exc.messages)}, status=400)
        if (
            username.lower() == settings.HIVORA_OWNER_USERNAME.lower()
            or user_model.objects.filter(username__iexact=username).exists()
        ):
            return Response(
                {"detail": "That username is already taken."}, status=409
            )
        if (
            user_model.objects.filter(email__iexact=email).exists()
            # The owner's configured address is reserved for owner recovery.
            or email.lower() == settings.HIVORA_OWNER_EMAIL
        ):
            return Response(
                {"detail": "That email is already used by another account."},
                status=409,
            )
        with transaction.atomic():
            user = user_model.objects.create_user(
                username=username, password=data["password"], email=email
            )
            UserProfile.objects.get_or_create(user=user)
            login(request, user)
            record_login(user)
            code = _issue_code(user)
        # Best effort: signup succeeds even if mail is unconfigured.
        send_account_email(user, "verify", request)
        response = _session(request)
        response.data["recovery_code"] = code
        return response


def _digest(code):
    # Codes have 192 bits of random entropy, independent of user passwords.
    return hashlib.sha256(code.encode()).hexdigest()


def _issue_code(user):
    code = secrets.token_urlsafe(24)
    RecoveryCode.objects.update_or_create(
        user=user, defaults={"digest": _digest(code)}
    )
    return code


@method_decorator(never_cache, name="dispatch")
@method_decorator(csrf_protect, name="dispatch")
class RegenerateCodeView(APIView):
    @transaction.atomic
    def post(self, request):
        user = get_user_model().objects.select_for_update().get(pk=request.user.pk)
        if is_owner(user) or not user.is_active or user.password != request.user.password:
            return Response({"detail": "Recovery unavailable."}, status=403)
        return Response({"recovery_code": _issue_code(user)})


@method_decorator(never_cache, name="dispatch")
@method_decorator(csrf_protect, name="dispatch")
class RecoverView(APIView):
    permission_classes = (AllowAny,)
    authentication_classes = ()

    def post(self, request):
        key = "hivora-recovery:" + request.META.get("REMOTE_ADDR", "unknown")
        if not _reserve_attempt(key):
            return Response(
                {"detail": "Too many recovery attempts. Try again in one minute."},
                status=429,
                headers={"Retry-After": str(WINDOW_SECONDS)},
            )
        data = request.data
        limits = {"username": 150, "recovery_code": 128, "password": 1024, "confirm": 1024}
        if not isinstance(data, dict) or set(data) != set(limits) or any(
            not isinstance(data[k], str) or not 0 < len(data[k]) <= limit
            or "\x00" in data[k] or any(0xD800 <= ord(c) <= 0xDFFF for c in data[k])
            for k, limit in limits.items()
        ):
            return Response({"detail": "Check all recovery fields."}, status=400)
        if data["password"] != data["confirm"]:
            return Response({"detail": "Passwords do not match."}, status=400)

        invalid = Response({"detail": "Invalid username or recovery code."}, status=400)
        with transaction.atomic():
            user = get_user_model().objects.select_for_update().filter(
                username=data["username"], is_active=True
            ).first()
            if not user or is_owner(user):
                return invalid
            current = RecoveryCode.objects.filter(
                user=user, digest=_digest(data["recovery_code"])
            )
            if not current.exists():
                return invalid
            try:
                validate_password(data["password"], user=user)
            except ValidationError as exc:
                return Response({"detail": " ".join(exc.messages)}, status=400)
            # Consume only the matched digest, atomically with the password change.
            code = secrets.token_urlsafe(24)
            if not current.update(digest=_digest(code)):
                return invalid
            user.set_password(data["password"])
            user.save(update_fields=["password"])
        return Response({"recovery_code": code})


RESET_REQUEST_ATTEMPTS = 5
# One reset/verification mail per account per minute, whoever asks, so a
# known address cannot be mail-bombed from rotating IPs.
MAIL_COOLDOWN_SECONDS = 60
GENERIC_RESET_DETAIL = (
    "If an account with an email address matches, a password reset link "
    "is on its way. Check your inbox."
)


def _send_with_cooldown(user, purpose, request):
    key = f"hivora-mail:{purpose}:{user.pk}"
    with _attempt_lock:
        if not cache.add(key, 1, timeout=MAIL_COOLDOWN_SECONDS):
            return False
    return send_account_email(user, purpose, request)


@method_decorator(never_cache, name="dispatch")
@method_decorator(csrf_protect, name="dispatch")
class PasswordResetRequestView(APIView):
    """Ask for a reset link by username or email. Always generic."""

    permission_classes = (AllowAny,)
    authentication_classes = ()

    def post(self, request):
        data = request.data
        if (
            not isinstance(data, dict)
            or set(data) != {"identifier"}
            or not isinstance(data["identifier"], str)
            or not 0 < len(data["identifier"].strip()) <= 254
            or "\x00" in data["identifier"]
            or any(0xD800 <= ord(c) <= 0xDFFF for c in data["identifier"])
        ):
            return Response(
                {"detail": "Supply your username or email address."}, status=400
            )
        if not _reserve_attempt(
            _client_key("hivora-reset-request:", request), RESET_REQUEST_ATTEMPTS
        ):
            return _rate_limited("password reset")
        identifier = data["identifier"].strip()
        user_model = get_user_model()
        if "@" in identifier:
            user = (
                user_model.objects.filter(email__iexact=identifier, is_active=True)
                .order_by("pk")
                .first()
            )
            if user is None:
                # The owner may only have HIVORA_OWNER_EMAIL configured.
                owner_email = getattr(settings, "HIVORA_OWNER_EMAIL", "")
                if owner_email and identifier.lower() == owner_email:
                    candidate = user_model.objects.filter(
                        username=settings.HIVORA_OWNER_USERNAME, is_active=True
                    ).first()
                    if candidate is not None and is_owner(candidate):
                        user = candidate
        else:
            user = user_model.objects.filter(
                username__iexact=identifier, is_active=True
            ).first()
        if user is not None and effective_email(user):
            _send_with_cooldown(user, "reset", request)
        # Identical response whether or not the account/email exists.
        return Response({"detail": GENERIC_RESET_DETAIL})


@method_decorator(never_cache, name="dispatch")
@method_decorator(csrf_protect, name="dispatch")
class PasswordResetConfirmView(APIView):
    permission_classes = (AllowAny,)
    authentication_classes = ()

    def post(self, request):
        data = request.data
        if (
            not isinstance(data, dict)
            or set(data) != {"token", "password"}
            or not isinstance(data.get("token"), str)
            or not isinstance(data.get("password"), str)
            or not 0 < len(data["password"]) <= 1024
            or "\x00" in data["password"]
            or any(0xD800 <= ord(c) <= 0xDFFF for c in data["password"])
        ):
            return Response(
                {"detail": "Supply the reset token and a new password."},
                status=400,
            )
        if not _reserve_attempt(_client_key("hivora-reset-confirm:", request)):
            return _rate_limited("password reset")
        user = user_for_token(data["token"], "reset")
        if user is None:
            return Response(
                {
                    "detail": "This reset link is invalid or has expired. "
                    "Request a new one."
                },
                status=400,
            )
        try:
            validate_password(data["password"], user=user)
        except ValidationError as exc:
            return Response({"detail": " ".join(exc.messages)}, status=400)
        with transaction.atomic():
            user.set_password(data["password"])
            user.save(update_fields=["password"])
            # Following the emailed link proves control of the mailbox.
            mark_email_verified(user)
        # Other sessions die via Django's session-auth-hash check; keep a
        # session that belongs to this same user signed in.
        if request.user.is_authenticated and request.user.pk == user.pk:
            update_session_auth_hash(request, user)
        return Response(
            {"detail": "Password updated. Sign in with your new password."}
        )


@method_decorator(never_cache, name="dispatch")
@method_decorator(csrf_protect, name="dispatch")
class EmailVerifyView(APIView):
    permission_classes = (AllowAny,)
    authentication_classes = ()

    def post(self, request):
        data = request.data
        if (
            not isinstance(data, dict)
            or set(data) != {"token"}
            or not isinstance(data.get("token"), str)
        ):
            return Response({"detail": "Supply the verification token."}, status=400)
        if not _reserve_attempt(_client_key("hivora-verify:", request)):
            return _rate_limited("verification")
        user = user_for_token(data["token"], "verify")
        if user is None:
            return Response(
                {
                    "detail": "This verification link is invalid or has "
                    "expired. Sign in and request a new one."
                },
                status=400,
            )
        mark_email_verified(user)
        return Response(
            {"detail": "Email verified.", "email_verified": True}
        )


@method_decorator(never_cache, name="dispatch")
@method_decorator(csrf_protect, name="dispatch")
class EmailResendView(APIView):
    """Signed-in users: (re)send verification, optionally setting email.

    Existing accounts have no email on file, so accepting one here is how
    they gain password recovery without a separate settings page.
    """

    def post(self, request):
        data = request.data
        if not isinstance(data, dict) or not set(data) <= {"email"}:
            return Response({"detail": "Supply an email address."}, status=400)
        if not _reserve_attempt(
            _client_key("hivora-resend:", request) + f":{request.user.pk}",
            RESET_REQUEST_ATTEMPTS,
        ):
            return _rate_limited("verification email")
        user = request.user
        if data.get("email") not in (None, ""):
            email = normalize_email(data["email"])
            if email is None:
                return Response(
                    {"detail": "That email address does not look valid."},
                    status=400,
                )
            if email.lower() != effective_email(user).lower():
                if (
                    get_user_model()
                    .objects.filter(email__iexact=email)
                    .exclude(pk=user.pk)
                    .exists()
                    or (
                        email.lower() == settings.HIVORA_OWNER_EMAIL
                        and not is_owner(user)
                    )
                ):
                    return Response(
                        {
                            "detail": "That email is already used by "
                            "another account."
                        },
                        status=409,
                    )
                with transaction.atomic():
                    user.email = email
                    user.save(update_fields=["email"])
                    profile, _ = UserProfile.objects.get_or_create(user=user)
                    profile.email_verified = False
                    profile.email_verified_at = None
                    profile.save(
                        update_fields=[
                            "email_verified",
                            "email_verified_at",
                            "updated_at",
                        ]
                    )
        if not effective_email(user):
            return Response(
                {"detail": "Add an email address first."}, status=400
            )
        if email_verified(user):
            return Response(
                {"detail": "Your email is already verified.", "email_verified": True}
            )
        sent = _send_with_cooldown(user, "verify", request)
        return Response(
            {
                "detail": (
                    "Verification email sent. Check your inbox."
                    if sent
                    else "A verification email was sent recently, or email "
                    "delivery is not configured on the server yet."
                ),
                "email_verified": False,
            }
        )
