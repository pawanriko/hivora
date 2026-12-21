"""Regression cases found during the independent Phase 3 review."""

import json
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings

from core import executor, llm, queue
from core.models import Agent, Run


def response(text):
    return llm.ChatResult(text, "groq", 1)


@override_settings(HIVORA_OWNER_USERNAME="owner")
class ReviewRegressionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_agents", stdout=StringIO())

    def setUp(self):
        self.client.force_login(
            get_user_model().objects.create_user(username="owner", is_staff=True)
        )
        self.enterContext(patch("core.queue.kick_worker"))
        self.chat = self.enterContext(patch("core.llm.chat"))

    @patch.dict("os.environ", {"GROQ_API_KEY": "review-secret-value"})
    def test_goal_with_configured_secret_is_rejected_before_storage(self):
        result = self.client.post(
            "/api/runs/",
            {"goal": "Use review-secret-value"},
            content_type="application/json",
        )
        self.assertEqual(result.status_code, 400)
        self.assertNotIn("review-secret-value", result.content.decode())
        self.assertFalse(Run.objects.exists())

    def test_disabled_required_builder_is_rejected_before_enqueue(self):
        Agent.objects.filter(slug="code-builder").update(enabled=False)
        result = self.client.post(
            "/api/runs/", {"goal": "Write code"}, content_type="application/json"
        )
        self.assertEqual(result.status_code, 503)
        self.assertFalse(Run.objects.exists())

    def test_verdict_without_findings_cannot_pass(self):
        self.assertFalse(executor.review_passed("VERDICT PASS"))
        self.assertFalse(executor.review_passed("  \nVERDICT PASS"))

    def test_optional_reviewer_gets_one_revision_even_without_builder(self):
        def plan():
            return response(
                json.dumps(
                    {
                        "tasks": [
                            {
                                "agent_slug": slug,
                                "title": slug,
                                "instruction": "Complete the assignment",
                                "wave": wave,
                            }
                            for slug, wave in (
                                ("orchestrator", 1),
                                ("researcher", 2),
                                ("code-reviewer", 3),
                            )
                        ]
                    }
                )
            )

        self.chat.side_effect = [
            plan(),
            response("First research"),
            response("Missing source.\nVERDICT FAIL: Cite source"),
            response("Revised research with sources"),
            response("Sources checked.\nVERDICT PASS"),
            response(
                '{"summary":"Research complete","findings":["Sources checked"],"approvals":[]}'
            ),
        ]
        run = queue.enqueue_run("Research the topic")
        executor.execute_run(*queue.claim_next())
        run.refresh_from_db()
        self.assertEqual(run.status, "done")
        self.assertEqual(self.chat.call_count, 6)
        self.assertIn("Cite source", str(self.chat.call_args_list[3]))
        self.assertIn(
            "Revised research", run.tasks.get(agent__slug="researcher").output
        )

    def test_provider_failure_preserves_requested_actions_without_approving_them(self):
        run = queue.enqueue_run("Write code and deploy")
        self.chat.side_effect = llm.LLMError("Provider unavailable")
        with (
            patch("core.queue.close_old_connections"),
            self.assertLogs("core.queue", level="ERROR"),
        ):
            queue._work()
        run.refresh_from_db()
        self.assertEqual(run.status, "failed")
        self.assertEqual(
            list(run.approvals.values_list("action", flat=True)), ["Deploy the project"]
        )
        self.assertEqual(run.approvals.get().status, "pending")
        self.assertNotIn("Provider unavailable", run.final_result)
