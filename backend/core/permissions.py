"""Multi-user workspace: any active account, owner keeps admin rights."""

from django.conf import settings
from django.contrib.auth.backends import ModelBackend
from django.utils.cache import add_never_cache_headers
from rest_framework.permissions import BasePermission


def is_owner(user):
    return bool(
        settings.HIVORA_OWNER_USERNAME
        and user.is_authenticated
        and user.is_active
        and (user.is_staff or user.is_superuser)
        and user.get_username() == settings.HIVORA_OWNER_USERNAME
    )


class OwnerBackend(ModelBackend):
    # Class name kept: existing sessions store this backend path.
    def user_can_authenticate(self, user):
        # Applies to both login and reloading a saved Django session.
        return bool(user.is_active)


class IsOwner(BasePermission):
    def has_permission(self, request, view):
        return is_owner(request.user)


def private_responses(get_response):
    """Prevent cached workspace data from reappearing after logout."""

    def middleware(request):
        response = get_response(request)
        response["Content-Security-Policy"] = (
            "default-src 'self'; object-src 'none'; base-uri 'none'; "
            "frame-ancestors 'none'; form-action 'self'; "
            "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:"
        )
        if request.path_info.startswith(("/api/", "/admin/")):
            add_never_cache_headers(response)
        return response

    return middleware
