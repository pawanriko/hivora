from django.conf import settings
from rest_framework.permissions import SAFE_METHODS, BasePermission


class DemoOrStaff(BasePermission):
    def has_permission(self, request, view):
        if settings.STAFF_API:
            return request.user.is_staff
        # A simple cross-origin form POST can reach a decision endpoint even
        # when CORS blocks the response. Reject that write at the server.
        origin = request.headers.get("Origin")
        if request.method in SAFE_METHODS or origin in settings.CORS_ALLOWED_ORIGINS:
            return True
        if origin is None:
            return request.headers.get("Sec-Fetch-Site") != "cross-site"
        return origin == f"{request.scheme}://{request.get_host()}"
