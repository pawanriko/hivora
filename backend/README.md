# Hivora · Phase 1 backend

A Django REST API that turns a goal into a recorded, **simulated** agent run. It stores an ordered plan, one template output per task, a combined result and pending decisions. It runs locally with Python 3.12 and SQLite. No model keys, cloud accounts, payment cards or paid services are needed.

## Run locally

Open a terminal in the extracted `Hivora` folder next to `manage.py`. Create and activate a virtual environment.

**Windows PowerShell**

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
```

**macOS or Linux**

```sh
python3.12 -m venv .venv
source .venv/bin/activate
```

**Both platforms**

```sh
python -m pip install -r requirements.txt
python -c "from pathlib import Path; import secrets; f=Path('.env'); f.open('x').write(Path('.env.example').read_text().replace('DJANGO_SECRET_KEY=', 'DJANGO_SECRET_KEY='+secrets.token_urlsafe(64)))"
python manage.py migrate
python manage.py seed_agents
python manage.py collectstatic --noinput
python manage.py runserver 127.0.0.1:8000
```

The one-time setup command creates a private `.env` with a random secret. It refuses to overwrite an existing file. On subsequent starts just activate the environment and run the server. Check [health](http://127.0.0.1:8000/api/health/) and [agents](http://127.0.0.1:8000/api/agents/). The root URL has no frontend.

For the optional [Django admin](http://127.0.0.1:8000/admin/), run `python manage.py createsuperuser`. Staff with appropriate permissions can edit agent settings and inspect runs, tasks and approvals. Recorded history is read-only in admin. Re-running `seed_agents` updates the eight built-in definitions, including prompts and ordering, while preserving IDs, model choices and enabled flags. Keep custom prompts in source if they must survive reseeding.

## Environment

Process variables take priority over the local `.env`. The example contains only blank assignments. Keep real values in environment variables or the ignored local file. Never put keys in goals, prompts, screenshots or client code.

| Variable | Behavior |
| --- | --- |
| `DJANGO_SECRET_KEY` | Required. Missing or blank stops startup. Use a separate random secret per installation. |
| `DJANGO_DEBUG` | Defaults to false. Only `true`, `1`, `yes` or `on` opt in locally. Always false on Render. |
| `DATABASE_URL` | Blank uses local `db.sqlite3`. Another local example is `sqlite:///dev.sqlite3`. Use a PostgreSQL URL for Neon. Remote PostgreSQL requires TLS. |
| `GROQ_API_KEY`, `GEMINI_API_KEY` | Leave empty in Phase 1. No provider calls are made. |
| `ALLOWED_HOSTS` | Comma-separated hostnames without scheme or port. Blank allows only loopback hosts locally. Wildcard `*` is rejected. |

Local access is an anonymous, single-user demo. Bind to loopback only and use sample goals. Anyone who can access that server can read and decide on its runs. CORS allows `http://localhost:5173` on API routes. A server-side origin check also blocks foreign browser writes.

Render or a configured non-loopback hostname switches the data API to Django staff sessions. Sign in through `/admin/`, use the same origin and include the session cookie and the current `csrftoken` cookie value in the `X-CSRFToken` header for writes. All staff share the same history. Per-user ownership is future work. Health stays public.

## Try a run

With the local server running, use a second terminal. This Python example requires only the standard library and uses the IDs returned by the API.

```python
import json
from urllib.request import Request, urlopen

base = "http://127.0.0.1:8000/api/"


def post(path, data):
    request = Request(
        base + path,
        data=json.dumps(data).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urlopen(request, timeout=10) as response:
        return json.load(response)


run = post("runs/", {"goal": "Build a Django API and design a React UI"})
print([(t["wave"], t["agent"]["name"]) for t in run["tasks"]])
print(run["final_result"])
item = run["approvals"][0]
print(post(f"approvals/{item['id']}/approve/", {}))
```

The first wave routes the work. UI Designer and Code Builder share wave 2. Code Reviewer follows in wave 3. Try `Prepare BCA exam notes and PYQs for DBMS and Python` for the Exam Coach path.

## HTTP contract

Use trailing slashes and JSON. Timestamps are UTC. List endpoints return arrays.

