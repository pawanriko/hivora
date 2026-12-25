"""Built-in crews are public definitions, never snapshots of another account."""

from dataclasses import asdict, dataclass
from datetime import time as dt_time
from uuid import UUID

from django.db import transaction
from rest_framework import status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from .audit import record_automation
from .models import Agent, Automation
from .queue import next_run_time
from .serializers import AutomationSerializer


@dataclass(frozen=True)
class Crew:
    name: str
    description: str
    goal: str
    steps: tuple[str, ...]
    trigger: str = "manual"
    run_time: str | None = None

    def unavailable(self, enabled):
        return sorted({"orchestrator", *self.steps} - enabled)


# Concrete examples can run unchanged. Users can replace the subject or
# example after cloning, without changing any other copy.
CREWS = {
    "blog-writer": Crew(
        "Blog writer crew",
        "Turn a topic into a short article with examples and a reader takeaway.",
        "Write a 300-word blog post for new developers on how to read a stack trace. "
        "The Researcher should draft a practical walkthrough with one Python example. "
        "The Exam Coach should add a common mistake and a quick exercise. "
        "Return a single article with a headline, subheadings and a clear takeaway.",
        ("researcher", "exam-coach"),
    ),
    "research": Crew(
        "Research crew",
        "Compare options, check the evidence and flag gaps before deciding.",
        "Compare SQLite and PostgreSQL for a small Django app with concurrent writes. "
        "The Researcher should compare limitations and cite verifiable documentation. "
        "The Code Reviewer should challenge unsupported claims. Return a short "
        "decision memo with a recommendation, tradeoffs and remaining questions.",
        ("researcher", "code-reviewer"),
    ),
    "code-review": Crew(
        "Code review crew",
        "Review a snippet, propose a fix and check it against edge cases.",
        "Review this Python function for a shopping cart. It should return zero for "
        "an empty cart and sum every price without rounding intermediate values.\n"
        "def total(prices):\n    return sum(prices) / len(prices)\n\n"
        "The Code Builder should explain the defect, propose a minimal fix and "
        "write regression tests. The Code Reviewer should check the fix and test cases.",
        ("code-builder", "code-reviewer"),
    ),
    "social-media": Crew(
        "Social media crew",
        "Draft two campaign variants, a visual brief and a measurable test.",
        "Draft two LinkedIn posts for a free Saturday study group for beginners "
        "learning Python. The AdLens Analyst should write two distinct hooks, "
        "a shared call to action and a test using sign-ups as the metric. "
        "The UI Designer should supply an accessible visual brief with alt text. "
        "Return the two posts and the brief as drafts only.",
        ("adlens-analyst", "ui-designer"),
    ),
    "study-notes": Crew(
        "Study notes crew",
        "Build revision notes with a worked example and a self-check quiz.",
        "Prepare one page of beginner revision notes on SQL joins. The Researcher "
        "should compare inner and left joins with small tables. The Exam Coach "
        "should create a worked query and three recall questions with answers. "
        "Include a common mistake and a five-minute revision checklist.",
        ("researcher", "exam-coach"),
    ),
    "daily-website-builder": Crew(
        "Daily Website Builder",
        "Har din Kai Builder ek fresh website banata hai — powered by Kai AI. "
        "No provider key needed.",
        "Analyze the topic and example sites described here, then build a "
        "fresh, complete single-file HTML website on that theme with real "
        "content and working interactive elements. Topic: a small chai "
        "cafe in Delhi with a menu, prices and a table-booking form. "
        "Example sites to take inspiration from (style only, do not copy): "
        "describe your own examples here after cloning. Make each day's "
        "version feel new: vary the layout, colors and headline.",
        ("kai-builder",),
        trigger="daily",
        run_time="09:00",
    ),
}


def _enabled(user):
    return set(Agent.for_user(user).filter(enabled=True).values_list("slug", flat=True))


class CrewList(APIView):
    def get(self, request):
        enabled = _enabled(request.user)
        return Response([
            {"slug": slug, **asdict(crew), "unavailable": crew.unavailable(enabled)}
            for slug, crew in CREWS.items()
        ])


class CloneCrew(APIView):
    @transaction.atomic
    def post(self, request, slug):
        crew = CREWS.get(slug)
        if crew is None:
            raise NotFound("Unknown crew template.")
        if not isinstance(request.data, dict) or request.data.keys() - {"idempotency_key"}:
            raise ValidationError({"detail": "Send {} or an idempotency key."})
        key = None
        if "idempotency_key" in request.data:
            try:
                identifier = UUID(request.data["idempotency_key"])
            except (ValueError, TypeError, AttributeError):
                raise ValidationError({"detail": "Use a UUID for the idempotency key."}) from None
            # Colons keep crew retries separate from chat-created automations.
            key = f"crew:{slug}:{identifier.hex}"

        if missing := crew.unavailable(_enabled(request.user)):
            return Response(
                {"detail": "Unavailable agents: " + ", ".join(missing)},
                status=status.HTTP_409_CONFLICT,
            )
        defaults = {
            "name": crew.name,
            "goal": crew.goal,
            "steps": list(crew.steps),
            "trigger": crew.trigger,
            "run_time": dt_time.fromisoformat(crew.run_time) if crew.run_time else None,
        }
        if key is None:
            automation = Automation.objects.create(user=request.user, **defaults)
            created = True
        else:
            automation, created = Automation.objects.get_or_create(
                user=request.user, idempotency_key=key, defaults=defaults
            )
        if created:
            automation.next_run_at = next_run_time(automation)
            automation.save(update_fields=["next_run_at"])
            record_automation(automation, action="created")
        return Response(
            AutomationSerializer(automation).data,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )
