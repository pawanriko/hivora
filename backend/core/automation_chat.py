"""Chat that answers questions and creates/edits automations.

One authenticated, per-user endpoint with two kinds of reply, told apart by
the ``kind`` field:

- ``kind="answer"``: a plain question or small one-off task ("explain X",
  "summarize this", "give me ideas") is answered directly through the
  existing Groq -> Gemini -> OpenRouter chain (``core.llm.chat``). Nothing
  is created or scheduled. ``action`` stays ``"clarify"`` for wire
  compatibility with clients that only know created/updated/clarify.
- ``kind="automation"``: an instruction to create or edit an automation.
  When a free provider key is configured the instruction is parsed by the
  same provider chain; otherwise a deterministic local parser handles clear
  English/Hinglish instructions. Either way the result goes through
  ``AutomationSerializer`` validation, so paid models, unknown agent steps
  and credential-looking text are rejected exactly as on the Automations
  page.

The response always says which mode produced it. Ambiguous task
descriptions keep the historical automation behaviour; only clear
questions and one-off tasks are answered directly.
"""

import json
import re

from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from . import kai, llm
from .audit import record_automation
from .llm import PROVIDER_KEY_REQUIRED_MESSAGE, clean_text
from .models import Agent, Automation, Run
from .provider_keys import (
    any_provider_configured,
    env_keys_allowed,
    profile_context,
    saved_credentials,
)
from .queue import (
    AgentsUnavailable,
    ProviderKeyRequired,
    UnsafeGoal,
    enqueue_run,
    next_run_time,
)
from .serializers import _CREDENTIAL, AutomationSerializer, RunDetailSerializer
from .views import PostUserRateThrottle, detailed_runs, kai_quota_response, user_scope

MAX_MESSAGE_CHARS = 4000
_PROVIDER_KEYS = ("GROQ_API_KEY", "GEMINI_API_KEY", "OPENROUTER_API_KEY")

_TRIGGERS = (
    ("hourly", r"hourly|every\s+hour|har\s+ghante|har\s+ghanta|har\s+hour|ghante\s+ghante"),
    ("daily", r"daily|every\s+day|har\s+din|roz(?:ana)?|pratidin|per\s+day"),
    ("weekly", r"weekly|every\s+week|har\s+hafte|har\s+week|saptah(?:ik)?|per\s+week"),
    ("manual", r"manual(?:ly)?|haath\s+se|khud\s+chalau"),
)
# A paid model named as the thing to use. Merely mentioning one inside a
# goal ("compare gpt-5 pricing") is not a model choice and stays allowed.
_PAID_MODEL = re.compile(
    r"\b(?:use|using|model|provider|chalao|lagao)\b[^.!?\n]{0,40}?"
    r"\b(?:gpt-[45][\w.-]*|claude[\w.-]*|opus|sonnet|haiku|o[134](?:-mini)?|"
    r"openai/gpt-[45][\w.-]*|anthropic/[\w.-]+)\b",
    re.IGNORECASE,
)
_PROVIDERS = ("groq", "gemini", "openrouter")


def _provider_configured(user=None):
    return any_provider_configured(user)


def _agents(user):
    return list(Agent.for_user(user).exclude(slug="orchestrator").order_by("sort_order", "pk"))


def _matched_agents(text, agents):
    """Agent slugs mentioned in the text, in order of first mention."""
    low = text.lower()
    found = []
    for agent in agents:
        variants = {
            agent.slug,
            agent.slug.replace("-", " "),
            agent.name.lower(),
        }
        positions = [
            match.start()
            for variant in variants
            if variant
            for match in [re.search(r"\b" + re.escape(variant) + r"\b", low)]
            if match
        ]
        if positions:
            found.append((min(positions), agent.slug))
    return [slug for _, slug in sorted(found)][:7]


def _detect_trigger(text):
    low = text.lower()
    hits = [
        trigger
        for trigger, pattern in _TRIGGERS
        if re.search(r"\b(?:" + pattern + r")\b", low)
    ]
    return hits


_TIME_RE = re.compile(
    r"\b(?:(subah|dopahar|shaam|sham|raat|morning|afternoon|evening|night)\s+)?"
    r"(\d{1,2})(?::(\d{2}))?\s*(am|pm|baje|bajey)?"
    r"(?:\s+(subah|dopahar|shaam|sham|raat|morning|afternoon|evening|night))?\b",
    re.IGNORECASE,
)


