import json
from unittest.mock import patch

from django.test import SimpleTestCase

from core.agents import AGENTS
from core.llm import ChatResult, LLMError
from core.models import Agent
from core.planning import PlanningError, plan


def task(slug, wave):
    return {
        "agent_slug": slug,
        "wave": wave,
        "title": f"Task for {slug}",
        "instruction": "Address the goal within your role.",
    }


def reply(text):
    return ChatResult(text, "groq", 42)


def response(*tasks):
    return reply(json.dumps({"tasks": tasks}))


BOSS = task("orchestrator", 1)
BUILD = task("code-builder", 2)
REVIEW = task("code-reviewer", 3)
RESEARCH = task("researcher", 2)


class PlannerTests(SimpleTestCase):
    def setUp(self):
        self.roster = {a["slug"]: Agent(**a) for a in AGENTS}
        self.chat = self.enterContext(patch("core.llm.chat"))

    def test_model_assigns_parallel_specialists_and_followup(self):
        self.chat.return_value = response(
            BOSS,
            RESEARCH,
            task("ui-designer", 2),
            task("code-builder", 3),
            task("code-reviewer", 4),
        )
        tasks = plan("Design and build an app", self.roster.values())
        self.chat.assert_called_once()
        self.assertEqual([t.wave for t in tasks], [1, 2, 2, 3, 4])
        self.assertEqual(tasks[1].title, RESEARCH["title"])
        self.assertEqual(tasks[-1].agent_slug, "code-reviewer")
        self.assertIn(
            self.roster["orchestrator"].system_prompt, self.chat.call_args.args[0]
        )
        self.assertNotIn(
            self.roster["researcher"].system_prompt, self.chat.call_args.args[1]
        )

    def test_absent_review_is_inserted_for_code_or_game(self):
        for goal, slug in (
            ("Write code", "code-builder"),
            ("Build a game", "game-dev"),
        ):
            with self.subTest(slug=slug):
                self.chat.return_value = response(BOSS, task(slug, 2))
                tasks = plan(goal, self.roster)
                self.assertEqual(
                    [(t.agent_slug, t.wave) for t in tasks],
                    [("orchestrator", 1), (slug, 2), ("code-reviewer", 3)],
                )
        self.assertEqual(self.chat.call_count, 2)

    def test_repair_replaces_invalid_json_without_sending_goal_as_system_text(self):
        self.chat.side_effect = [reply("broken"), response(BOSS, task("exam-coach", 2))]
        tasks = plan("Exam notes about memory addresses", self.roster)
        self.assertEqual(self.chat.call_count, 2)
        self.assertEqual(tasks[1].title, "Task for exam-coach")
        system, user = self.chat.call_args.args
        self.assertNotIn("memory addresses", system)
        self.assertEqual(json.loads(user)["previous_response"], "broken")
        self.assertTrue(json.loads(user)["repair"])

    def test_invalid_structures_require_repair(self):
        self.roster["ui-designer"].enabled = False
        for malformed in (
            reply("[]"),
            reply('{"tasks":[],"tasks":[]}'),
            reply("[" * 4000),
            response(BOSS),
            response(BOSS, task("unknown", 2)),
            response(BOSS, task("ui-designer", 2)),
            response(BOSS, RESEARCH, RESEARCH),
            response(BOSS, task("code-reviewer", 2)),
            response(RESEARCH, BOSS),
            response(BOSS, RESEARCH, task("exam-coach", 4)),
            response(BOSS, RESEARCH, task("code-reviewer", 2)),
            response(BOSS, RESEARCH, task("code-reviewer", 3), task("game-dev", 4)),
            response(BOSS, RESEARCH, *[RESEARCH] * 7),
            response(BOSS, RESEARCH | {"extra": True}),
            response(BOSS, RESEARCH | {"title": "a" * 201}),
            response(BOSS, RESEARCH | {"title": "   "}),
            response(BOSS, RESEARCH | {"instruction": "bad\x00text"}),
            response(BOSS, RESEARCH | {"instruction": "\ud800"}),
            response(BOSS, RESEARCH | {"instruction": "x" * 2001}),
            response(BOSS, RESEARCH | {"agent_slug": ["researcher"]}),
            response(BOSS | {"wave": True}, RESEARCH),
            response(BOSS, task("researcher", 2.0)),
        ):
            with self.subTest(first_response=malformed.text[:80]):
                self.chat.reset_mock()
                self.chat.side_effect = [malformed, response(BOSS, RESEARCH)]
                tasks = plan("Research", self.roster)
                self.assertEqual(self.chat.call_count, 2)
                self.assertEqual(tasks[-1].title, RESEARCH["title"])
                self.assertNotIn(
                    "ui-designer",
                    json.loads(self.chat.call_args.args[1])["enabled_agents"],
                )

    def test_eight_tasks_are_allowed_but_cannot_displace_mandatory_review(self):
        work = [
            task(slug, 2)
            for slug in self.roster
            if slug not in ("orchestrator", "code-reviewer")
        ][:6]
        self.roster["other"] = Agent(slug="other", role="Extra specialist")
        self.chat.side_effect = [
            response(BOSS, *work, task("other", 2)),
            response(BOSS, *work, REVIEW),
        ]
        tasks = plan("Write code", self.roster)
        self.assertEqual(self.chat.call_count, 2)
        self.assertEqual(len(tasks), 8)
        self.assertEqual(tasks[-1].agent_slug, "code-reviewer")

    def test_two_invalid_plans_trigger_private_logged_fallback(self):
        self.chat.side_effect = [
            response(BOSS, RESEARCH),
            reply("private invalid output"),
        ]
        with self.assertLogs("core.planning", "WARNING") as logs:
            tasks = plan("Write code for private project", self.roster)
        self.assertEqual(self.chat.call_count, 2)
        self.assertEqual(
            [t.agent_slug for t in tasks],
            ["orchestrator", "code-builder", "code-reviewer"],
        )
        self.assertIn("deterministic", logs.output[0])
        self.assertNotIn("private", logs.output[0])

    def test_unavailable_provider_falls_back_without_an_extra_chat(self):
        self.chat.side_effect = LLMError("provider details")
        with self.assertLogs("core.planning", "WARNING") as logs:
            tasks = plan("Study BCA exam notes", self.roster)
        self.chat.assert_called_once()
        self.assertEqual([t.agent_slug for t in tasks], ["orchestrator", "exam-coach"])
        self.assertNotIn("provider details", logs.output[0])

    def test_missing_mandatory_roles_fail_closed(self):
        for slug in ("orchestrator", "code-builder", "code-reviewer"):
            with self.subTest(slug=slug), self.assertRaises(PlanningError):
                plan(
                    "Write Django code",
                    {k: v for k, v in self.roster.items() if k != slug},
                )
        self.chat.assert_not_called()

    def test_fallback_cannot_assign_disabled_specialist(self):
        self.roster["exam-coach"].enabled = False
        self.chat.side_effect = LLMError("provider unavailable")
        with (
            self.assertLogs("core.planning", "WARNING"),
            self.assertRaises(PlanningError),
        ):
            plan("BCA exam revision", self.roster)
