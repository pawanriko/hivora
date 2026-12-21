"""Deterministic fallback routing and non-executable approval categories."""

import re


def mentions(goal: str, pattern: str) -> bool:
    # Only constant patterns come from this module. The goal is always data.
    return re.search(rf"\b(?:{pattern})\b", goal, re.IGNORECASE) is not None


def route(goal: str) -> list[str]:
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
        goal,
        r"apps?|applications?|websites?|landing page|scripts?|programs?|tools?|apis?",
    )
    build = mentions(goal, r"build|create|develop|write|make")
    maintain = mentions(goal, r"fix|patch|repair|update|modify|implement|test")
    if (
        code
        or (tech and "exam-coach" not in roles)
        or (app and build and "game-dev" not in roles)
        or (
            tech
            and build
            and mentions(goal, r"build|create|develop")
            and "game-dev" not in roles
        )
        or (
            maintain
            and (app or tech or "ui-designer" in roles)
            and "game-dev" not in roles
        )
        or (not roles and (app or mentions(goal, "build")))
    ):
        roles.append("code-builder")
    return roles or ["researcher"]


_ACTIONS = (
    (
        "push",
        r"push(?:ing|ed|es)?(?![ -](?:ups?|notifications?)\b)",
        "Push changes to the Git remote",
    ),
    ("deploy", r"deploy(?:ing|ed|ment|s)?|go live", "Deploy the project"),
    (
        "post",
        r"post(?:ing|ed|s)?(?!\s+(?:request|method|endpoint|api|gresql)\b)|publish(?:ing|ed|es)?",
        "Post or publish the result",
    ),
    (
        "spend",
        r"spend(?:ing|s)?(?!\s+(?:time|effort|hours?|days?)\b)|purchase(?:s|d)?|buy(?:ing)?",
        "Spend money or purchase a service",
    ),
)
_ACTION_RE = re.compile(
    "|".join(rf"(?P<{key}>\b(?:{pattern})\b)" for key, pattern, _ in _ACTIONS), re.I
)
_NEGATION = re.compile(
    r"\b(?:not|never|don['’]t|without|avoid|stop|cannot|can['’]t)\b|\bno\b(?=\s+(?:push|deploy|post|spend|publis|purchas|buy))",
    re.I,
)
_CONNECTOR = re.compile(r"(?:,|\b(?:and|or)\b)\s*(?:then\s+)?$", re.I)


def _action_mentions(text):
    """Recognize action requests, keeping coordinated prohibitions together."""
    positive, negative = set(), set()
    for clause in re.split(r"[.!?;\n]|\b(?:but|however)\b", text[:16000], flags=re.I):
        previous_end, previous_negative = 0, False
        for match in _ACTION_RE.finditer(clause):
            key = match.lastgroup
            # HTTP POST requests and method names are not publication requests.
            if (
                key == "post"
                and match.group().isupper()
                and re.match(r"\s+[/\w-]*[/{}]", clause[match.end() :])
            ):
                continue
            between = clause[previous_end : match.start()]
            negated = bool(
                _NEGATION.search(between) or re.search(r"\bno\s*$", between, re.I)
            ) or (previous_negative and bool(_CONNECTOR.search(between)))
            (negative if negated else positive).add(key)
            previous_end, previous_negative = match.end(), negated
    return positive, negative


def approval_actions(goal: str, suggestions=()) -> list[str]:
    """Create review questions only. No action is executed or authorized here."""
    positive, negative = _action_mentions(goal)
    if isinstance(suggestions, (list, tuple)):
        for suggestion in suggestions[:8]:
            if isinstance(suggestion, str):
                proposed, _ = _action_mentions(suggestion)
                positive.update(proposed - negative)
    return ["Accept the proposed plan"] + [
        label for key, _, label in _ACTIONS if key in positive and key not in negative
    ]
