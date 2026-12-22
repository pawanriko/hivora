"""Run one explicit provider connectivity check."""

import json

from django.core.management.base import BaseCommand, CommandError

from core.provider_keys import owner_user
from core.smoke import PROVIDERS, smoke_provider


class Command(BaseCommand):
    help = "Make one small provider request and print a safe JSON diagnostic."

    def add_arguments(self, parser):
        parser.add_argument("--provider", choices=PROVIDERS, default="auto")

    def handle(self, *args, **options):
        result = smoke_provider(options["provider"], owner_user())
        self.stdout.write(json.dumps(result, sort_keys=True))
        if not result["ok"]:
            raise CommandError("Provider smoke check failed.")