| Method | Path | Result |
| --- | --- | --- |
| GET | `/api/health/` | 200 with `{"status":"ok"}`. Process liveness only. |
| GET | `/api/agents/` | Enabled agents in display order. System prompts stay private. |
| GET | `/api/agents/{slug}/` | One enabled agent, e.g. `code-builder`. |
| POST | `/api/runs/` | Send `{"goal":"Build a Django API"}`. Returns 201 with the completed mock run. |
| GET | `/api/runs/` | Recent summaries, newest first. Optional `limit` from 1 to 100, default 50. `offset` defaults to 0. |
| GET | `/api/runs/{id}/` | Summary plus `final_result`, ordered `tasks` with nested agent metadata, and `approvals`. |
| POST | `/api/approvals/{id}/approve/` | Use the approval ID. Empty body or `{}`. Returns the approved item. |
| POST | `/api/approvals/{id}/reject/` | Same input. Returns the rejected item. |

Goals must be nonblank strings of up to 4,000 characters after trimming. JSON bodies are limited to 64 KiB. Bad input returns 400, unsupported media 415, denied access 403, missing resources 404 and unsupported methods 405. Missing or disabled required agents return 503 without leaving a partial run. Check the seed command and enabled flags.

Each run proposes accepting its plan. Explicit push and deploy keywords can add separate pending decisions. Repeating a decision returns 200. Trying to reverse it returns 409. A conditional database update prevents two conflicting decisions from both winning. **Approving records a decision only. Nothing is pushed, deployed or executed.**

## How planning works

- Wave 1 is the Orchestrator. Wave 2 can include Code Builder, Researcher, UI Designer, Exam Coach, Game Dev and AdLens Analyst. Unknown topics default to Researcher.
- Code Builder and Game Dev require a wave 3 Code Reviewer. The mock reviewer withholds release because there is no real diff or test evidence.
- One transaction records the whole simulation. A run marked `done` means the simulation finished. It provides no assurance about real code quality. Waves express dependencies only. No worker runs in the background.
- Routing uses English keyword boundaries and basic negation handling. Ambiguous goals can be misclassified. No web research, code generation, invented sales claims or model execution occurs.

## Verification

Run these commands in the activated environment with local settings and a blank `DATABASE_URL`.

```sh
python -m pip check
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test -v 2
```

For a second run, set `DATABASE_URL` to a disposable local PostgreSQL database. Its role needs permission to create and drop the separate Django test database. Never point tests at a live database. The suite exercises the four models, seeding, routing, approvals, rollback, input validation, CORS, access controls, health and environment parsing.

## Optional Neon and Render setup

This is a manual path for a future approved demo. No deployment runs from this repository. Use only [Neon Free](https://neon.com/pricing) and a [Render Free web service](https://render.com/docs/free). If a provider requests payment details or an upgrade, stop and continue locally. Free services have quotas and may sleep.

1. Select a separate Neon Free database. Store the direct connection URL, including its TLS options, in `DATABASE_URL` privately. From a trusted terminal targeting that database, run `migrate`, `seed_agents` and `createsuperuser` through `python manage.py`. Restore the local database setting afterward.
2. For a Render Free Python web service, use the folder containing `manage.py` as the service root. Choose Python 3.12. Set the service secret, its exact hostname in `ALLOWED_HOSTS` and the Neon connection URL. Leave provider keys empty. Render's `RENDER=true` flag requires PostgreSQL and explicit hosts, enables secure cookies and HTTPS redirects, and disables debug.
3. Use build command `python -m pip install -r requirements.txt && python manage.py collectstatic --noinput`. Use start command `gunicorn hivora.wsgi:application --bind 0.0.0.0:$PORT --workers 1 --no-control-socket`. Set the health path to `/api/health/`. No separate worker or paid disk is needed.
4. Check the hosted settings with `python manage.py check --deploy`. HSTS is limited to the service host with a short initial lifetime. Subdomain coverage and preload remain off pending domain ownership review, so Django reports W005 and W021. Keep the app behind the trusted HTTPS proxy. Verify health, admin login and staff-only API access after any approved deployment.

## Next phases

**Phase 2** can use task IDs for nodes, `agent.slug` for identity, `icon` and `color` for appearance, and `wave` followed by `sort_order` for placement. The current endpoint returns a finished snapshot. Live status requires separately committed transitions and polling or streaming. The node canvas is outside this phase.

**Phase 3** replaces the planner TODO in `core/orchestration.py` and mock templates with validated Groq and Gemini free-tier calls. Enforce quota limits, bounded retries, evidence-based review and approval checks in backend code. Add ownership and auditable decision identity before enabling real actions.
