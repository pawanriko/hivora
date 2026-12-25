from django.conf import settings
from django.contrib import admin
from django.http import FileResponse, Http404
from django.urls import include, path, re_path
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe
from django.views.generic import RedirectView

from core.auth_views import (
    EmailResendView,
    EmailVerifyView,
    LoginView,
    LogoutView,
    PasswordResetConfirmView,
    PasswordResetRequestView,
    RecoverView,
    RegenerateCodeView,
    SessionView,
    SignupView,
)
from core.oauth_views import OAuthCallbackView, OAuthStartView


@never_cache
@require_safe
def workspace(request):
    # Serve only Vite's fixed entry point. WhiteNoise serves collected assets.
    try:
        index = (settings.FRONTEND_DIST / "index.html").open("rb")
    except FileNotFoundError:
        raise Http404(
            "Build the frontend first or run the Vite development server."
        ) from None
    return FileResponse(index, content_type="text/html; charset=utf-8")


urlpatterns = [
    # No second password endpoint outside the rate-limited JSON sign-in flow.
    path("admin/login/", RedirectView.as_view(url="/")),
    path("admin/", admin.site.urls),
    path("api/auth/session/", SessionView.as_view(), name="session"),
    path("api/auth/login/", LoginView.as_view(), name="login"),
    path("api/auth/signup/", SignupView.as_view(), name="signup"),
    path("api/auth/recover/", RecoverView.as_view(), name="recover"),
    path("api/auth/regenerate/", RegenerateCodeView.as_view(), name="regenerate"),
    path(
        "api/auth/password-reset/request/",
        PasswordResetRequestView.as_view(),
        name="password-reset-request",
    ),
    path(
        "api/auth/password-reset/confirm/",
        PasswordResetConfirmView.as_view(),
        name="password-reset-confirm",
    ),
    path(
        "api/auth/email-verification/verify/",
        EmailVerifyView.as_view(),
        name="email-verification-verify",
    ),
    path(
        "api/auth/email-verification/resend/",
        EmailResendView.as_view(),
        name="email-verification-resend",
    ),
    path("api/auth/logout/", LogoutView.as_view(), name="logout"),
    path(
        "api/auth/oauth/<str:provider>/start/",
        OAuthStartView.as_view(),
        name="oauth-start",
    ),
    path(
        "api/auth/oauth/<str:provider>/callback/",
        OAuthCallbackView.as_view(),
        name="oauth-callback",
    ),
    path("api/", include("core.urls")),
    path("", workspace, name="workspace"),
    re_path(r"^(?!(?:api|admin|static)(?:/|$))[\w/-]+$", workspace),
]
