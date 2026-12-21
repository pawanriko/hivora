"""Same-origin JSON endpoints for the single-owner Django session."""

import threading

from django.contrib.auth import authenticate, login, logout
from django.core.cache import cache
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
from .oauth_views import oauth_status
from .permissions import is_owner

_attempt_lock = threading.Lock()
ATTEMPTS = 10
WINDOW_SECONDS = 60


def _session(request):
    owner = is_owner(request.user)
    return Response(
        {
            "authenticated": owner,
            "username": request.user.get_username() if owner else None,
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
        if user is None or not is_owner(user):
            return Response({"detail": "Invalid username or password."}, status=401)
        with transaction.atomic():
            login(request, user)
            record_login(user)
        cache.delete(key)
        return _session(request)


@method_decorator(never_cache, name="dispatch")
@method_decorator(csrf_protect, name="dispatch")
class LogoutView(APIView):
    def post(self, request):
        logout(request)
        return _session(request)
