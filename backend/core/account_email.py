"""Email verification and password-reset tokens plus mail delivery.

Tokens are Django signed, timestamped payloads (``django.core.signing``):
tamper-proof, expiring, and bound to the account state they were issued
for, so a reset link dies as soon as the password changes and a
verification link dies if the address changes. The payload carries no
raw email address or password material, only keyed/one-way fingerprints.

Delivery never raises into a request: when SMTP is not configured in
production the message is logged (without the link) and dropped, so
signup/reset keep working and simply deliver nothing until the operator
sets the EMAIL_* environment variables.
"""

import hashlib
import hmac
import logging
from urllib.parse import urlencode

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import signing
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.core.validators import EmailValidator
from django.utils import timezone

from .models import UserProfile
from .permissions import is_owner

logger = logging.getLogger(__name__)

RESET_MAX_AGE = 60 * 60  # 1 hour
VERIFY_MAX_AGE = 72 * 60 * 60  # 3 days
MAX_EMAIL_LENGTH = 254

_validate_email = EmailValidator()


def normalize_email(value):
    """Return the cleaned address, or None when it is not a valid email."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    if not value or len(value) > MAX_EMAIL_LENGTH or "\x00" in value:
        return None
    try:
        _validate_email(value)
    except ValidationError:
        return None
    # Django lowercases the domain part; lookups use __iexact throughout.
    return get_user_model().objects.normalize_email(value)


def effective_email(user):
    """Where account mail for this user goes.

    The owner's address may exist only as the HIVORA_OWNER_EMAIL OAuth
    allowlist entry and never have been stored on the user row; fall
    back to it so the owner can recover the account too.
    """
    if user.email:
        return user.email
    if is_owner(user):
        return getattr(settings, "HIVORA_OWNER_EMAIL", "") or ""
    return ""


def email_verified(user):
    profile = UserProfile.objects.filter(user=user).only("email_verified").first()
    return bool(profile and profile.email_verified)


def mark_email_verified(user):
    profile, _ = UserProfile.objects.get_or_create(user=user)
    if not profile.email_verified:
        profile.email_verified = True
        profile.email_verified_at = timezone.now()
        profile.save(update_fields=["email_verified", "email_verified_at", "updated_at"])
    return profile


def _email_fingerprint(email):
    return hashlib.sha256(email.strip().lower().encode()).hexdigest()


def _password_fingerprint(user):
    return hmac.new(
        settings.SECRET_KEY.encode(), user.password.encode(), hashlib.sha256
    ).hexdigest()


def make_token(user, purpose):
    payload = {
        "uid": user.pk,
        "email": _email_fingerprint(effective_email(user)),
    }
    if purpose == "reset":
        payload["pwd"] = _password_fingerprint(user)
    return signing.dumps(payload, salt=f"hivora-{purpose}", compress=True)


def user_for_token(token, purpose):
    """Resolve a token to its user, or None if invalid/expired/stale."""
    if (
        not isinstance(token, str)
        or not token
        or len(token) > 512
        or any(0xD800 <= ord(char) <= 0xDFFF for char in token)
    ):
        return None
    max_age = RESET_MAX_AGE if purpose == "reset" else VERIFY_MAX_AGE
    try:
        payload = signing.loads(token, salt=f"hivora-{purpose}", max_age=max_age)
    except signing.BadSignature:
        return None
    if not isinstance(payload, dict) or not isinstance(payload.get("uid"), int):
        return None
    user = get_user_model().objects.filter(pk=payload["uid"], is_active=True).first()
    if user is None:
        return None
    address = effective_email(user)
    if not address or not hmac.compare_digest(
        str(payload.get("email", "")), _email_fingerprint(address)
    ):
        return None
    if purpose == "reset" and not hmac.compare_digest(
        str(payload.get("pwd", "")), _password_fingerprint(user)
    ):
        return None
    return user


def _action_url(request, path, token):
    base = getattr(settings, "HIVORA_PUBLIC_BASE_URL", "")
    if base:
        url = base.rstrip("/") + path
    elif request is not None:
        url = request.build_absolute_uri(path)
    else:
        url = path
    return url + "?" + urlencode({"token": token})


def send_account_email(user, purpose, request=None):
    """Send a verify/reset link. Returns True only if mail was handed off.

    Never raises and never logs the link or token.
    """
    address = effective_email(user)
    if not address:
        return False
    if "dummy" in settings.EMAIL_BACKEND:
        logger.warning(
            "Hivora %s email for user %s not sent: SMTP is not configured "
            "(set EMAIL_HOST and friends).",
            purpose,
            user.pk,
        )
        return False
    token = make_token(user, purpose)
    if purpose == "reset":
        subject = "Reset your Hivora password"
        link = _action_url(request, "/reset-password", token)
        body = (
            f"Hi {user.get_username()},\n\n"
            "Someone asked to reset the password for your Hivora account.\n"
            f"Open this link within 1 hour to choose a new password:\n\n{link}\n\n"
            "If this was not you, ignore this email; your password stays "
            "unchanged.\n"
        )
    else:
        subject = "Verify your Hivora email address"
        link = _action_url(request, "/verify-email", token)
        body = (
            f"Hi {user.get_username()},\n\n"
            "Confirm this email address for your Hivora account by opening "
            f"this link within 3 days:\n\n{link}\n\n"
            "Verifying lets you reset your password by email later. "
            "If you did not create a Hivora account, ignore this email.\n"
        )
    try:
        send_mail(
            subject,
            body,
            settings.DEFAULT_FROM_EMAIL,
            [address],
            fail_silently=False,
        )
    except Exception:
        logger.exception(
            "Hivora %s email for user %s failed to send.", purpose, user.pk
        )
        return False
    return True
