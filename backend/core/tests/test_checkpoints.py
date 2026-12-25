"""Exercise real queue transitions. Only provider traffic and thread startup are mocked."""

import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import override_settings
from rest_framework.test import APITestCase

from core import llm, queue
from core.models import Agent, AuditEntry, Automation, Run, Task
from core.tests import give_saved_key
from core.tests.test_execution import PASSED, REJECTED, SYNTHESIS, plan


def answer(text):
    return llm.ChatResult(text, "groq", 20, prompt_tokens=4, completion_tokens=1)


@override_settings(HIVORA_OWNER_USERNAME="owner")
class CheckpointTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.alice = users.create_user(username="alice")
        give_saved_key(cls.alice)
        cls.bob = users.create_user(username="bob")
        cls.owner = users.create_user(username="owner", is_staff=True)
        Agent.for_user(cls.alice)

    def setUp(self):
        self.client.force_authenticate(self.alice)
        self.enterContext(patch("core.queue.kick_worker"))
        self.kick = self.enterContext(patch("core.views.kick_worker"))
        self.enterContext(patch("core.queue.close_old_connections"))
        self.chat = self.enterContext(patch("core.llm.chat"))

    def start(self, steps, gates=(), **options):
        data = {
            "name": "Notes", "goal": "Draft study notes", "steps": steps,
            "approval_steps": list(gates), **options,
        }
        created = self.client.post("/api/automations/", data)
        self.assertEqual(created.status_code, 201, created.data)
        self.assertEqual(created.data["approval_steps"], list(gates))
        self.automation_url = f"/api/automations/{created.data['id']}/"
        result = self.client.post(self.automation_url + "run/", {})
        self.assertEqual(result.status_code, 201, result.data)
        self.run_id = result.data["id"]
        self.url = f"/api/runs/{self.run_id}/"

    def work(self, *responses):
        self.chat.reset_mock()
        self.chat.side_effect = responses
        queue._work()
        self.assertEqual(self.chat.call_count, len(responses))
        return Run.objects.get(pk=self.run_id)

    def test_gates_require_unique_selected_steps_even_on_partial_edit(self):
        data = {"name": "Daily", "goal": "Research", "steps": ["researcher"]}
        for gates in (["researcher", "researcher"], ["orchestrator"], ["exam-coach"], [1], None):
            with self.subTest(gates=gates):
                result = self.client.post("/api/automations/", {**data, "approval_steps": gates})
                self.assertEqual(result.status_code, 400)
        self.start(["researcher"], ["researcher"])
        self.assertEqual(self.client.patch(self.automation_url, {"steps": []}).status_code, 400)
        self.assertEqual(Automation.objects.get().approval_steps, ["researcher"])
        updated = self.client.patch(self.automation_url, {"steps": [], "approval_steps": []})
        self.assertEqual(updated.status_code, 200)

    def test_pause_releases_worker_and_approve_edit_resumes_only_remaining_steps(self):
        self.start(["researcher", "exam-coach"], ["exam-coach"])
        # A queued run is independent of the saved configuration.
        self.client.delete(self.automation_url)
        run = self.work(answer("First draft"))
        self.assertEqual(run.status, "paused")
        self.assertIsNone(run.finished_at)
        self.assertIsNone(run.worker_token)
        self.assertIsNone(run.lease_expires_at)
        self.assertIsNone(run.active_key)
        detail = self.client.get(self.url).data
        before = detail["tasks"]
        self.assertEqual([t["status"] for t in before], ["done", "done", "pending"])
        self.assertEqual(detail["approvals"][0]["task_id"], before[2]["id"])
        self.assertEqual(self.client.get("/api/runs/?status=paused").data[0]["id"], run.pk)
        self.assertEqual(self.client.delete(self.url).status_code, 409)
        gate_url = f"/api/approvals/{detail['approvals'][0]['id']}/"
        edit = {"instruction": "Give exactly three examples."}
        with self.captureOnCommitCallbacks(execute=True):
            for _ in range(2):
                self.assertEqual(self.client.post(gate_url + "approve/", edit).status_code, 200)
        self.kick.assert_called_once()
        self.assertEqual(self.client.post(gate_url + "reject/", {}).status_code, 409)
        changed = self.client.post(gate_url + "approve/", {"instruction": "Replace."})
        self.assertEqual(changed.status_code, 409)
        self.assertEqual(AuditEntry.objects.filter(event="approval_decided").count(), 1)
        run = self.work(answer("Three examples"), answer("Results"))
        self.assertEqual(run.status, "done")
        self.assertEqual(list(run.tasks.values_list("pk", flat=True)), [t["id"] for t in before])
        self.assertEqual(run.tasks.get(pk=before[1]["id"]).output, "First draft")
        resumed = json.loads(self.chat.call_args_list[0].args[1])
        self.assertEqual(resumed["instruction"], edit["instruction"])
        self.assertEqual(resumed["context"][0]["output"], "First draft")
        self.assertFalse(self.chat.call_args_list[0].kwargs["allow_env_keys"])
        self.assertEqual(run.usage_calls, 3)
        self.assertNotIn(edit["instruction"], str(self.client.get("/api/audit/").data))
        # Fresh reruns need their own approvals, never an inherited decision.
        fresh = self.client.post(self.url + "rerun/", {})
        self.run_id = fresh.data["id"]
        self.assertEqual(self.work(answer("New draft")).status, "paused")

    def test_gates_are_private_and_bad_edit_never_approves(self):
        self.start(["researcher"], ["researcher"])
        run = self.work()
        approval = run.approvals.get()
        gate_url = f"/api/approvals/{approval.id}/"
        for user in (self.bob, self.owner):
            self.client.force_authenticate(user)
            self.assertEqual(self.client.get(self.url).status_code, 404)
            self.assertEqual(self.client.get(self.url + "events/").status_code, 404)
            self.assertEqual(self.client.get(self.url + "export/").status_code, 404)
            self.assertEqual(self.client.post(gate_url + "approve/", {"instruction": "Edit"}).status_code, 404)
            self.assertEqual(self.client.post(gate_url + "reject/", {}).status_code, 404)
        self.client.force_authenticate(None)
        self.assertEqual(self.client.post(gate_url + "approve/", {}).status_code, 403)
        self.client.force_authenticate(self.alice)
        for payload in ({"instruction": ""}, {"instruction": 4}, {"instruction": "x" * 2001},
                        {"instruction": "password=example"}, {"instruction": "edit", "task_id": 3}):
            self.assertEqual(self.client.post(gate_url + "approve/", payload).status_code, 400)
        approval.refresh_from_db()
        self.assertEqual(approval.status, "pending")
        self.assertEqual(self.work().status, "paused")

    def test_multiple_gates_and_terminal_rejection_do_not_replay(self):
        self.start(["researcher", "exam-coach"], ["researcher", "exam-coach"])
        first = self.work().approvals.get()
        self.client.post(f"/api/approvals/{first.pk}/approve/", {})
        paused = self.work(answer("Draft"))
        self.assertEqual(paused.status, "paused")
        second = paused.approvals.get(status="pending")
        self.assertNotEqual(second.task_id, first.task_id)
        reject = f"/api/approvals/{second.pk}/reject/"
        self.assertEqual(self.client.post(reject, {"instruction": "Invalid"}).status_code, 400)
        self.assertEqual(self.client.post(reject, {}).status_code, 200)
        run = self.work()
        self.assertEqual(run.status, "failed")
        self.assertIsNotNone(run.finished_at)
        self.assertIn("rejected", run.final_result)
        self.assertEqual(run.tasks.get(pk=second.task_id).status, "skipped")
        self.assertEqual(self.client.post(self.url + f"tasks/{second.task_id}/retry/", {}).status_code, 409)
        self.assertEqual(run.tasks.get(pk=first.task_id).output, "Draft")

    def test_retry_is_private_preserves_receipts_decisions_and_completed_work(self):
        self.start(["researcher", "exam-coach"], ["exam-coach"], goal="Write and deploy")
        gate = self.work(answer("First draft")).approvals.get()
        self.client.post(f"/api/approvals/{gate.pk}/approve/", {})
        run = self.work(llm.LLMError("Temporary", usage=((2, 1),)))
        failed = run.tasks.get(status="failed")
        self.assertTrue(failed.retryable)
        retry = self.url + f"tasks/{failed.pk}/retry/"
        original = run.tasks.get(agent__slug="researcher")
        self.assertEqual(self.client.post(self.url + f"tasks/{original.pk}/retry/", {}).status_code, 409)
        unrelated = Run.objects.create(user=self.alice, goal="Other", status="failed")
        wrong_run = f"/api/runs/{unrelated.pk}/tasks/{failed.pk}/retry/"
        self.assertEqual(self.client.post(wrong_run, {}).status_code, 404)
        for user in (self.owner, self.bob):
            self.client.force_authenticate(user)
            self.assertEqual(self.client.post(retry, {}).status_code, 404)
            self.assertFalse(self.client.get("/api/audit/").data)
        self.client.force_authenticate(None)
        self.assertEqual(self.client.post(retry, {}).status_code, 403)
        self.client.force_authenticate(self.alice)
        self.assertEqual(self.client.post(retry, {"task_id": original.pk}).status_code, 400)
        queued = self.client.post(retry, {})
        self.assertEqual(queued.status_code, 202, queued.data)
        self.assertEqual(queued.data["id"], run.pk)
        self.assertEqual(queued.data["status"], "queued")
        self.assertEqual(self.client.post(retry, {}).status_code, 409)
        run = self.work(answer("Revised"), answer("Result"))
        self.assertEqual(run.status, "done")
        self.assertEqual(run.usage_calls, 4)
        self.assertEqual((run.prompt_tokens, run.completion_tokens), (14, 4))
        self.assertEqual(run.tasks.get(pk=original.pk).finished_at, original.finished_at)
        self.assertEqual(run.tasks.get(pk=failed.pk).usage_calls, 2)
        self.assertEqual(run.approvals.get(task_id=gate.task_id).status, "approved")
        self.assertEqual(run.approvals.filter(action="Deploy the project").count(), 1)
        self.assertEqual(self.client.post(retry, {}).status_code, 409)
        self.assertEqual(AuditEntry.objects.filter(user=self.alice, event="task_retried").count(), 1)

    def test_retry_synthesis_only_does_not_repeat_plan_or_specialists(self):
        self.start(["researcher"])
        run = self.work(answer("Source"), llm.LLMError("Temporary", usage=((None, None),)))
        lead = run.tasks.get(status="failed")
        self.assertEqual(lead.agent.slug, "orchestrator")
        result = self.client.post(self.url + f"tasks/{lead.pk}/retry/", {})
        self.assertEqual(result.status_code, 202)
        run = self.work(answer("Final result"))
        self.assertEqual(run.status, "done")
        self.assertEqual(run.tasks.count(), 2)
        self.assertIn("Final result", run.final_result)
        self.assertIsNone(run.prompt_tokens)
        self.assertEqual(run.known_prompt_tokens, 8)

    def test_reviewer_retry_never_replays_completed_builder(self):
        self.start(["code-builder"])
        failed = self.work(answer("Draft"), REJECTED, answer("Revision"), REJECTED)
        reviewer = failed.tasks.get(status="failed")
        self.assertEqual(reviewer.agent.slug, "code-reviewer")
        self.assertEqual(self.client.post(self.url + f"tasks/{reviewer.pk}/retry/", {}).status_code, 202)
        run = self.work(PASSED, SYNTHESIS)
        self.assertEqual(run.status, "done")
        self.assertEqual(run.tasks.get(agent__slug="code-builder").usage_calls, 2)

    def test_retry_never_resets_cap_after_costly_failure(self):
        self.start(["researcher"], token_limit=6)
        run = self.work(llm.LLMError("Temporary", usage=((2, 0),)))
        task = run.tasks.get(status="failed")
        retry = self.url + f"tasks/{task.pk}/retry/"
        self.assertEqual(self.client.post(retry, {}).status_code, 202)
        run = self.work(answer("This reaches the limit"))
        self.assertEqual(run.status, "failed")
        self.assertIn("Token limit", run.final_result)
        self.assertEqual(run.prompt_tokens + run.completion_tokens, 7)
        self.assertFalse(run.tasks.get(pk=task.pk).retryable)
        self.assertEqual(self.client.post(retry, {}).status_code, 409)

    def test_multiple_failed_parallel_tasks_retry_one_at_a_time(self):
        queued = self.client.post("/api/runs/", {"goal": "Study notes"})
        self.run_id = queued.data["id"]
        run = self.work(plan(("researcher", 2), ("exam-coach", 2)),
                        llm.LLMError("First"), llm.LLMError("Second"))
        tasks = list(run.tasks.filter(status=Task.Status.FAILED))
        self.assertEqual(len(tasks), 2)
        for task in tasks:
            url = f"/api/runs/{run.pk}/tasks/{task.pk}/retry/"
            self.assertEqual(self.client.post(url, {}).status_code, 202)
            if task == tasks[0]:
                self.assertEqual(self.work(answer("First result")).status, "failed")
            else:
                self.assertEqual(self.work(answer("Second result"), SYNTHESIS).status, "done")
            self.assertEqual(json.loads(self.chat.call_args_list[0].args[1])["context"], [])
