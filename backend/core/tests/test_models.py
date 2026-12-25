from io import StringIO

from django.contrib import admin
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import TestCase

from core.models import Agent, ApprovalItem, Run, Task


class ModelTests(TestCase):
    def test_defaults_and_relationships(self):
        agent = Agent.objects.create(name="Helper", slug="helper")
        run = Run.objects.create(goal="Summarize the notes")
        task = Task.objects.create(
            run=run, agent=agent, title="Summarize", instruction=run.goal
        )
        item = ApprovalItem.objects.create(run=run, action="Publish the summary")

        self.assertEqual(agent.model, "groq")
        self.assertTrue(agent.enabled)
        self.assertEqual(run.status, "queued")
        self.assertIsNone(run.finished_at)
        self.assertEqual(run.tasks.get(), task)
        self.assertEqual(task.status, "pending")
        self.assertIsNone(task.started_at)
        self.assertIsNone(task.finished_at)
        self.assertEqual(run.approvals.get(), item)
        self.assertEqual(item.status, "pending")
        self.assertLessEqual(run.created_at, item.created_at)

    def test_slug_uniqueness_is_enforced_by_database(self):
        Agent.objects.create(name="First", slug="same")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Agent.objects.create(name="Second", slug="same")

    def test_invalid_statuses_are_rejected_during_model_validation(self):
        for model in (Run, Task, ApprovalItem):
            with self.subTest(model=model.__name__):
                with self.assertRaises(ValidationError) as error:
                    model(status="unknown").full_clean()
                self.assertIn("status", error.exception.message_dict)

    def test_all_models_registered_with_admin(self):
        for model in (Agent, Run, Task, ApprovalItem):
            with self.subTest(model=model.__name__):
                self.assertTrue(admin.site.is_registered(model))


class SeedAgentsTests(TestCase):
    def test_seed_creates_nine_distinct_prompts_with_standing_rules(self):
        call_command("seed_agents", stdout=StringIO())
        prompts = dict(Agent.objects.values_list("slug", "system_prompt"))
        self.assertEqual(
            set(prompts),
            {
                "orchestrator",
                "code-builder",
                "code-reviewer",
                "researcher",
                "ui-designer",
                "exam-coach",
                "game-dev",
                "adlens-analyst",
                "kai-builder",
            },
        )
        self.assertEqual(len(set(prompts.values())), 9)
        for slug, prompt in prompts.items():
            with self.subTest(slug=slug):
                self.assertIn(len(prompt.split()), range(150, 251))
                normalized = " ".join(prompt.lower().split())
                self.assertIn("free-tier only", normalized)
                self.assertIn("no push or deploy without approval", normalized)
                self.assertIn("short, blunt answers", normalized)

    def test_reseeding_preserves_ids_and_disabled_state(self):
        call_command("seed_agents", stdout=StringIO())
        ids = dict(Agent.objects.values_list("slug", "pk"))
        Agent.objects.filter(slug="researcher").update(enabled=False)
        call_command("seed_agents", stdout=StringIO())
        self.assertEqual(dict(Agent.objects.values_list("slug", "pk")), ids)
        self.assertFalse(Agent.objects.get(slug="researcher").enabled)
