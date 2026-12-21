"""Enqueue automations whose scheduled time has passed."""

from django.core.management.base import BaseCommand

from core.queue import enqueue_due_automations


class Command(BaseCommand):
    help = "Enqueue due scheduled automations (hourly/daily/weekly)."

    def handle(self, *args, **options):
        runs = enqueue_due_automations()
        self.stdout.write(f"Enqueued {len(runs)} automation run(s).")
