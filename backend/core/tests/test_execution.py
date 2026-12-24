"""Real ORM, queue, planner and executor. Only provider traffic is simulated."""

import json
from datetime import timedelta
from io import StringIO
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from core import executor, llm, queue
from core.models import Agent, Run, Task
from core.routing import route


def reply(text):
    return llm.ChatResult(text, "groq", 12)


def plan(*roles):
    return reply(
        json.dumps(
            {
                "tasks": [
                    {
                        "agent_slug": slug,
                        "title": "Assignment for " + slug,
                        "instruction": "Complete the " + slug + " assignment.",
                        "wave": wave,
                    }
                    for slug, wave in (("orchestrator", 1), *roles)
                ]
            }
        )
    )


CODE_PLAN = plan(("code-builder", 2))
PASSED = reply("Reviewed proposed change.\nVERDICT PASS")
REJECTED = reply("Missing test.\nVERDICT FAIL: Cover empty input")
SYNTHESIS = reply(
    json.dumps(
        {
            "summary": "Added validation for an empty request.",
            "findings": ["Verify the migration locally."],
            "approvals": [],
        }
    )
)


class RoutingTests(SimpleTestCase):
    def test_keywords_preserve_specialist_roles(self):
        for goal, expected in (
            ("Build a Django REST API", {"code-builder"}),
            ("Create an Android game", {"game-dev"}),
            ("Analyze AdLens ad creatives", {"adlens-analyst"}),
            ("Design a UI mockup", {"ui-designer"}),
            ("Research free hosting options and cite sources", {"researcher"}),
            ("Build a BCA exam app", {"exam-coach", "code-builder"}),
        ):
            with self.subTest(goal=goal):
                self.assertTrue(expected.issubset(route(goal)))

    def test_python_revision_does_not_trigger_implementation(self):
        roles = route("Prepare BCA exam notes and PYQs for DBMS and Python")
        self.assertIn("exam-coach", roles)
        self.assertNotIn("code-builder", roles)

    def test_substrings_do_not_trigger_unrelated_agents(self):
        self.assertEqual(
            route("Research an example of a quick reaction"), ["researcher"]
        )

    def test_only_a_final_unambiguous_verdict_can_pass(self):
        self.assertTrue(executor.review_passed(PASSED.text))
        for output in (
            REJECTED.text,
            "Looks fine",
            "No VERDICT PASS",
            "VERDICT PASS\nbut wait",
            "VERDICT FAIL: unsafe\nVERDICT PASS",
        ):
            with self.subTest(output=output):
                self.assertFalse(executor.review_passed(output))


@override_settings(HIVORA_OWNER_USERNAME="owner")
class WorkerTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_agents", stdout=StringIO())

    def setUp(self):
        self.client.force_login(
            get_user_model().objects.create_user(username="owner", is_staff=True)
        )
        self.enterContext(patch("core.queue.kick_worker"))
        self.enterContext(patch("core.views.kick_worker"))
        self.chat = self.enterContext(patch("core.llm.chat"))

    def execute(self, goal, replies):
        self.chat.side_effect = replies
        run = queue.enqueue_run(goal)
        run_id, token = queue.claim_next()
        self.assertEqual(run_id, run.pk)
        executor.execute_run(run_id, token)
        run.refresh_from_db()
        self.assertIsNone(run.active_key)
        self.assertIsNotNone(run.finished_at)
        return run

    def test_real_api_queue_to_completed_detail_and_approval(self):
        self.chat.side_effect = [
            CODE_PLAN,
            reply("Validation added."),
            PASSED,
            SYNTHESIS,
        ]
        response = self.client.post(
            "/api/runs/",
            {"goal": "Build a Django API"},
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["status"], "queued")
        run_id, token = queue.claim_next()
        self.assertEqual(response.json()["id"], run_id)
        url = f"/api/runs/{run_id}/"
        running = self.client.get(url).json()
        self.assertEqual(running["status"], "running")
        self.assertNotIn("worker_token", running)
        executor.execute_run(run_id, token)
        data = self.client.get(url).json()
        self.assertEqual(data["status"], "done")
        self.assertIn("Added validation", data["final_result"])
        self.assertIn("Verify the migration", data["final_result"])
        self.assertEqual(
            [(t["agent"]["slug"], t["wave"]) for t in data["tasks"]],
            [("orchestrator", 1), ("code-builder", 2), ("code-reviewer", 3)],
        )
        for task in data["tasks"]:
            self.assertEqual(task["status"], "done")
            self.assertTrue(task["output"].strip())
            self.assertNotIn("system_prompt", task["agent"])
        run = Run.objects.get(pk=run_id)
        for task in run.tasks.all():
            self.assertLessEqual(run.created_at, task.started_at)
            self.assertLessEqual(task.started_at, task.finished_at)
            self.assertLessEqual(task.finished_at, run.finished_at)
        item = data["approvals"][0]
        self.assertEqual(item["status"], "pending")
        self.assertEqual(
            self.client.post(
                f"/api/approvals/{item['id']}/approve/",
                {},
                content_type="application/json",
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.get(url).json()["approvals"][0]["status"], "approved"
        )
        self.assertEqual(self.chat.call_count, 4)

    def test_same_wave_overlaps_then_next_wave_receives_both_outputs(self):
        # A barrier fails deterministically if specialists are invoked serially.
        rendezvous = Barrier(2, timeout=5)
        prompts = dict(Agent.objects.values_list("slug", "system_prompt"))
        calls = []

        def respond(system, user, model_hint=None, credentials=None, **kwargs):
            role = next(slug for slug, prompt in prompts.items() if prompt in system)
            calls.append(role)
            if role == "orchestrator":
                if len(calls) == 1:
                    return plan(
                        ("researcher", 2), ("ui-designer", 2), ("code-builder", 3)
                    )
                return SYNTHESIS
            if role in ("researcher", "ui-designer"):
                rendezvous.wait()
                return reply("evidence-" + role)
            if role == "code-builder":
                self.assertIn("evidence-researcher", user)
                self.assertIn("evidence-ui-designer", user)
                return reply("implementation-v1")
            self.assertIn("implementation-v1", user)
            return PASSED

        run = self.execute("Research and build a React UI", respond)
        self.assertEqual(run.status, "done")
        self.assertCountEqual(calls[1:3], ["researcher", "ui-designer"])
        self.assertEqual(calls[3:], ["code-builder", "code-reviewer", "orchestrator"])

    def test_retry_includes_feedback_then_rechecks_revised_output(self):
        run = self.execute(
            "Write code",
            [
                CODE_PLAN,
                reply("first-draft"),
                REJECTED,
                reply("second-draft"),
                PASSED,
                SYNTHESIS,
            ],
        )
        self.assertEqual(run.status, "done")
        self.assertEqual(self.chat.call_count, 6)
        requests = self.chat.call_args_list
        self.assertIn("first-draft", str(requests[3]))
        self.assertIn("Cover empty input", str(requests[3]))
        self.assertIn("second-draft", str(requests[4]))
        self.assertEqual(run.tasks.count(), 3)
        self.assertIn("second-draft", run.tasks.get(agent__slug="code-builder").output)
        self.assertEqual(run.tasks.get(agent__slug="code-reviewer").status, "done")

    def test_second_failure_stops_without_synthesis_or_more_retries(self):
        run = self.execute(
            "Write code and deploy",
            [
                CODE_PLAN,
                reply("first-draft"),
                REJECTED,
                reply("second-draft"),
                REJECTED,
            ],
        )
        self.assertEqual(self.chat.call_count, 5)
        self.assertEqual(run.status, "failed")
        self.assertEqual(run.tasks.get(agent__slug="code-reviewer").status, "failed")
        self.assertTrue(run.final_result.strip())
        self.assertTrue(
            run.approvals.filter(action__icontains="deploy", status="pending").exists()
        )
        self.assertFalse(run.tasks.filter(status__in=["pending", "working"]).exists())

    def test_planner_outage_still_routes_exam_to_coach(self):
        with self.assertLogs("core.planning", level="WARNING"):
            run = self.execute(
                "Prepare BCA exam notes",
                [
                    llm.LLMError("Planner unavailable"),
                    reply("Study ER diagrams."),
                    SYNTHESIS,
                ],
            )
        self.assertEqual(run.status, "done")
        self.assertEqual(
            list(run.tasks.values_list("agent__slug", flat=True)),
            ["orchestrator", "exam-coach"],
        )
        self.assertIn(
            "Study ER diagrams.", run.tasks.get(agent__slug="exam-coach").output
        )

    def test_release_actions_remain_distinct_pending_decisions(self):
        run = self.execute(
            "Write code, push and deploy",
            [
                CODE_PLAN,
                reply("Validation added."),
                PASSED,
                reply(
                    json.dumps(
                        {
                            "summary": "Ready for review.",
                            "findings": [],
                            "approvals": [
                                "Publish results.",
                                "Post results.",
                                "Spend money.",
                                "Arbitrary unrelated request",
                            ],
                        }
                    )
                ),
            ],
        )
        self.assertEqual(run.status, "done")
        actions = list(run.approvals.values_list("action", flat=True))
        self.assertEqual(len(actions), 5)
        self.assertEqual(sum("post" in a.lower() for a in actions), 1)
        self.assertEqual(sum("spend" in a.lower() for a in actions), 1)
        self.assertNotIn("Arbitrary unrelated request", actions)
        self.assertTrue(
            any("push" in a.lower() and "deploy" not in a.lower() for a in actions)
        )
        self.assertTrue(
            any("deploy" in a.lower() and "push" not in a.lower() for a in actions)
        )
        self.assertFalse(run.approvals.exclude(status="pending").exists())

    def test_unstructured_summary_falls_back_to_specialist_evidence(self):
        run = self.execute(
            "Prepare BCA exam notes",
            [
                plan(("exam-coach", 2)),
                reply("Database constraints and keys."),
                reply("Study notes ready."),
            ],
        )
        self.assertEqual(run.status, "done")
        self.assertIn("Study notes ready.", run.final_result)
        self.assertIn("Database constraints and keys.", run.final_result)

    def test_provider_failure_is_sanitized_and_worker_advances_queue(self):
        first = queue.enqueue_run("Build a Django API")
        second = queue.enqueue_run("Prepare BCA notes")
        self.chat.side_effect = [
            CODE_PLAN,
            llm.LLMError("private-provider-response"),
            plan(("exam-coach", 2)),
            reply("Review DBMS."),
            SYNTHESIS,
        ]
        # Run the actual queue loop on the TestCase connection.
        with (
            patch("core.queue.close_old_connections"),
            self.assertLogs("core.queue", level="ERROR") as logs,
        ):
            queue._work()
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual(first.status, "failed")
        self.assertIsNone(first.active_key)
        self.assertIsNotNone(first.finished_at)
        self.assertEqual(first.tasks.get(agent__slug="code-builder").status, "failed")
        self.assertEqual(first.tasks.get(agent__slug="code-reviewer").status, "skipped")
        self.assertNotIn("private-provider-response", first.final_result)
        self.assertNotIn("private-provider-response", str(logs.output))
        self.assertEqual(second.status, "done")
        self.assertIsNone(queue.claim_next())

    def test_final_write_failure_rolls_back_approvals_and_status_together(self):
        run = queue.enqueue_run("Write code")
        claim = queue.claim_next()
        self.chat.side_effect = [CODE_PLAN, reply("Draft"), PASSED, SYNTHESIS]
        with (
            patch.object(Run, "save", side_effect=RuntimeError),
            self.assertRaises(RuntimeError),
        ):
            executor.execute_run(*claim)
        run.refresh_from_db()
        self.assertFalse(run.approvals.exists())
        self.assertEqual(run.status, "running")
        self.assertEqual(run.final_result, "")

    def test_oldest_claim_and_database_guard_keep_other_runs_queued(self):
        first = queue.enqueue_run("First")
        second = queue.enqueue_run("Second")
        run_id, token = queue.claim_next()
        self.assertEqual(run_id, first.pk)
        self.assertIsNone(queue.claim_next())
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual(first.status, "running")
        self.assertEqual(second.status, "queued")
        self.assertIsNotNone(first.active_key)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Run.objects.filter(pk=second.pk).update(
                active_key=first.active_key, status="running"
            )
        with self.assertRaises(queue.LostLease), queue.owned_run(run_id, uuid4()):
            self.fail("A foreign token was accepted")
        with queue.owned_run(run_id, token) as owned:
            self.assertEqual(owned.pk, run_id)

    def test_expired_worker_cannot_commit_after_next_claim(self):
        first = queue.enqueue_run("First")
        second = queue.enqueue_run("Second")
        run_id, token = queue.claim_next()
        task = Task.objects.create(
            run=first, agent=Agent.objects.get(slug="orchestrator"), status="working"
        )
        Run.objects.filter(pk=run_id).update(
            lease_expires_at=timezone.now() - timedelta(seconds=1)
        )
        next_id, _ = queue.claim_next()
        self.assertEqual(next_id, second.pk)
        first.refresh_from_db()
        task.refresh_from_db()
        self.assertEqual(first.status, "failed")
        self.assertIsNone(first.active_key)
        self.assertIsNotNone(first.finished_at)
        self.assertEqual(task.status, "failed")
        with self.assertRaises(queue.LostLease), queue.owned_run(run_id, token):
            self.fail("An expired worker regained ownership")

    def test_custom_specialist_is_available_to_planner_and_executes_with_saved_prompt(
        self,
    ):
        agent = Agent.objects.create(
            slug="fact-editor",
            name="Fact editor",
            role="Proofreading",
            system_prompt="Flag unverified statements and duplicate words.",
        )
        run = self.execute(
            "Proofread the briefing",
            [
                plan((agent.slug, 2)),
                reply("Remove the repeated word."),
                SYNTHESIS,
            ],
        )
        self.assertEqual(run.status, "done")
        self.assertIn(agent.slug, self.chat.call_args_list[0].args[1])
        self.assertIn(agent.system_prompt, self.chat.call_args_list[1].args[0])
        self.assertIn("Remove the repeated word.", run.tasks.get(agent=agent).output)
