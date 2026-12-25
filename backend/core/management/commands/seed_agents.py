from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from core.agents import AGENTS, STANDING_RULES
from core.models import Agent


class Command(BaseCommand):
    help = "Refresh built-in agents while preserving enabled flags and model choices."

    def add_arguments(self, parser):
        parser.add_argument(
            "--create-only", action="store_true", help="Preserve every existing agent."
        )

    @transaction.atomic
    def handle(self, *args, **options):
        create_only = options["create_only"]
        upsert = (
            Agent.objects.get_or_create
            if create_only
            else Agent.objects.update_or_create
        )
        existing = "preserved" if create_only else "refreshed"
        created_count = 0
        for position, definition in enumerate(AGENTS, start=1):
            defaults = definition.copy()
            slug = defaults.pop("slug")
            prompt = f"{defaults['system_prompt']}\n\n{STANDING_RULES}"
            if not 150 <= len(prompt.split()) <= 250:
                raise CommandError(f"{slug} prompt must contain 150–250 words.")
            defaults.update(system_prompt=prompt, sort_order=position)
            _, created = upsert(member=None, slug=slug, defaults=defaults)
            created_count += int(created)

        return self.style.SUCCESS(
            f"Seeded {len(AGENTS)} agents ({created_count} new, "
            f"{len(AGENTS) - created_count} {existing})."
        )
