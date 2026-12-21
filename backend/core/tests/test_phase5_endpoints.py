"""Owner event snapshots, downloadable run records and public readiness."""

import secrets
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.db import OperationalError, connection
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from core.models import Agent, ApprovalItem, Run, Task


class HealthTests(APITestCase):
    def test_health_reports_configuration_without_contacting_providers(self):
        key = secrets.token_urlsafe(32)
        for groq, gemini in (("", ""), (key, " "), ("", key), (key, key)):
            config = {"GROQ_API_KEY": groq, "GEMINI_API_KEY": gemini}
            with (
                self.subTest(groq=bool(groq.strip()), gemini=bool(gemini.strip())),
                patch.dict("os.environ", config),
                patch("core.llm._open") as network,
            ):
                response = self.client.get("/api/health/")
                self.assertEqual(response.status_code, 200)
                data = response.json()
                self.assertEqual(data["status"], "ok")
                self.assertIs(data["db"], True)
                self.assertIs(data["groq_configured"], bool(groq.strip()))
                self.assertIs(data["gemini_configured"], bool(gemini.strip()))
                self.assertNotIn(key, response.content.decode())
                network.assert_not_called()

    def test_database_outage_returns_503_without_internal_error_text(self):
        with patch.object(
            connection, "cursor", side_effect=OperationalError("private error text")
        ):
            response = self.client.get("/api/health/")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["status"], "degraded")
        self.assertIs(response.json()["db"], False)
        self.assertIsInstance(response.json()["groq_configured"], bool)
        self.assertIsInstance(response.json()["gemini_configured"], bool)
        self.assertNotIn("private error text", response.content.decode())


@override_settings(HIVORA_OWNER_USERNAME="owner")
class RunEndpointsTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = get_user_model().objects.create_user(
            username="owner", is_staff=True
        )
        cls.record = Run.objects.create(
            goal="Review the database migration.",
            status=Run.Status.RUNNING,
            worker_token=uuid4(),
        )
        agent = Agent.objects.create(
            name="Reviewer",
            slug="reviewer",
            role="Reviewer",
            system_prompt="Internal assignment policy.",
        )
        cls.task = Task.objects.create(
            run=cls.record,
            agent=agent,
            wave=2,
            title="Assess migration",
            instruction="Check rollback safety.",
            status=Task.Status.WORKING,
            started_at=timezone.now(),
        )
        cls.path = f"/api/runs/{cls.record.pk}/"

    def setUp(self):
        self.client.force_login(self.owner)
        self.enterContext(patch("core.views.kick_worker"))
        self.enterContext(patch("core.live_views.kick_worker"))

    def finish(self):
        now = timezone.now()
        Task.objects.filter(pk=self.task.pk).update(
            status=Task.Status.DONE,
            finished_at=now,
            output="Rollback works. ✓",
            prompt_tokens=137,
            known_prompt_tokens=137,
            usage_calls=1,
        )
        Run.objects.filter(pk=self.record.pk).update(
            status=Run.Status.DONE,
            finished_at=now,
            final_result="Migration is reversible.",
            worker_token=None,
            prompt_tokens=137,
            known_prompt_tokens=137,
            usage_calls=1,
        )
        return ApprovalItem.objects.create(run=self.record, action="Deploy the project")

    def events(self, cursor=None):
        params = {} if cursor is None else {"cursor": cursor}
        response = self.client.get(self.path + "events/", params)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertIn("no-store", response.get("Cache-Control", ""))
        payload = response.json()
        self.assertRegex(payload["cursor"], r"^[a-f0-9]{64}$")
        return payload

    def test_events_and_downloads_require_the_owner(self):
        self.client.logout()
        for endpoint in ("events/", "export/?format=json", "export/?format=md"):
            with self.subTest(endpoint=endpoint):
                response = self.client.get(self.path + endpoint)
                self.assertEqual(response.status_code, 403)
                self.assertNotIn(self.record.goal, response.content.decode())
                self.assertIn("no-store", response.get("Cache-Control", ""))

    def test_initial_snapshot_matches_detail_without_private_information(self):
        snapshot = self.events()
        detail = self.client.get(self.path).json()
        self.assertEqual(snapshot["run"], detail)
        self.assertNotIn(str(self.record.worker_token), str(snapshot))
        self.assertNotIn(self.task.agent.system_prompt, str(snapshot))
        self.assertEqual(snapshot["cursor"], self.events()["cursor"])

    def test_cursor_tracks_task_status_output_usage_and_final_result(self):
        snapshot = self.events()
        for key, value in (
            ("output", "Draft A"),
            ("output", "Draft B"),
            ("prompt_tokens", 0),
            ("status", Task.Status.DONE),
        ):
            with self.subTest(key=key, value=value):
                Task.objects.filter(pk=self.task.pk).update(**{key: value})
                updated = self.events(snapshot["cursor"])
                self.assertNotEqual(updated["cursor"], snapshot["cursor"])
                self.assertEqual(updated["run"]["tasks"][0][key], value)
                snapshot = updated
        decision = self.finish()
        completed = self.events(snapshot["cursor"])
        self.assertNotEqual(completed["cursor"], snapshot["cursor"])
        self.assertEqual(completed["run"]["status"], "done")
        self.assertEqual(completed["run"]["final_result"], "Migration is reversible.")
        decision.status = ApprovalItem.Status.APPROVED
        decision.save(update_fields=["status"])
        decided = self.events(completed["cursor"])
        self.assertNotEqual(decided["cursor"], completed["cursor"])
        self.assertEqual(decided["run"]["approvals"][0]["status"], "approved")

    def test_unchanged_active_run_times_out_without_writing_to_history(self):
        snapshot = self.events()
        with patch("core.live_views.EVENT_WAIT_SECONDS", 0):
            unchanged = self.events(snapshot["cursor"])
        self.assertEqual(unchanged, {"cursor": snapshot["cursor"], "run": None})
        self.assertEqual(self.client.get(self.path).json(), snapshot["run"])

    def test_unchanged_terminal_runs_never_wait_for_updates(self):
        self.finish()
        for status in (Run.Status.DONE, Run.Status.FAILED):
            with self.subTest(status=status):
                Run.objects.filter(pk=self.record.pk).update(status=status)
                latest = self.events()
                with patch(
                    "core.live_views.time.sleep",
                    side_effect=AssertionError("unexpected delay"),
                ):
                    unchanged = self.events(latest["cursor"])
                self.assertEqual(unchanged, {"cursor": latest["cursor"], "run": None})

    def test_waiter_returns_an_update_arriving_during_the_wait(self):
        initial = self.events()

        def complete_task(_delay):
            Task.objects.filter(pk=self.task.pk).update(output="New work.")

        with patch("core.live_views.time.sleep", side_effect=complete_task) as sleep:
            changed = self.events(initial["cursor"])
        sleep.assert_called_once()
        self.assertNotEqual(changed["cursor"], initial["cursor"])
        self.assertEqual(changed["run"]["tasks"][0]["output"], "New work.")

    def test_invalid_cursor_rejected_before_wait(self):
        for cursor in ("x", "a" * 63, "a" * 65, "G" * 64, "A" * 64):
            with self.subTest(cursor=cursor):
                response = self.client.get(self.path + "events/", {"cursor": cursor})
                self.assertEqual(response.status_code, 400)

    def test_nonexistent_runs_are_not_exported_or_polled(self):
        for action in ("events/", "export/?format=md", "export/?format=json"):
            with self.subTest(action=action):
                self.assertEqual(
                    self.client.get(
                        f"/api/runs/{self.record.pk + 1}/" + action
                    ).status_code,
                    404,
                )

    def download(self, fmt, mime):
        result = self.client.get(self.path + "export/", {"format": fmt})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result["Content-Type"].split(";")[0], mime)
        self.assertIn("no-store", result.get("Cache-Control", ""))
        self.assertIn("attachment", result["Content-Disposition"])
        self.assertIn(
            f"hivora-run-{self.record.pk}.{fmt}", result["Content-Disposition"]
        )
        for private in (
            "system_prompt",
            "worker_token",
            "lease_expires_at",
            self.task.agent.system_prompt,
        ):
            self.assertNotIn(private, result.content.decode())
        return result

    def test_json_export_is_a_complete_detail_snapshot_with_unknown_usage_preserved(
        self,
    ):
        self.finish()
        exported = self.download("json", "application/json").json()
        self.assertEqual(exported, self.client.get(self.path).json())
        self.assertEqual(exported["approvals"][0]["status"], "pending")
        for row in (exported, exported["tasks"][0]):
            self.assertEqual(row["usage_calls"], 1)
            self.assertEqual(row["prompt_tokens"], 137)
            self.assertIsNone(row["completion_tokens"])
            self.assertEqual(row["known_prompt_tokens"], 137)
            self.assertIsNone(row["known_completion_tokens"])

    def test_markdown_download_preserves_work_and_distinguishes_unknown_from_zero(self):
        self.finish()
        body = self.download("md", "text/markdown").content.decode()
        for text in (
            self.record.goal,
            "Migration is reversible.",
            self.task.title,
            self.task.instruction,
            "Rollback works. ✓",
            self.task.agent.name,
            "Deploy the project",
            "pending",
            "137",
            "not reported",
        ):
            self.assertIn(text.casefold(), body.casefold())

    def test_export_rejects_unsupported_formats(self):
        result = self.client.get(self.path + "export/", {"format": "html"})
        self.assertEqual(result.status_code, 400)
        self.assertNotIn("Content-Disposition", result)

    def test_busy_wait_slots_return_immediately(self):
        from core.live_views import _wait_slots

        initial = self.events()
        self.assertTrue(_wait_slots.acquire(blocking=False))
        self.assertTrue(_wait_slots.acquire(blocking=False))
        try:
            with patch(
                "core.live_views.time.sleep",
                side_effect=AssertionError("unexpected wait"),
            ):
                self.assertEqual(self.events(initial["cursor"])["run"], None)
        finally:
            _wait_slots.release()
            _wait_slots.release()

    def test_markdown_fence_contains_untrusted_markdown_and_crlf(self):
        payload = (
            "before"
            + chr(13)
            + chr(10)
            + "```"
            + chr(13)
            + "<script>example</script>"
            + chr(13)
            + "`````"
        )
        Task.objects.filter(pk=self.task.pk).update(output=payload)
        body = self.download("md", "text/markdown").content.decode()
        expected = "\n".join(
            ["``````", "before", "```", "<script>example</script>", "`````", "``````"]
        )
        self.assertIn(expected, body)
        self.assertNotIn(chr(13), body)
