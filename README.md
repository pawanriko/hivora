# Hivora · Phase 3

Hivora routes a goal through an Orchestrator and specialist agents, runs independent tasks in parallel and records a review and approval list. This project includes the Django API and the React canvas from Phase 2.

## Requirements

- Python 3.12
- Node.js 20.19+ or 22.12+, and npm
- A free Groq API key and/or a free Gemini API key for actual runs. Tests need neither.

Use free accounts without enabling billing. If a provider requires a card or an upgrade, leave that key blank and use the other free provider. No deployment or paid service is required for local use.

## Start the backend

From the extracted `Hivora` folder, create a virtual environment.

**Windows PowerShell**

```powershell
cd backend
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
```

**macOS or Linux**

```sh
cd backend
python3.12 -m venv .venv
source .venv/bin/activate
```

**All platforms**

```sh
python -m pip install -r requirements.txt
python -c "from pathlib import Path; import secrets; f=Path('.env'); f.open('x').write(Path('.env.example').read_text().replace('DJANGO_SECRET_KEY=', 'DJANGO_SECRET_KEY='+secrets.token_urlsafe(64)))"
```

Edit the private `backend/.env` and add at least one provider key. The command above creates a local Django secret and refuses to overwrite an existing file.

- [Create a Groq key](https://console.groq.com/keys)
- [Create a Gemini key in Google AI Studio](https://aistudio.google.com/app/apikey)

```sh
python manage.py migrate
python manage.py seed_agents
python manage.py runserver 127.0.0.1:8000
```

SQLite is the local default. The health endpoint is at [http://127.0.0.1:8000/api/health/](http://127.0.0.1:8000/api/health/).

## Start the frontend

Open another terminal from `Hivora`.

```sh
cd frontend
npm ci
npm run dev
```

Open [http://localhost:5173](http://localhost:5173). Vite proxies `/api` to Django on port 8000. To use a different API, set `VITE_API_URL` in `frontend/.env.local` to its origin or `/api` base. All `VITE_` values are public. Keep keys in the backend only.

## Configuration

Process environment variables take precedence over `backend/.env`. The example files contain blank values.

| Variable | Behavior |
| --- | --- |
| `DJANGO_SECRET_KEY` | Required. Generate a unique random value locally. |
| `DJANGO_DEBUG` | Defaults to false. Never enabled on Render. |
| `DATABASE_URL` | Blank uses SQLite. A PostgreSQL URL can point to Neon Free. Remote PostgreSQL requires TLS. |
| `GROQ_API_KEY`, `GEMINI_API_KEY` | Backend-only credentials. Either may be blank. With neither configured, a run fails with a configuration message. |
| `GROQ_MODEL` | Defaults to `openai/gpt-oss-20b`. Also supports `openai/gpt-oss-120b`. |
| `GEMINI_MODEL` | Defaults to `gemini-3.5-flash-lite`. Also supports `gemini-3.8-flash`. |
| `ALLOWED_HOSTS` | Comma-separated hostnames. Blank permits loopback locally. Wildcards are rejected. |
| `VITE_API_URL` | Optional frontend API base. Defaults to `/api`. |

The defaults are compact text models with documented free-tier access. Groq's 20B model keeps the primary choice lightweight, and Gemini Flash-Lite is a low-cost fallback available on the free tier. The adapter rejects unlisted model IDs. To change models, set the corresponding environment variable to a supported ID and restart Django. To add another model, verify its current free-tier terms and update the allowlist and tests.

See [Groq rate limits](https://console.groq.com/docs/rate-limits), [Gemini pricing](https://ai.google.dev/gemini-api/docs/pricing), [Gemini rate limits](https://ai.google.dev/gemini-api/docs/rate-limits) and [Gemini deprecations](https://ai.google.dev/gemini-api/docs/deprecations). Quotas and eligibility vary. Model IDs alone cannot prevent charges on a billed account. Keep billing disabled. Free-tier Gemini content may be used to improve products under the provider's terms. Avoid sensitive goals.

## Execution

1. `POST /api/runs/` returns a queued run immediately. A background thread claims the oldest queued run.
2. The Orchestrator returns a JSON plan of up to eight tasks. Invalid JSON gets one repair attempt, then logged keyword routing. Code and game work require a later reviewer.
3. Specialists in the same wave run concurrently, up to four at once. Later waves receive previous outputs. The UI polls for committed status changes.
4. A failed or missing reviewer verdict triggers one revision and another review. A second failure marks the run failed. The Orchestrator combines results and proposed approvals after a pass.
5. Push, deploy, post and spend proposals become pending decisions. Approving or rejecting records a decision only. No generated command, file edit, push, deployment, post or purchase is executed.

The provider adapter uses a 25-second timeout per attempt, up to two retries for transient failures with bounded backoff, then tries Gemini. Free quotas can be exhausted quickly by parallel work. Failures are recorded and the next queued run can proceed. Outputs are capped at 16,000 characters and incomplete provider responses are rejected.

A database lease allows one active run across processes. The worker renews it during execution. An expired lease marks the interrupted run failed, and a new run can be submitted. After a server restart, opening an in-flight run or submitting a new one wakes the queue. Keep the web process running while work is active. This is a thread-based queue and has no durable external worker.

## API

All routes use trailing slashes and JSON. List responses are arrays.

| Method | Path | Result |
| --- | --- | --- |
| GET | `/api/health/` | Process liveness |
| GET | `/api/agents/` | Enabled agents |
| GET | `/api/agents/{slug}/` | Agent metadata |
| POST | `/api/runs/` | `{"goal":"Build a Django API"}`; 201 with queued run |
| GET | `/api/runs/` | Recent summaries, with optional `limit` and `offset` |
| GET | `/api/runs/{id}/` | Status, result, tasks and approvals |
| POST | `/api/approvals/{id}/approve/` | Record approval with `{}` |
| POST | `/api/approvals/{id}/reject/` | Record rejection with `{}` |

Goals are limited to 4,000 characters. Required disabled agents return 503 before enqueueing. Conflicting approval decisions return 409. System prompts and worker tokens are excluded from API responses.

## Verification

From `backend`, with the virtual environment activated and a local `.env` configured

```sh
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test
python scripts/check_sqlite_concurrency.py
```

The test suite mocks provider calls. The concurrency script uses a disposable SQLite database. To test PostgreSQL, use a disposable database role with permission to create and drop a test database.

From `frontend`

```sh
npm run build
npm run test:types
npx playwright install chromium
npm test
```

Playwright uses mocked API responses. Set `CHROMIUM_PATH` to an existing Chromium executable if needed.

## Hosting and limitations

For an optional hosted setup, use [Neon Free](https://neon.com/pricing) and [Render Free](https://render.com/docs/free) only if available without a card. No deployment is included or performed. Set the backend environment variables privately, use PostgreSQL with TLS, configure exact allowed hosts, run migrations and seed agents, and create a Django staff account. Hosted data endpoints require staff sessions. Serve the frontend behind a trusted same-origin proxy for `/api` and `/admin`, with CSRF forwarding for writes. Free services may sleep.

Agents produce text from the goal and previous outputs. They cannot inspect a repository, run tests, browse sources or verify external evidence. A reviewer verdict is an LLM assessment of supplied text. Cost remains unavailable in the canvas. Staff share run history, and approval identity is not recorded per user. These limits should be addressed before enabling real actions.
