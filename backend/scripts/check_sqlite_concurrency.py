"""Exercise simultaneous API submissions and claims on a disposable SQLite file."""

import os
import secrets
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    with tempfile.TemporaryDirectory(prefix="hivora-queue-") as directory:
        os.environ.pop("RENDER", None)
        os.environ["DJANGO_SETTINGS_MODULE"] = "hivora.settings"
        os.environ["DJANGO_SECRET_KEY"] = secrets.token_urlsafe(64)
        os.environ["DATABASE_URL"] = "sqlite:///" + str(
            Path(directory) / "queue.sqlite3"
        )
        os.environ["ALLOWED_HOSTS"] = "localhost,127.0.0.1,[::1]"
        os.environ["HIVORA_OWNER_USERNAME"] = "concurrency-owner"
        import django

        django.setup()
        from django.contrib.auth import get_user_model
        from django.core.management import call_command
        from django.db import close_old_connections, connections
        from rest_framework.test import APIClient

        from core import queue
        from core.models import Run

        call_command("migrate", verbosity=0)
        call_command("seed_agents", verbosity=0)
        owner = get_user_model().objects.create_user(
            username="concurrency-owner", is_staff=True
        )

        def submit(i, barrier):
            close_old_connections()
            try:
                client = APIClient(HTTP_HOST="localhost")
                client.force_authenticate(user=owner)
                barrier.wait(timeout=15)
                return (
                    client
                    .post(
                        "/api/runs/",
                        {"goal": f"Research topic {i}"},
                        content_type="application/json",
                    )
                    .status_code
                )
            finally:
                connections.close_all()

        def claim(barrier):
            close_old_connections()
            try:
                barrier.wait(timeout=15)
                return queue.claim_next()
            finally:
                connections.close_all()

        with patch("core.queue.kick_worker"), ThreadPoolExecutor(max_workers=6) as pool:
            for _ in range(5):
                barrier = Barrier(6)
                results = list(
                    pool.map(lambda i, barrier=barrier: submit(i, barrier), range(6))
                )
                if results != [201] * 6:
                    raise AssertionError(f"Unexpected HTTP statuses: {results}")
            barrier = Barrier(6)
            claims = list(pool.map(lambda _: claim(barrier), range(6)))
        assert sum(value is not None for value in claims) == 1, claims
        assert Run.objects.filter(status="running").count() == 1
        assert Run.objects.filter(status="queued").count() == 29
        connections.close_all()
        print("PASS 30/30 concurrent submissions, 1/1 exclusive claim")


if __name__ == "__main__":
    main()