def _extract_run_time(text):
    """'roz subah 9 baje' / '9 am' / 'raat 10:30 baje' -> '09:00' / '22:30'."""
    for match in _TIME_RE.finditer(text):
        before, hour_s, minute_s, suffix, after = match.groups()
        context = (before or after or "").lower()
        suffix = (suffix or "").lower()
        if not (context or suffix or minute_s):
            continue  # a bare number is not a time
        hour, minute = int(hour_s), int(minute_s or 0)
        if minute > 59 or hour > 23:
            continue
        if suffix == "pm" or context in ("dopahar", "afternoon", "shaam", "sham",
                                         "evening", "raat", "night"):
            if hour < 12:
                hour += 12
        elif suffix == "am" or context in ("subah", "morning"):
            if hour == 12:
                hour = 0
        elif hour > 12 and not minute_s and suffix not in ("baje", "bajey"):
            continue
        if hour > 23:
            continue
        return f"{hour:02d}:{minute:02d}"
    return None


def _clean_name(value):
    value = value.strip(" \t\"'`:,.-")
    value = re.sub(
        r"\s+(?:rakho|rakh\s+do|kar\s+do|karo|please|bhai)$", "", value, flags=re.I
    ).strip(" \t\"'`:,.-")
    return value[:120]


def _extract_name(text):
    patterns = (
        r"(?:rename(?:\s+it)?\s+to|naam\s+badal\s*(?:ke|kar)?|name\s+change\s*(?:karke|to)?)"
        r"\s*[:\-]?\s*[\"']?([^\"'\n.!?]+)",
        r"(?:name|naam)\s*(?:is|hai|:|=)?\s*[\"']([^\"'\n]+)[\"']",
        r"(?:name|naam)\s*(?:is|hai|:|=)\s*([^,.\n!?]+)",
        r"(?:call\s+it|iska\s+naam|naam)\s+[\"']?([^\"',.\n!?]+?)\s+(?:rakho|rakh\s+do|kar\s+do)\b",
    )
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            name = _clean_name(match.group(1))
            # "naam badal do" with nothing after it is not a name.
            if name and name.lower() not in {"badal do", "change karo", "rakho"}:
                return name
    return ""


def _extract_goal_change(text):
    match = re.search(
        r"(?:new\s+goal|goal\s+(?:badal\s*(?:ke|kar|do)?|change\s*(?:karke|to)?|set\s*(?:karo|to)?)|"
        r"kaam\s+badal\s*(?:ke|kar|do)?)\s*[:\-]?\s*(.+)",
        text,
        re.IGNORECASE | re.DOTALL,
    )
    if match:
        goal = match.group(1).strip(" \t\"'")
        if len(goal.split()) >= 2:
            return goal[:4000]
    return ""


def _derive_name(goal):
    words = re.findall(r"[A-Za-z0-9]+", goal)
    stop = {
        "create", "make", "banao", "bana", "automation", "ek", "the", "a", "an",
        "jo", "please", "daily", "roz", "weekly", "hourly", "har", "din",
        "ghante", "hafte", "for", "to", "me", "mera", "meri", "karo",
        "kar", "do", "hai", "aur", "and", "with", "using", "use",
    }
    picked = [word for word in words if word.lower() not in stop][:6]
    if not picked:
        return "Chat automation"
    return " ".join(picked).capitalize()[:80]


