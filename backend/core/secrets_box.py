"""Encrypt user-supplied API keys at rest.

Keys are encrypted with Fernet (AES-128-CBC + HMAC) using a key derived
from Django's SECRET_KEY, so a database dump alone does not reveal them.
Plaintext keys are never returned by the API and never logged.
"""

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings


def _fernet():
    digest = hashlib.sha256(
        ("hivora-provider-keys:" + settings.SECRET_KEY).encode()
    ).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_secret(plaintext: str) -> str:
    if not plaintext:
        return ""
    return _fernet().encrypt(plaintext.encode()).decode()


def decrypt_secret(ciphertext: str) -> str:
    if not ciphertext:
        return ""
    try:
        return _fernet().decrypt(ciphertext.encode()).decode()
    except (InvalidToken, ValueError):
        return ""


def masked(plaintext: str) -> str:
    """Display hint only: first 3 + last 4 chars, never the full key."""
    if not plaintext:
        return ""
    if len(plaintext) <= 8:
        return "••••"
    return plaintext[:3] + "••••" + plaintext[-4:]
