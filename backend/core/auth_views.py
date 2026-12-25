"""Same-origin JSON endpoints for Django sessions (owner + public users)."""

import hashlib
import secrets
import threading

from django.conf import settings
from django.contrib.auth import authenticate, get_user_model, login, logout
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

from .audit import record_login
from .models import RecoveryCode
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
            "csrfToken": get_token(request),
            "oauth": oauth_status(),
        }
    )


def csrf_failure(request, reason=""):
    return JsonResponse(
        {"detail": "CSRF verification failed. Refresh and try again."}, status=403
    )


def _reserve_attempt(key):
    # Reserve before hashing, so concurrent login requests share the limit.
    # Do not trust client-supplied forwarding headers for rate limiting.
    with _attempt_lock:
        if cache.add(key, 1, timeout=WINDOW_SECONDS):
            return True
        try:
            return cache.incr(key) <= ATTEMPTS
        except ValueError:  # Window expired between add() and incr().
            cache.set(key, 1, timeout=WINDOW_SECONDS)
            return True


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
            or set(data) != {"username", "password"}
            or not isinstance(data.get("username"), str)
            or not isinstance(data.get("password"), str)
            or not 0 < len(data["password"]) <= 1024
            or "\x00" in data["password"]
            or any(0xD800 <= ord(c) <= 0xDFFF for c in data["password"])
        ):
            return Response(
                {"detail": "Supply a username and password."}, status=400
            )
        key = "hivora-signup:" + request.META.get("REMOTE_ADDR", "unknown")
        with _attempt_lock:
            if cache.add(key, 1, timeout=WINDOW_SECONDS):
                allowed = True
            else:
                try:
                    allowed = cache.incr(key) <= SIGNUP_ATTEMPTS
                except ValueError:
                    cache.set(key, 1, timeout=WINDOW_SECONDS)
                    allowed = True
        if not allowed:
            return Response(
                {"detail": "Too many signup attempts. Try again in one minute."},
                status=429,
                headers={"Retry-After": str(WINDOW_SECONDS)},
            )
        username = data["username"].strip()
        if not _valid_username(username):
            return Response(
                {
                    "detail": "Username must be 3-30 characters: letters, "
                    "numbers, dot, dash or underscore."
                },
                status=400,
            )
        user_model = get_user_model()
        candidate = user_model(username=username)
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
        with transaction.atomic():
            user = user_model.objects.create_user(
                username=username, password=data["password"]
            )
            login(request, user)
            record_login(user)
            code = _issue_code(user)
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
