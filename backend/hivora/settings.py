"""Hivora server configuration. Real environment variables take precedence."""

import os
from pathlib import Path
from urllib.parse import urlsplit

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

from .config import database_config, is_true

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env", interpolate=False)

SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "").strip()
if not SECRET_KEY:
    raise ImproperlyConfigured("Set DJANGO_SECRET_KEY before running Django.")

ON_RENDER = is_true(os.getenv("RENDER", ""))
HIVORA_OWNER_USERNAME = os.getenv("HIVORA_OWNER_USERNAME", "").strip()
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")

LOCAL_HOSTS = ("localhost", "127.0.0.1", "[::1]")
ALLOWED_HOSTS = [
    host.strip() for host in os.getenv("ALLOWED_HOSTS", "").split(",") if host.strip()
]
render_host = os.getenv("RENDER_EXTERNAL_HOSTNAME", "").strip()
if ON_RENDER and render_host and render_host not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append(render_host)
if any("*" in h or h.startswith(".") for h in ALLOWED_HOSTS) or (
    ON_RENDER and not ALLOWED_HOSTS
):
    raise ImproperlyConfigured("Use explicit ALLOWED_HOSTS, without a wildcard.")
ALLOWED_HOSTS = ALLOWED_HOSTS or list(LOCAL_HOSTS)
LOCAL_ONLY = not ON_RENDER and set(ALLOWED_HOSTS).issubset(LOCAL_HOSTS)
DEBUG = LOCAL_ONLY and is_true(os.getenv("DJANGO_DEBUG", ""))
AUTHENTICATION_BACKENDS = ["core.permissions.OwnerBackend"]
CSRF_FAILURE_VIEW = "core.auth_views.csrf_failure"
CSRF_TRUSTED_ORIGINS = []
for origin in os.getenv("CSRF_TRUSTED_ORIGINS", "").split(","):
    origin = origin.strip()
    if not origin:
        continue
    parsed = urlsplit(origin)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or "*" in origin
        or parsed.username is not None
        or parsed.path
        or parsed.query
        or parsed.fragment
    ):
        raise ImproperlyConfigured(
            "CSRF_TRUSTED_ORIGINS must list exact HTTPS origins."
        )
    CSRF_TRUSTED_ORIGINS.append(origin)
SESSION_COOKIE_HTTPONLY = True
# The frontend receives the CSRF token from the session endpoint's JSON,
# never by reading this cookie, so keep it out of JavaScript's reach.
CSRF_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_AGE = 12 * 60 * 60

if ON_RENDER:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = True
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = False
    SECURE_HSTS_PRELOAD = False

# --- Account email (verification + password reset) ------------------------
# Owner's Google allowlist address; also the owner's password-reset target
# when no email is stored on the owner user row. (OAuth reads the same env
# var directly; this copy is for the email flows.)
HIVORA_OWNER_EMAIL = os.getenv("HIVORA_OWNER_EMAIL", "").strip().lower()
# Set EMAIL_HOST (plus EMAIL_HOST_USER / EMAIL_HOST_PASSWORD /
# DEFAULT_FROM_EMAIL as your provider requires) to enable real delivery.
# Without it, local development prints mail to the console and production
# drops it with a log warning instead of crashing requests; signup and
# recovery codes keep working either way.
EMAIL_HOST = os.getenv("EMAIL_HOST", "").strip()
EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER", "").strip()
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_SSL = is_true(os.getenv("EMAIL_USE_SSL", ""))
# STARTTLS by default; implicit SSL (port 465) replaces it, not adds to it.
EMAIL_USE_TLS = is_true(os.getenv("EMAIL_USE_TLS", "" if EMAIL_USE_SSL else "true"))
if EMAIL_USE_TLS and EMAIL_USE_SSL:
    raise ImproperlyConfigured("Set only one of EMAIL_USE_TLS and EMAIL_USE_SSL.")
try:
    EMAIL_PORT = int(os.getenv("EMAIL_PORT", "").strip() or (465 if EMAIL_USE_SSL else 587))
    EMAIL_TIMEOUT = int(os.getenv("EMAIL_TIMEOUT", "").strip() or 10)
except ValueError:
    raise ImproperlyConfigured("EMAIL_PORT and EMAIL_TIMEOUT must be integers.") from None
if not 1 <= EMAIL_PORT <= 65535 or not 1 <= EMAIL_TIMEOUT <= 120:
    raise ImproperlyConfigured("EMAIL_PORT or EMAIL_TIMEOUT is out of range.")
DEFAULT_FROM_EMAIL = (
    os.getenv("DEFAULT_FROM_EMAIL", "").strip()
    or EMAIL_HOST_USER
    or "Hivora <no-reply@localhost>"
)
SERVER_EMAIL = DEFAULT_FROM_EMAIL
HIVORA_EMAIL_CONFIGURED = bool(EMAIL_HOST)
if EMAIL_HOST:
    EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
elif LOCAL_ONLY:
    EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
else:
    EMAIL_BACKEND = "django.core.mail.backends.dummy.EmailBackend"
# Public origin used in emailed links, e.g. https://hivora.onrender.com.
# Optional: without it links are built from the request host, which
# ALLOWED_HOSTS already restricts. Set it if a custom domain is added.
HIVORA_PUBLIC_BASE_URL = os.getenv("HIVORA_PUBLIC_BASE_URL", "").strip().rstrip("/")
if HIVORA_PUBLIC_BASE_URL:
    parsed_base = urlsplit(HIVORA_PUBLIC_BASE_URL)
    if (
        parsed_base.scheme not in ("https", "http")
        or not parsed_base.hostname
        or parsed_base.username is not None
        or parsed_base.path
        or parsed_base.query
        or parsed_base.fragment
        or (ON_RENDER and parsed_base.scheme != "https")
    ):
        raise ImproperlyConfigured(
            "HIVORA_PUBLIC_BASE_URL must be an exact origin, HTTPS on Render."
        )

DATABASES = {
    "default": database_config(
        os.getenv("DATABASE_URL", ""), BASE_DIR, hosted=ON_RENDER
    )
}

CORS_ALLOWED_ORIGINS = ["http://localhost:5173"] if LOCAL_ONLY else []
CORS_URLS_REGEX = r"^/api/"
CORS_ALLOW_METHODS = ["GET", "HEAD", "OPTIONS", "POST", "PATCH", "DELETE"]
REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["core.parsers.RequestJSONParser"],
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.SessionAuthentication"
    ],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    # Per-user creation throttles (see core.views.PostUserRateThrottle).
    # Generous for a person clicking, tight enough to stop scripted spam
    # from queueing provider work or automation-chat calls.
    "DEFAULT_THROTTLE_RATES": {
        "run_create": "30/min",
        "automation_create": "30/min",
        "automation_chat": "30/min",
    },
    "TEST_REQUEST_DEFAULT_FORMAT": "json",
}

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "corsheaders",
    "rest_framework",
    "core.apps.CoreConfig",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "core.permissions.private_responses",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

FRONTEND_DIST = BASE_DIR.parent / "frontend" / "dist"
STATICFILES_DIRS = [("app", FRONTEND_DIST)] if FRONTEND_DIST.is_dir() else []
STATIC_ROOT = BASE_DIR / "staticfiles"
if ON_RENDER or (not DEBUG and STATIC_ROOT.is_dir()):
    # After core.permissions.private_responses (index 2) so its
    # Content-Security-Policy also covers WhiteNoise-served assets.
    MIDDLEWARE.insert(3, "whitenoise.middleware.WhiteNoiseMiddleware")

ROOT_URLCONF = "hivora.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "hivora.wsgi.application"


AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]


LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