def _local_spec(message, automation, agents):
    """Deterministic parser. Returns (action, fields, changes) or clarify."""
    low = message.lower()
    triggers = _detect_trigger(message)
    if len(triggers) > 1:
        return "clarify", {}, []
    trigger = triggers[0] if triggers else None
    mentioned = _matched_agents(message, agents)
    name = _extract_name(message)
    provider = next(
        (p for p in _PROVIDERS if re.search(r"\b" + p + r"\b", low)), None
    )

    if automation is not None:
        fields, changes = {}, []
        if name:
            fields["name"] = name
            changes.append(f"name: {name}")
        if trigger:
            fields["trigger"] = trigger
            changes.append(f"trigger: {trigger}")
        run_time = _extract_run_time(message)
        if run_time:
            fields["run_time"] = run_time
            changes.append(f"time: {run_time} IST")
            if not trigger and automation.trigger in ("manual", "hourly"):
                fields["trigger"] = "daily"
                changes.append("trigger: daily")
        goal = _extract_goal_change(message)
        if goal:
            fields["goal"] = goal
            changes.append("goal updated")
        wants_add = bool(re.search(r"\b(add|jodo|jod\s+do|shamil|lagao|laga\s+do)\b", low))
        wants_remove = bool(re.search(r"\b(remove|hatao|hata\s+do|nikalo|nikal\s+do)\b", low))
        if wants_add or wants_remove:
            if not mentioned:
                return "clarify", {}, []
            steps = list(automation.steps or [])
            if wants_add:
                steps += [slug for slug in mentioned if slug not in steps]
            if wants_remove:
                steps = [slug for slug in steps if slug not in mentioned]
            if steps != list(automation.steps or []):
                fields["steps"] = steps[:7]
                changes.append("steps: " + (", ".join(steps) or "orchestrator plans"))
        if re.search(r"\b(disable|band\s+karo|band\s+kar\s+do|off\s+karo|rok\s+do)\b", low):
            fields["enabled"] = False
            changes.append("enabled: false")
        elif re.search(r"\b(enable|chalu\s+karo|chalu\s+kar\s+do|on\s+karo)\b", low):
            fields["enabled"] = True
            changes.append("enabled: true")
        if provider and re.search(
            r"\b(use|using|model|provider|chalao|lagao|karo|kar\s+do)\b", low
        ):
            fields["model"] = provider
            changes.append(f"model: {provider}")
        if not fields:
            return "clarify", {}, []
        return "update", fields, changes

    # Create: an edit verb with no target, or a vague ask, needs a question.
    edit_only = bool(
        re.search(
            r"\b(rename|disable|enable|band\s+karo|chalu\s+karo|hatao|remove)\b", low
        )
    ) and not re.search(r"\b(banao|bana\s+do|create|make|new|naya|nayi)\b", low)
    words = re.findall(r"[A-Za-z0-9]+", low)
    vague = bool(
        re.fullmatch(
            r"(hi|hello|hey|namaste|help|kuch\s+(banao|karo)|automation\s+(banao|bana\s+do)|"
            r"(create|make)\s+(an?\s+)?automation|kya\s+kar\s+sakte\s+ho)[.!? ]*",
            low.strip(),
        )
    )
    if edit_only or vague or len(words) < 3:
        return "clarify", {}, []

    goal = message.strip()
    goal_match = re.search(
        r"(?:goal|kaam)\s*(?:is|hai|:|=)\s*(.+)", message, re.I | re.S
    )
    if goal_match and len(goal_match.group(1).split()) >= 2:
        goal = goal_match.group(1).strip()
    run_time = _extract_run_time(message)
    # A scheduled website/app build runs through Kai Builder.
    if not mentioned and _is_build_request(message):
        mentioned = [kai.KAI_SLUG]
    fields = {
        "name": name or _derive_name(goal),
        "goal": goal[:4000],
        "steps": mentioned,
        "model": provider or "",
        "trigger": trigger or ("daily" if run_time else "manual"),
        "run_time": run_time,
        "enabled": not bool(
            re.search(r"\b(disabled|band\s+rakho|band\s+rakhna|off\s+rakho)\b", low)
        ),
    }
    changes = [
        f"name: {fields['name']}",
        f"trigger: {fields['trigger']}",
        "steps: " + (", ".join(mentioned) or "orchestrator plans"),
        f"enabled: {str(fields['enabled']).lower()}",
    ]
    if provider:
        changes.append(f"model: {provider}")
    if run_time:
        changes.append(f"time: {run_time} IST")
    return "create", fields, changes


