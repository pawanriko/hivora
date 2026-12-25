"""Run limits across the API, real queue and simulated provider transport."""

import json
import secrets
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APITestCase

from core import queue
from core.budgets import remaining_tokens
from core.models import AuditEntry, Automation, Run
from core.tests import give_saved_key
from core.tests.test_execution import REJECTED, SYNTHESIS, plan
from core.tests.test_llm import http_error
from core.tests.test_usage import result

RUNS = "/api/runs/"
AUTOMATIONS = "/api/automations/"


class RunBudgetTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.alice = get_user_model().objects.create_user(username="alice")
        give_saved_key(cls.alice)
        cls.bob = get_user_model().objects.create_user(username="bob")

    def setUp(self):
        self.client.force_authenticate(self.alice)
        self.enterContext(patch("core.queue.kick_worker"))
        self.enterContext(patch("core.views.kick_worker"))
        self.enterContext(patch("core.queue.close_old_connections"))

    def run_now(self, **options):
        response = self.client.post(RUNS, {"goal": "Research a topic", **options})
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()["id"]

    def automation(self, **options):
        response = self.client.post(AUTOMATIONS, {
            "name": "Study", "goal": "Review notes", "steps": ["researcher"], **options,
        })
        self.assertEqual(response.status_code, 201, response.content)
        return f"{AUTOMATIONS}{response.json()['id']}/"

    def run_to_stop(self, *replies):
        with patch("core.llm.chat", side_effect=replies) as chat, self.assertLogs("core.queue"):
            queue._work()
        self.assertEqual(chat.call_count, len(replies))
        run = Run.objects.get()
        self.assertEqual(run.status, Run.Status.FAILED)
        self.assertIsNone(run.active_key)
        self.assertIsNotNone(run.finished_at)
        self.assertFalse(run.tasks.filter(status__in=["pending", "working"]).exists())
        self.assertEqual(AuditEntry.objects.filter(event="run_finished").count(), 1)
        return run

    def test_rejects_invalid_limits_for_both_creation_paths(self):
        for fields in (
            {"token_limit": 0}, {"token_limit": 2**31}, {"token_limit": True},
            {"token_limit": 1.5}, {"cost_limit_usd": "1.00"},
            {"cost_limit_usd": "0.001", "usd_per_million": "0"},
            {"cost_limit_usd": "0", "usd_per_million": "2"},
            {"cost_limit_usd": "NaN", "usd_per_million": "1"},
            {"usd_per_million": "-0.1"}, {"usd_per_million": "1000000"},
            {"usd_per_million": "0.0000001"},
        ):
            with self.subTest(fields=fields):
                data = {"goal": "Read notes", **fields}
                self.assertEqual(self.client.post(RUNS, data).status_code, 400)
                self.assertEqual(self.client.post(AUTOMATIONS, {"name": "Test", **data}).status_code, 400)
        self.assertFalse(Run.objects.exists())
        self.assertFalse(Automation.objects.exists())

    def test_automation_limits_are_private_snapshots_for_all_triggers_and_reruns(self):
        path = self.automation(
            trigger="hourly", token_limit=70, usd_per_million="2", cost_limit_usd="0.25",
            model="groq", approval_steps=["researcher"],
        )
        self.assertEqual(self.client.patch(path, {"usd_per_million": "0"}).status_code, 400)
        manual = self.client.post(path + "run/", {}).json()
        self.assertEqual(manual["token_limit"], 70)
        self.assertEqual(manual["cost_limit_usd"], "0.250000")
        hook = self.client.post(path + "webhook/", {}).json()
        self.assertEqual(self.client.post(
            hook["path"], {}, HTTP_AUTHORIZATION="Bearer " + hook["token"]
        ).status_code, 202)
        self.assertEqual(len(queue.enqueue_due_automations(timezone.now() + timedelta(days=1))), 1)
        self.assertEqual(self.client.patch(path, {
            "cost_limit_usd": None, "usd_per_million": "0", "token_limit": None,
        }).status_code, 200)
        original = f"{RUNS}{manual['id']}/"
        self.assertEqual(self.client.post(original + "rerun/", {}).status_code, 201)
        self.assertEqual(Run.objects.count(), 4)
        for run in Run.objects.all():
            self.assertEqual(run.budget, {
                "token_limit": 70, "cost_limit_usd": Decimal("0.25"), "usd_per_million": Decimal("2"),
            })
            self.assertEqual(run.approval_snapshot, ["researcher"])
            self.assertEqual(run.steps_snapshot, ["researcher"])
            self.assertEqual(run.provider_model, "groq")
            self.assertEqual(run.user, self.alice)
        self.client.force_authenticate(self.bob)
        self.assertEqual(self.client.patch(path, {"token_limit": 1}).status_code, 404)
        self.assertEqual(self.client.get(original).status_code, 404)
        self.assertEqual(self.client.post(original + "rerun/", {}).status_code, 404)
        self.assertEqual(self.client.get(RUNS).json(), [])
        self.assertEqual(self.client.get(AUTOMATIONS).json(), [])

    def test_exact_token_cap_stops_before_planner_repair(self):
        self.run_now(token_limit=5)
        run = self.run_to_stop(result("malformed plan", 2, 3))
        self.assertIn("Token limit reached", run.final_result)
        self.assertEqual((run.prompt_tokens, run.completion_tokens), (2, 3))
        self.assertEqual(run.tasks.get().status, "failed")
        self.assertFalse(run.tasks.get().retryable)

    def test_cap_stops_before_sibling_in_same_wave_and_accounts_all_receipts(self):
        pk = self.run_now(token_limit=10, usd_per_million="2.50")
        run = self.run_to_stop(
            result(plan(("researcher", 2), ("exam-coach", 2)).text, 1, 1),
            result("Draft", 5, 3, usage=((1, 2), (5, 3))),
        )
        self.assertIn("13 tokens used", run.final_result)
        self.assertEqual(run.tasks.get(agent__slug="exam-coach").status, "skipped")
        detail = self.client.get(f"{RUNS}{pk}/").json()
        self.assertEqual(detail["estimated_cost_usd"], "0.000032500000")
        self.assertEqual(detail["tasks"][1]["estimated_cost_usd"], "0.000027500000")
        self.assertIsNone(detail["tasks"][2]["estimated_cost_usd"])
        self.assertEqual(self.client.get(RUNS).json()[0]["estimated_cost_usd"], detail["estimated_cost_usd"])

    def test_fractional_cost_limit_blocks_revision_and_survives_rounding(self):
        path = self.automation(
            steps=["code-builder", "code-reviewer"], token_limit=100,
            usd_per_million="0.3", cost_limit_usd="0.000001",
        )
        self.client.post(path + "run/", {})
        self.assertEqual(remaining_tokens(Run.objects.get()), 4)
        run = self.run_to_stop(result("Draft", 2, 1), result(REJECTED.text, 1, 0))
        self.assertIn("Estimated cost reached the $0.000001 limit", run.final_result)
        self.assertEqual(run.usage_calls, 2)

    def test_unknown_usage_fails_closed_and_preserves_known_subtotals(self):
        self.run_now(token_limit=1000)
        run = self.run_to_stop(result("Incomplete", None, 8))
        self.assertIn("did not report enough usage", run.final_result)
        self.assertIsNone(run.prompt_tokens)
        self.assertEqual(run.known_completion_tokens, 8)
        self.assertIsNone(self.client.get(RUNS).json()[0]["estimated_cost_usd"])

    def test_synthesis_is_also_covered_by_the_limit(self):
        self.client.post(self.automation(token_limit=8) + "run/", {})
        run = self.run_to_stop(result("Notes", 2, 3), result(SYNTHESIS.text, 2, 3))
        self.assertIn("Token limit reached", run.final_result)
        self.assertEqual(run.usage_calls, 2)

    def test_rate_without_cap_is_only_an_estimate_and_does_not_block(self):
        self.client.post(self.automation(usd_per_million="0.50") + "run/", {})
        with patch("core.llm.chat", side_effect=[result("Notes", 2, 1), result(SYNTHESIS.text, 0, 0)]):
            queue._work()
        data = self.client.get(RUNS).json()[0]
        self.assertEqual(data["status"], "done")
        self.assertEqual(data["estimated_cost_usd"], "0.000001500000")

    def test_invalid_key_reason_survives_guard_and_no_fallback_spends_more(self):
        self.run_now(token_limit=20)
        keys = {name: {"key": secrets.token_urlsafe(32)} for name in ("groq", "gemini")}
        body = json.dumps({"error": {"code": "invalid_api_key"}}).encode()
        with (
            patch("core.executor.saved_credentials", return_value=keys),
            patch("core.llm._open", side_effect=http_error(401, body)) as send,
            self.assertLogs("core.queue"),
        ):
            queue._work()
        send.assert_called_once()
        run = Run.objects.get()
        self.assertEqual(run.status, "failed")
        self.assertIn("invalid API key", run.final_result)
        self.assertNotIn(keys["groq"]["key"], run.final_result)

    def test_retryable_provider_receipts_stop_transport_before_next_attempt(self):
        self.run_now(token_limit=5)
        keys = {name: {"key": secrets.token_urlsafe(32)} for name in ("groq", "gemini")}
        responses = [http_error(429, json.dumps({
            "usage": {"prompt_tokens": 1, "completion_tokens": count}
        }).encode()) for count in (2, 1)]
        with (
            patch("core.executor.saved_credentials", return_value=keys),
            patch("core.llm._open", side_effect=responses) as send,
            patch("core.llm.time.sleep") as sleep,
            self.assertLogs("core.queue"),
        ):
            queue._work()
        self.assertEqual(send.call_count, 2)
        sleep.assert_called_once()
        run = Run.objects.get()
        self.assertIn("Token limit reached", run.final_result)
        self.assertEqual((run.prompt_tokens, run.completion_tokens), (2, 3))
