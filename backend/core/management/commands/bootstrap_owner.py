"""Create an initial owner without updating existing credentials on redeploy."""

import os

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q

from core.permissions import is_owner


class Command(BaseCommand):
    help = "Create the configured owner once on an empty installation."

    @transaction.atomic
    def handle(self, *args, **options):
        username = settings.HIVORA_OWNER_USERNAME
        if not username:
            raise CommandError(
                "Set HIVORA_OWNER_USERNAME to the owner's Django username."
            )
        User = get_user_model()
        existing = User.objects.filter(username=username).first()
        if existing:
            if not is_owner(existing) or not existing.has_usable_password():
                raise CommandError(
                    "Existing account is not an active owner with a usable password."
                )
            if (
                User.objects.exclude(pk=existing.pk)
                .filter(Q(is_staff=True) | Q(is_superuser=True))
                .exists()
            ):
                raise CommandError(
                    "Resolve additional privileged accounts before startup."
                )
            return "Existing owner preserved."
        if User.objects.exists():
            raise CommandError(
                "Refusing to create a new owner in a nonempty user database."
            )

        password = os.getenv("HIVORA_OWNER_PASSWORD", "")
        if not 12 <= len(password) <= 1024 or not password.strip():
            raise CommandError(
                "Set HIVORA_OWNER_PASSWORD to a strong password of 12–1024 characters."
            )
        owner = User(
            username=username, is_active=True, is_staff=True, is_superuser=True
        )
        try:
            owner.full_clean(exclude=["password"])
            validate_password(password, user=owner)
        except ValidationError:
            raise CommandError(
                "Invalid owner name or weak password. Use a strong unique password."
            ) from None
        if owner.username != username:
            raise CommandError(
                "Use a normalized Django username for HIVORA_OWNER_USERNAME."
            )
        owner.set_password(password)
        owner.save()
        return "Owner created. Remove HIVORA_OWNER_PASSWORD from the environment."