_SYSTEM = """You turn one owner instruction into an automation spec for Hivora.
Reply with ONLY a JSON object, no markdown, with keys:
{"action":"create"|"update"|"clarify","reply":"short, friendly reply in American English","name":str|null,"goal":str|null,"steps":[agent slugs]|null,"trigger":"manual"|"hourly"|"daily"|"weekly"|null,"model":str|null,"enabled":bool|null,"run_time":"HH:MM"|null,"changes":[short strings in English]}
Rules:
- If an existing automation is given, action is "update" and only include fields that change; steps, when present, is the full new ordered list.
- If no existing automation is given, action is "create" and name, goal, trigger, enabled must be set (steps may be [] to let the Orchestrator plan).
- steps may only contain slugs from the provided agent list, never "orchestrator", each at most once, max 7.
- A scheduled website or small-app build uses steps ["kai-builder"] (Kai Builder builds the real single-file HTML site).
- model must be "", "groq", "gemini", "openrouter", or an allowlisted free model ID. Never a paid model.
- run_time is the Asia/Kolkata time of day for daily/weekly triggers ("roz subah 9 baje" -> trigger daily, run_time "09:00"; "raat 10 baje" -> "22:00"), else null.
- If the instruction is unclear or missing the actual work, action is "clarify", reply asks one clear question, and all other fields are null.
- Never invent credentials, API keys or external actions. The goal is text the agents will work on."""


def _provider_spec(message, automation, agents, user=None):
    context = {
        "instruction": message,
        "agents": [{"slug": a.slug, "name": a.name} for a in agents],
        "existing_automation": (
            {
                "id": automation.pk,
                "name": automation.name,
                "goal": automation.goal,
                "steps": automation.steps,
                "model": automation.model,
                "trigger": automation.trigger,
                "enabled": automation.enabled,
                "run_time": automation.run_time.strftime("%H:%M") if automation.run_time else None,
            }
            if automation is not None
            else None
        ),
    }
    system = _SYSTEM
    profile = profile_context(user)
    if profile:
        system += "\n" + profile
    result = llm.chat(
        system, json.dumps(context), credentials=saved_credentials(user),
        allow_env_keys=env_keys_allowed(user),
    )
    text = result.text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    spec = json.loads(text)
    if not isinstance(spec, dict):
        raise ValueError("provider spec is not an object")
    allowed = {"action", "reply", "name", "goal", "steps", "trigger", "model",
               "enabled", "changes", "run_time"}
    if set(spec) - allowed:
        raise ValueError("provider spec has unexpected keys")
    action = spec.get("action")
    if action not in {"create", "update", "clarify"}:
        raise ValueError("provider spec has no valid action")
    if automation is None and action == "update":
        action = "create"
    if automation is not None and action == "create":
        action = "update"
    fields = {}
    for key in ("name", "goal", "model", "trigger", "run_time"):
        value = spec.get(key)
        if value is not None:
            if not isinstance(value, str):
                raise ValueError(f"provider {key} is not text")
            fields[key] = value
    if spec.get("steps") is not None:
        if not isinstance(spec["steps"], list) or not all(
            isinstance(step, str) for step in spec["steps"]
        ):
            raise ValueError("provider steps are not a list of slugs")
        fields["steps"] = spec["steps"]
    if spec.get("enabled") is not None:
        if not isinstance(spec["enabled"], bool):
            raise ValueError("provider enabled is not a boolean")
        fields["enabled"] = spec["enabled"]
    reply = spec.get("reply")
    reply = reply.strip() if isinstance(reply, str) else ""
    changes = spec.get("changes")
    changes = (
        [str(item)[:160] for item in changes if isinstance(item, str)][:10]
        if isinstance(changes, list)
        else []
    )
    if action == "create":
        fields.setdefault("steps", [])
        fields.setdefault("model", "")
        fields.setdefault("trigger", "manual")
        fields.setdefault("enabled", True)
        if not fields.get("name") or not fields.get("goal"):
            action = "clarify"
    if action == "update" and not fields:
        action = "clarify"
    return action, fields, changes, reply, result


def _clarify_reply(automation):
    if automation is not None:
        return (
            f"What would you like to change in “{automation.name}”? "
            "Try “run weekly”, “disable”, or “add Researcher”."
        )
    return (
        "What should the automation do? Try “Create weekly study notes "
        "with Exam Coach” — or ask me a question, like “Explain SQL joins "
        "in simple words”."
    )


