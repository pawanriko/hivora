from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from core.agents import AGENTS, STANDING_RULES
from core.models import Agent


class Command(BaseCommand):
    help = "Refresh built-in agents while preserving enabled flags and model choices."

    @transaction.atomic
    def handle(self, *args, **options):
        created_count = 0
        for position, definition in enumerate(AGENTS, start=1):
            defaults = definition.copy()
            slug = defaults.pop("slug")
            prompt = f"{defaults['system_prompt']}\n\n{STANDING_RULES}"
            if not 150 <= len(prompt.split()) <= 250:
                raise CommandError(f"{slug} prompt must contain 150–250 words.")
            defaults.update(system_prompt=prompt, sort_order=position)
            _, created = Agent.objects.update_or_create(slug=slug, defaults=defaults)
            created_count += int(created)

        return self.style.SUCCESS(
            f"Seeded {len(AGENTS)} agents ({created_count} new, "
            f"{len(AGENTS) - created_count} refreshed)."
        )
