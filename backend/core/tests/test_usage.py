"""Provider receipts, fallback, and validation failures through the real executor."""

from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from core import executor, llm, queue
from core.models import Agent, Run, Task
from core.serializers import RunDetailSerializer, RunSummarySerializer
from core.tests.test_execution import CODE_PLAN, PASSED, REJECTED, SYNTHESIS, plan


def result(text, prompt, completion, *, usage=()):
    return llm.ChatResult(
        text,
        "groq",
        10,
        prompt_tokens=prompt,
        completion_tokens=completion,
        usage=usage,
    )


class UsageTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_agents", stdout=StringIO())

    def execute(self, *replies, goal="Write code"):
        with (
            patch("core.queue.kick_worker"),
            patch("core.llm.chat", side_effect=replies),
        ):
            run = queue.enqueue_run(goal)
            run_id, token = queue.claim_next()
            try:
                executor.execute_run(run_id, token)
            except llm.LLMError:
                queue._fail_run(run_id, token, "Provider unavailable.")
        run.refresh_from_db()
        self.assertEqual(run.usage_calls, len(replies))
        return run

    def test_repair_revision_review_and_synthesis_accumulate_in_place(self):
        run = self.execute(
            result("invalid plan", 1, 2),
            result(CODE_PLAN.text, 3, 4),
            result("draft", 5, 6),
            result(REJECTED.text, 7, 8),
            result("fixed", 9, 10),
            result(PASSED.text, 11, 12),
            result(SYNTHESIS.text, 13, 14),
        )
        self.assertEqual(run.status, "done")
        self.assertEqual((run.prompt_tokens, run.completion_tokens), (49, 56))
        data = RunDetailSerializer(run).data
        self.assertEqual(data["prompt_tokens"], 49)
        self.assertEqual(RunSummarySerializer(run).data["completion_tokens"], 56)
        self.assertEqual(
            {
                task["agent"]["slug"]: (
                    task["usage_calls"],
                    task["prompt_tokens"],
                    task["completion_tokens"],
                )
                for task in data["tasks"]
            },
            {
                "orchestrator": (3, 17, 20),
                "code-builder": (2, 14, 16),
                "code-reviewer": (2, 18, 20),
            },
        )

    def test_incomplete_receipts_preserve_partial_sum_and_real_zero(self):
        run = self.execute(
            result(CODE_PLAN.text, None, 0),
            result("draft", 5, 2),
            result(PASSED.text, 0, 3),
            result(SYNTHESIS.text, 7, 0),
        )
        self.assertIsNone(run.prompt_tokens)
        self.assertEqual(run.known_prompt_tokens, 12)
        self.assertEqual(run.completion_tokens, 5)
        self.assertEqual(run.known_completion_tokens, 5)
        lead = run.tasks.get(agent__slug="orchestrator")
        self.assertIsNone(lead.prompt_tokens)
        self.assertEqual(lead.known_prompt_tokens, 7)
        self.assertEqual(lead.completion_tokens, 0)
        self.assertEqual(run.tasks.get(agent__slug="code-reviewer").prompt_tokens, 0)

    def test_provider_fallback_receipts_do_not_double_count_the_last_answer(self):
        run = self.execute(
            result(plan(("exam-coach", 2)).text, 3, 2),
            result("Notes", 7, 8, usage=((5, 6), (None, None), (7, 8))),
            result(SYNTHESIS.text, 4, 5),
            goal="Prepare exam notes",
        )
        coach = run.tasks.get(agent__slug="exam-coach")
        self.assertEqual(coach.usage_calls, 1)
        self.assertEqual(
            (coach.known_prompt_tokens, coach.known_completion_tokens), (12, 14)
        )
        self.assertEqual(
            (run.known_prompt_tokens, run.known_completion_tokens), (19, 21)
        )
        self.assertIsNone(run.prompt_tokens)
        self.assertIsNone(run.completion_tokens)

    def test_failed_planning_and_deterministic_fallback_count_only_provider_calls(self):
        with self.assertLogs("core.planning", level="WARNING"):
            run = self.execute(
                llm.LLMError("Invalid response", usage=((3, 2),)),
                result("Notes", 7, 8),
                result(SYNTHESIS.text, 4, 5),
                goal="Prepare exam notes",
            )
        self.assertEqual(run.status, "done")
        self.assertEqual((run.prompt_tokens, run.completion_tokens), (14, 15))
        self.assertEqual(run.tasks.get(agent__slug="orchestrator").usage_calls, 2)

    def test_rejected_generation_is_accounted_before_worker_failure(self):
        run = self.execute(
            result(CODE_PLAN.text, 10, 20),
            llm.LLMError("Rejected", usage=((6, 0), (4, None))),
        )
        self.assertEqual(run.status, "failed")
        self.assertEqual(run.prompt_tokens, 20)
        self.assertEqual(run.known_completion_tokens, 20)
        self.assertIsNone(run.completion_tokens)
        self.assertEqual(run.tasks.get(agent__slug="code-builder").prompt_tokens, 10)
        reviewer = run.tasks.get(agent__slug="code-reviewer")
        self.assertEqual(reviewer.usage_calls, 0)
        self.assertIsNone(reviewer.known_prompt_tokens)

    def test_failed_synthesis_cannot_turn_partial_counts_into_totals(self):
        run = self.execute(
            result(CODE_PLAN.text, 10, 20),
            result("Draft", 5, 4),
            result(PASSED.text, 8, 7),
            # A real failed provider call carries an unknown-usage receipt;
            # only zero-call failures (e.g. missing key) have none.
            llm.LLMError("Missing usage", usage=((None, None),)),
        )
        self.assertEqual(run.status, "failed")
        self.assertIsNone(run.prompt_tokens)
        self.assertIsNone(run.completion_tokens)
        self.assertEqual(
            (run.known_prompt_tokens, run.known_completion_tokens), (23, 31)
        )
        self.assertEqual(run.tasks.get(agent__slug="orchestrator").usage_calls, 2)

    def test_expiry_during_synthesis_marks_orchestrator_usage_incomplete(self):
        def interrupted():
            lead = Task.objects.get(run=run, agent__slug="orchestrator")
            self.assertEqual(lead.status, Task.Status.WORKING)
            self.assertEqual(lead.prompt_tokens, 10)
            Run.objects.filter(pk=run.pk).update(
                lease_expires_at=timezone.now() - timedelta(seconds=1)
            )
            queue.reap_expired()
            return result(SYNTHESIS.text, 5, 5)

        replies = iter(
            [
                result(CODE_PLAN.text, 10, 20),
                result("Draft", 5, 4),
                result(PASSED.text, 8, 7),
            ]
        )
        with (
            patch("core.queue.kick_worker"),
            patch(
                "core.llm.chat",
                side_effect=lambda *a, **kw: next(replies, None) or interrupted(),
            ),
        ):
            run = queue.enqueue_run("Write code")
            run_id, token = queue.claim_next()
            with self.assertRaises(queue.LostLease):
                executor.execute_run(run_id, token)
        run.refresh_from_db()
        lead = run.tasks.get(agent__slug="orchestrator")
        self.assertEqual(run.status, Run.Status.FAILED)
        self.assertEqual(lead.status, Task.Status.FAILED)
        self.assertIsNone(lead.prompt_tokens)
        self.assertIsNone(lead.completion_tokens)
        self.assertEqual(lead.known_prompt_tokens, 10)
        self.assertIsNone(run.prompt_tokens)
        self.assertEqual(run.known_prompt_tokens, 23)

    def test_legacy_records_keep_unknown_counts(self):
        run = Run.objects.create(goal="Before accounting", status="done")
        Task.objects.create(
            run=run, agent=Agent.objects.first(), title="Old task", status="done"
        )
        data = RunDetailSerializer(run).data
        for row in (data, data["tasks"][0]):
            self.assertEqual(row["usage_calls"], 0)
            for key in (
                "prompt_tokens",
                "completion_tokens",
                "known_prompt_tokens",
                "known_completion_tokens",
            ):
                self.assertIsNone(row[key])