_CAPABILITY = re.compile(
    r"\b(what can you do|what do you do|kya kar sakte ho|"
    r"tum kya kar sakte|how (do i|to) use (this|hivora|chat)|"
    r"how does (this|hivora) work)\b"
)
_QUESTION_START = re.compile(
    r"^(what|why|how|when|where|who|whom|whose|which|is|are|am|do|does|did|"
    r"can|could|should|would|will|kya|kaise|kyun|kyu|kab|kahan|kaun|"
    r"kitna|kitni|kitne)\b"
)
# One-off tasks a beginner asks for right now, not on a schedule.
_DIRECT_TASK = re.compile(
    r"^(please\s+)?(explain|summarize|summarise|give me|list|brainstorm|"
    r"suggest|write|draft|translate|rewrite|rephrase|compare|define|"
    r"describe|tell me|show me|help me understand|samjhao|batao|bataiye|"
    r"likho)\b"
    r"|\b(ideas? for|ke ideas|ideas do|difference between|meaning of|"
    r"examples? of|in simple words|samjhao|batao|ka matlab|"
    r"fix (this|my|the) (sentence|grammar|code|error|bug))\b"
)
_EDIT_VERB = re.compile(
    r"\b(rename|disable|enable|band karo|band kar do|chalu karo|"
    r"chalu kar do|hatao|hata do|naam badal|goal badal|kaam badal|"
    r"add karo|add kar do|remove karo)\b"
)


def _is_direct_question(message, automation):
    """True for a question/small one-off task to answer in chat.

    Automation intent wins ties: a schedule word, the word "automation",
    or an edit verb aimed at the selected automation keeps the historical
    create/edit flow, even when phrased as a question ("Can you make it
    weekly?"). Anything ambiguous also stays an automation.
    """
    low = " ".join(message.lower().split())
    if _CAPABILITY.search(low):
        return True
    # "Summarize this: <pasted text>" is about the text, whatever it says.
    if re.match(
        r"^(please\s+)?(summarize|summarise|rewrite|rephrase|translate)\b"
        r"[^.!?]{0,30}\b(this|following|below|yeh|ye)\b",
        low,
    ):
        return True
    # How/what/why questions about Hivora itself get an explanation, while
    # "Can you create an automation...?" below still creates one.
    if re.match(r"^(what|why|how)\b", low) and re.search(
        r"\b(automations?|hivora|templates?|crews?|agents?)\b", low
    ):
        return True
    if re.search(r"\bautomations?\b", low):
        return False
    triggers = _detect_trigger(message)
    if automation is not None and (
        triggers
        or _EDIT_VERB.search(low)
        or re.search(r"\b(add|remove)\b", low)
        or _extract_name(message)
        or _extract_goal_change(message)
    ):
        # A pure question about the selected automation is answered, not
        # treated as an edit ("What does weekly mean for this?").
        if _QUESTION_START.match(low) and not re.search(
            r"\b(make|change|set|rename|disable|enable|add|remove|band|"
            r"chalu|badal)\b",
            low,
        ):
            return True
        return False
    if _EDIT_VERB.search(low):
        return False  # Edit with no target: clarify, as before.
    if triggers:
        # "Give me 5 daily habits" / "Explain daily vs weekly" ask for an
        # answer now; "Summarize my notes daily" sets up recurring work.
        if (
            _QUESTION_START.match(low)
            or re.match(
                r"^(please\s+)?(explain|give me|list|suggest|tell me)\b", low
            )
        ) and not re.search(
            r"\b(create|make|banao|bana do|set up|schedule)\b", low
        ):
            return True
        return False
    if _extract_run_time(message) and re.search(
        r"\b(banao|create|make|chalao|run|send|bhejo|report|summary|notes)\b",
        low,
    ):
        return False
    if low.rstrip(" .!").endswith("?"):
        return True
    if _QUESTION_START.match(low):
        return True
    return bool(_DIRECT_TASK.search(low))


_BUILD_VERB = re.compile(
    r"\b(build|create|make|develop|design|banao|bana\s+do|bana\s+de|banado|"
    r"banaye|bana|chahiye)\b"
)
_BUILD_NOUN = re.compile(
    r"\b(websites?|web\s*sites?|web\s*pages?|webpages?|landing\s+pages?|sites?|"
    r"web\s*apps?|apps?|portfolios?|calculators?|games?|dashboards?|"
    r"storefronts?|online\s+stores?)\b"
)
_BUILD_QUESTION = re.compile(
    r"^(how|what|why|kaise|kyun|kyu)\b"
    r"|\b(explain|samjhao|difference|meaning of)\b"
)


