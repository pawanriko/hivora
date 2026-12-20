"""Synchronous Phase 1 simulation. No model calls or external actions."""

import re
from typing import NamedTuple

from django.db import transaction
from django.utils import timezone

from .models import Agent, ApprovalItem, Run, Task


class AgentsUnavailable(Exception):
    """A required role is unseeded or disabled. Never silently bypass review."""


class Template(NamedTuple):
    title: str
    instruction: str
    output: str


TEMPLATES = {
    "code-builder": Template(
        "Plan the implementation",
        "Identify the smallest code change and its acceptance test.",
        "Define the input and expected output, add a failing test, then implement the change.",
    ),
    "researcher": Template(
        "Prepare a research brief",
        "Identify claims to verify and the primary sources needed.",
        "Check each claim against a dated primary source. No sources were retrieved.",
    ),
    "ui-designer": Template(
        "Outline the interface",
        "Specify the main user path, interaction states and accessibility checks.",
        "Start with one primary action. Sketch empty, loading and error states, then check keyboard navigation.",
    ),
    "exam-coach": Template(
        "Plan a revision session",
        "Organize short notes and practice for the requested topic.",
        "Write a two-line definition, work through one example, then answer a practice question from memory.",
    ),
    "game-dev": Template(
        "Scope a playable prototype",
        "Outline an Android-first gameplay loop and device test.",
        "Prototype one touch control, a win condition and a restart. Measure frame time on a low-end Android device.",
    ),
    "adlens-analyst": Template(
        "Plan an ad creative analysis",
        "Separate visible creative evidence from performance assumptions.",
        "Compare the hook, offer and call to action. No sales data is available. Performance is inference only.",
    ),
    "code-reviewer": Template(
        "Check implementation evidence",
        "Require a diff and reproducible test results before recommending release.",
        "Release withheld. No diff or test evidence was produced by this simulation.",
    ),
}


def mentions(goal: str, pattern: str) -> bool:
    # Only constant patterns come from this module. The goal is always data.
    return re.search(rf"\b(?:{pattern})\b", goal, re.IGNORECASE) is not None


def route(goal: str) -> list[str]:
    # TODO Phase 3: replace keyword matching with a validated LLM plan.
    # Keep the mandatory reviewer and approval rules outside the model.
    roles = []
    if mentions(goal, r"research|investigate|sources?|citations?|fact[- ]check"):
        roles.append("researcher")
    if mentions(
        goal, r"ui|ux|interface|wireframes?|mockups?|web design|landing page|figma"
    ):
        roles.append("ui-designer")
    if mentions(
        goal, r"exam(?:s|ination)?|bca|pyqs?|revision|syllabus|study|notes|dbms"
    ):
        roles.append("exam-coach")
    if mentions(goal, r"games?|gameplay|gaming|godot|unity|unreal engine"):
        roles.append("game-dev")
    if mentions(goal, r"ad[- ]?lens|ads?|advertis(?:ing|ements?)|ad creatives?|roas"):
        roles.append("adlens-analyst")

    # A language in a study request (e.g. "Python exam") is often the subject.
    code = mentions(
        goal, r"code|coding|implement|debug|bugs?|refactor|backend|frontend"
    )
    tech = mentions(
        goal, r"apis?|django|react|python|javascript|typescript|sql|html|css"
    )
    app = mentions(
        goal, r"apps?|applications?|websites?|landing page|scripts?|program|apis?"
    )
    build = mentions(goal, r"build|create|develop|write|make")
    if (
        code
        or (tech and "exam-coach" not in roles)
        or (app and build and "game-dev" not in roles)
        or (not roles and (app or mentions(goal, "build")))
    ):
        roles.append("code-builder")
    return roles or ["researcher"]


def approval_actions(goal: str) -> list[str]:
    actions = ["Accept the proposed plan"]
    # Ignore negated clauses such as "do not push or deploy". Even a
    # positive match only records a question, never permission to act.
    clauses = re.split(r"[.,;!?\n]|\bbut\b", goal, flags=re.IGNORECASE)
    negation = re.compile(r"\b(?:no|not|never|don['’]t|without|avoid)\b", re.IGNORECASE)
    requests = "\n".join(negation.split(clause, maxsplit=1)[0] for clause in clauses)
    if mentions(requests, r"push(?![ -](?:ups?|notifications?)\b)"):
        actions.append("Push changes to the Git remote")
    if mentions(requests, r"deploy|go live"):
        actions.append("Deploy the project")
    return actions


@transaction.atomic
def create_run(goal: str) -> Run:
    specialists = route(goal)
    plan = [("orchestrator", 1)] + [(slug, 2) for slug in specialists]
    review = bool({"code-builder", "game-dev"}.intersection(specialists))
    if review:
        plan.append(("code-reviewer", 3))

    slugs = [slug for slug, _ in plan]
    agents = Agent.objects.filter(enabled=True).in_bulk(slugs, field_name="slug")
    missing = set(slugs).difference(agents)
    if missing:
        raise AgentsUnavailable("Unavailable agents: " + ", ".join(sorted(missing)))

    team = " + ".join(agents[slug].name for slug in specialists)
    planning = Template(
        "Route the goal",
        "Assign the specialists and schedule any mandatory review.",
        f"{team} → {agents['code-reviewer'].name}" if review else team,
    )
    run = Run.objects.create(goal=goal, status=Run.Status.RUNNING)
    tasks = []
    for order, (slug, wave) in enumerate(plan):
        template = planning if slug == "orchestrator" else TEMPLATES[slug]
        now = timezone.now()
        tasks.append(
            Task(
                run=run,
                agent=agents[slug],
                wave=wave,
                sort_order=order,
                title=template.title,
                instruction=template.instruction,
                output=f"Mock: {template.output}",
                status=Task.Status.DONE,
                started_at=now,
                finished_at=now,
            )
        )
    Task.objects.bulk_create(tasks)
    ApprovalItem.objects.bulk_create(
        [ApprovalItem(run=run, action=action) for action in approval_actions(goal)]
    )

    run.final_result = "\n".join(
        [f"Mock plan for: {goal}", "No external actions were taken."]
        + [f"{task.agent.name}: {task.output}" for task in tasks if task.wave > 1]
    )
    run.status = Run.Status.DONE
    run.finished_at = timezone.now()
    run.save(update_fields=["final_result", "status", "finished_at"])
    return run