def _is_build_request(message):
    """A website/small-app build ask, English or Hinglish."""
    low = " ".join(message.lower().split())
    if _BUILD_QUESTION.search(low):
        return False
    if re.search(r"\bkai(?:\s+builder|-builder)?\b", low) and _BUILD_VERB.search(low):
        return True
    return bool(_BUILD_VERB.search(low) and _BUILD_NOUN.search(low))


def _is_direct_build(message, automation):
    """Build now with Kai Builder: build verb, no schedule, no automation.

    "Ek website banao mere cafe ke liye" -> direct Kai run.
    "Roz ek website banao" / "daily website automation banao" -> the
    automation flow below (with a kai-builder step).
    """
    if automation is not None:
        return False
    low = " ".join(message.lower().split())
    if re.search(r"\bautomations?\b", low) or _EDIT_VERB.search(low):
        return False
    if _detect_trigger(message) or _extract_run_time(message):
        return False
    return _is_build_request(message)


def _direct_build_response(message, user, idempotency_key):
    """Enqueue a Kai-only run and return it in the ``run`` field."""
    key = f"kai:{idempotency_key}" if idempotency_key else None
    try:
        with transaction.atomic():
            run = enqueue_run(
                message, user=user, steps=[kai.KAI_SLUG], idempotency_key=key
            )
            data = RunDetailSerializer(detailed_runs().get(pk=run.pk)).data
    except kai.KaiQuotaExceeded as exc:
        return kai_quota_response(exc)
    except AgentsUnavailable as exc:
        return Response(
            {"detail": str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE
        )
    except UnsafeGoal as exc:
        return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    except IntegrityError:
        # A concurrent retry won the idempotency race; return its run.
        run = Run.objects.filter(user=user, idempotency_key=key).first()
        if run is None:
            raise
        data = RunDetailSerializer(detailed_runs().get(pk=run.pk)).data
    return Response(
        {
            "reply": (
                "Kai Builder is building your website now — powered by "
                f"Kai AI ({kai.KAI_PUBLIC_URL}). Open the run to watch "
                "progress and preview the result."
            ),
            "mode": "local-parser",
            "provider": None,
            "model": None,
            "action": "created",
            "kind": "run",
            "automation": None,
            "run": data,
            "changes": ["steps: kai-builder"],
        },
        status=status.HTTP_201_CREATED,
    )


_ANSWER_SYSTEM = """You are Hivora's helpful assistant, answering in chat.
Reply directly in plain, beginner-friendly language: short paragraphs or a
short bullet list. Match the user's language style (English or Hinglish);
keep technical terms in English. If the user pasted text to summarize,
rewrite or translate, work only on that text. Never claim you created,
scheduled, ran or changed anything, and never ask for API keys or other
credentials. If the request would work better as recurring work, end with
one line saying they can ask you to create a daily or weekly automation
for it."""

_CAPABILITY_REPLY = (
    "I can do four things here:\n"
    "1. Answer a question — try “Explain database normalization in simple words”.\n"
    "2. Do a small task now — try “Give me 5 ideas for a final-year project” "
    "or paste text after “Summarize this:”.\n"
    "3. Build a website or small app now with Kai Builder (powered by "
    "Kai AI) — try “Ek website banao mere cafe ke liye”.\n"
    "4. Create or edit an automation that runs on a schedule — try "
    "“Create daily study notes at 9 am” or “Roz ek fresh website banao”.\n"
    "You can also start from a ready-made template below the chat."
)


def _answer_response(message, automation, user):
    """Direct answer payload; creates and schedules nothing."""
    base = {
        # Older clients only accept created/updated/clarify in `action`;
        # `kind` is the field that says this is an answer, not a question back.
        "action": "clarify",
        "kind": "answer",
        "automation": (
            AutomationSerializer(automation).data if automation else None
        ),
        "changes": [],
    }
    if _CAPABILITY.search(" ".join(message.lower().split())):
        return Response({
            **base, "reply": _CAPABILITY_REPLY, "mode": "local-parser",
            "provider": None, "model": None,
        })
    if not _provider_configured(user):
        return Response({
            **base,
            "reply": (
                "I can answer that right here, but no AI provider key is "
                "connected yet. " + PROVIDER_KEY_REQUIRED_MESSAGE + " "
                "Meanwhile you can still create an automation in this chat "
                "(for example, “Create daily study notes at 9 am”) or start "
                "from a template below."
            ),
            "mode": "local-parser", "provider": None, "model": None,
            "code": ProviderKeyRequired.code,
        })
    prompt = message
    if automation is not None:
        prompt = (
            "The user has this automation selected (context only; do not "
            f"edit it): name “{automation.name}”, goal “{automation.goal}”, "
            f"trigger {automation.trigger}, steps "
            f"{', '.join(automation.steps or []) or 'orchestrator plans'}.\n\n"
            f"User: {message}"
        )
    system = _ANSWER_SYSTEM
    profile = profile_context(user)
    if profile:
        system += "\n" + profile
    try:
        result = llm.chat(
            system, prompt, credentials=saved_credentials(user),
            allow_env_keys=env_keys_allowed(user),
        )
    except (llm.LLMError, ValueError, TypeError):
        return Response({
            **base,
            "reply": (
                "I could not get an answer just now — the AI provider did "
                "not respond. Please try again in a moment, or ask me to "
                "create an automation instead (for example, “Create daily "
                "study notes at 9 am”)."
            ),
            "mode": "local-parser", "provider": None, "model": None,
        })
    answer = clean_text(result.text).strip()[:8000]
    if not answer:
        answer = "I did not get a usable answer. Please try rephrasing."
    return Response({
        **base, "reply": answer, "mode": "provider",
        "provider": result.provider, "model": result.model,
    })


class AutomationChat(APIView):
    """POST {message, automation_id?} -> answer, or create/edit/clarify."""

    throttle_classes = (PostUserRateThrottle,)
    throttle_scope = "automation_chat"

    def post(self, request):
        data = request.data
        if not isinstance(data, dict) or set(data) - {"message", "automation_id", "idempotency_key"}:
            return Response(
                {"detail": "Send {message, automation_id?} as JSON."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        message = data.get("message")
        if not isinstance(message, str) or not message.strip():
            return Response(
                {"detail": "Describe what the automation should do."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        message = message.strip()
        if len(message) > MAX_MESSAGE_CHARS:
            return Response(
                {"detail": f"Use up to {MAX_MESSAGE_CHARS} characters."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        # Never forward or store credential-looking text, provider or not.
        if message != clean_text(message) or _CREDENTIAL.search(message):
            return Response(
                {"detail": "Remove credentials and API keys before sending your message."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if _PAID_MODEL.search(message):
            return Response(
                {"detail": "Choose a free model from Groq, Gemini, or OpenRouter."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        idempotency_key = data.get("idempotency_key")
        if idempotency_key is not None and (
            not isinstance(idempotency_key, str)
            or not 8 <= len(idempotency_key) <= 64
            or not re.fullmatch(r"[A-Za-z0-9_-]+", idempotency_key)
        ):
            return Response(
                {"detail": "Invalid idempotency key."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if idempotency_key and data.get("automation_id") is None:
            existing = Automation.objects.filter(
                user=request.user, idempotency_key=idempotency_key
            ).first()
            if existing is not None:
                return Response({
                    "reply": f"“{existing.name}” already exists. No duplicate was created.",
                    "mode": "local-parser", "provider": None, "model": None,
                    "action": "created", "kind": "automation",
                    "automation": AutomationSerializer(existing).data,
                    "changes": [],
                })
        automation = None
        automation_id = data.get("automation_id")
        if automation_id is not None:
            if type(automation_id) is not int:
                return Response(
                    {"detail": "Automation ID must be an integer."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            automation = get_object_or_404(
                Automation.objects.filter(user_scope(request.user)),
                pk=automation_id,
            )

        # A direct website/app build (no schedule) runs now with Kai
        # Builder; a scheduled build becomes an automation below.
        if _is_direct_build(message, automation):
            return _direct_build_response(message, request.user, idempotency_key)

        # Questions and small one-off tasks are answered in chat; only
        # automation instructions reach the create/edit flow below.
        if _is_direct_question(message, automation):
            return _answer_response(message, automation, request.user)

        agents = _agents(request.user)
        mode, provider, model, note = "local-parser", None, None, ""
        if _provider_configured(request.user):
            try:
                action, fields, changes, reply, result = _provider_spec(
                    message, automation, agents, request.user
                )
                mode, provider, model = "provider", result.provider, result.model
            except (llm.LLMError, ValueError, TypeError):
                action, fields, changes = _local_spec(message, automation, agents)
                reply = ""
                note = "The provider could not process your request. I used the local parser. "
        else:
            action, fields, changes = _local_spec(message, automation, agents)
            reply = ""
            note = "No provider key is set. I used the local parser. "

        if action == "clarify":
            return Response(
                {
                    "reply": note + (reply or _clarify_reply(automation)),
                    "mode": mode,
                    "provider": provider,
                    "model": model,
                    "action": "clarify",
                    "kind": "automation",
                    "automation": (
                        AutomationSerializer(automation).data if automation else None
                    ),
                    "changes": [],
                }
            )

        # model="auto" means the default provider chain, stored blank.
        if isinstance(fields.get("model"), str) and fields["model"].strip().lower() == "auto":
            fields["model"] = ""
        # A scheduled website/app build runs through Kai Builder even if
        # the provider left the steps to the Orchestrator.
        if action == "create" and not fields.get("steps") and _is_build_request(message):
            fields["steps"] = [kai.KAI_SLUG]
        # Without a usable key an enabled automation can only fail, so
        # create/keep it disabled and say so in the reply and warning.
        # Kai-only automations are exempt: Kai uses its own service keys.
        warning = None
        wants_enabled = fields.get(
            "enabled", automation.enabled if automation else True
        )
        steps = fields.get("steps", automation.steps if automation else [])
        if wants_enabled and not kai.is_kai_only(steps) and not _provider_configured(request.user):
            fields["enabled"] = False
            warning = (
                "Saved disabled because no provider key is connected. "
                + PROVIDER_KEY_REQUIRED_MESSAGE
            )
            changes = [
                change for change in changes
                if not change.startswith("enabled:")
            ] + ["enabled: false (no provider key connected)"]
        serializer = AutomationSerializer(
            automation, data=fields, context={"request": request}, partial=action == "update"
        )
        if not serializer.is_valid():
            errors = serializer.errors
            detail = next(
                (str(items[0]) for items in errors.values() if items),
                "Check the automation settings and try again.",
            )
            return Response(
                {"detail": detail, "mode": mode, "action": "rejected"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            with transaction.atomic():
                saved = serializer.save(
                    user=automation.user if automation else request.user
                )
                if action == "create" and idempotency_key:
                    saved.idempotency_key = idempotency_key
                    saved.save(update_fields=["idempotency_key"])
                saved.next_run_at = next_run_time(saved)
                saved.save(update_fields=["next_run_at"])
                record_automation(
                    saved, action="created" if action == "create" else "edited"
                )
        except IntegrityError:
            existing = Automation.objects.filter(
                user=request.user, idempotency_key=idempotency_key
            ).first()
            if existing is None:
                raise
            saved = existing
        if not changes:
            changes = [f"{key}: {value}" for key, value in fields.items()]
        if not reply:
            if action == "create":
                reply = (
                    f"Created “{saved.name}” "
                    f"(trigger: {saved.trigger}, "
                    f"steps: {', '.join(saved.steps) or 'orchestrator plans'}). "
                    "You can edit it here."
                )
            else:
                reply = "Updated — " + "; ".join(changes) + "."
        if warning:
            reply = reply.rstrip() + " " + warning
        payload = {
            "reply": note + reply,
            "mode": mode,
            "provider": provider,
            "model": model,
            "action": "created" if action == "create" else "updated",
            "kind": "automation",
            "automation": AutomationSerializer(saved).data,
            "changes": changes,
        }
        if warning:
            payload["warning"] = warning
            payload["code"] = ProviderKeyRequired.code
        return Response(
            payload,
            status=(
                status.HTTP_201_CREATED if action == "create" else status.HTTP_200_OK
            ),
        )
