# Hivora

Hivora is a single-user AI workflow workspace. An Orchestrator plans a goal, specialist agents produce text in parallel waves, and a Code Reviewer checks implementation proposals. The canvas shows progress, and the owner can inspect results and record approval decisions.

## Architecture

```text
Browser · React canvas
       │ same-origin session + CSRF
       ▼
Django REST API ── WhiteNoise ── built React assets
       │
       ├── PostgreSQL (Neon) or local SQLite
       │     runs, tasks, agents, approvals, sessions
       │
       └── leased background thread
              Orchestrator → specialists → reviewer → summary
                     Groq first → Gemini fallback
```

One Render web service serves the API and built UI. The database holds history across restarts. The app records approvals and generates text. It never executes generated commands, changes files, pushes, deploys, posts or spends money.

## Local setup

Install Python 3.12 and Node.js 22.12+ (or 24). From the extracted `Hivora` directory, create a backend virtual environment.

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

Install dependencies and create a private environment file. This command generates a local Django secret and refuses to overwrite an existing file.

```sh
python -m pip install -r requirements.txt
python -c "from pathlib import Path; import secrets; f=Path('.env'); f.open('x').write(Path('.env.example').read_text().replace('DJANGO_SECRET_KEY=', 'DJANGO_SECRET_KEY='+secrets.token_urlsafe(64)))"
```

Edit `backend/.env`. Set `HIVORA_OWNER_USERNAME` to your chosen username and `HIVORA_OWNER_PASSWORD` to a unique password of at least 12 characters that passes Django's validators. Add at least one free provider key to run workflows. Keep the file private.

```sh
python manage.py migrate
python manage.py seed_agents --create-only
python manage.py bootstrap_owner
python manage.py runserver 127.0.0.1:8000
```

In a second terminal, from `Hivora`

```sh
cd frontend
npm ci
npm run dev
```

Open [http://localhost:5173](http://localhost:5173) and sign in. Vite proxies `/api` to Django. SQLite is the local default. After the first bootstrap, remove the owner password from `.env` if desired. The password is stored as a Django hash in the database.

## Free accounts

- [Groq Console keys](https://console.groq.com/keys) and [rate limits](https://console.groq.com/docs/rate-limits)
- [Google AI Studio keys](https://aistudio.google.com/app/apikey) and [Gemini pricing](https://ai.google.dev/gemini-api/docs/pricing)
- [Neon Console](https://console.neon.tech/) and [Free plan limits](https://neon.com/docs/introduction/plans)
- [Render Dashboard](https://dashboard.render.com/) and [Free web service limits](https://render.com/docs/free)

Use free plans with billing disabled. If a signup requires a card or upgrade, stop. Provider eligibility and quotas can change. A model ID cannot prevent charges on a billed account. Free-tier Gemini data may be used to improve Google products under its terms. Avoid sensitive goals.

## Deploy to Render and Neon

1. In Neon, create a project on the **Free** plan. Open **Connect**, copy its PostgreSQL connection string and keep the TLS parameters. Store it privately. A pooled connection string is suitable for the app.
2. Put the contents of `Hivora/` in a Git repository. The repository root should contain `render.yaml`, `build.sh` and `start.sh`. Exclude `.env`, database files, virtual environments and `node_modules`.
3. In Render, choose **New → Blueprint**, connect the repository and review the proposed single **Free** web service. Do not select a paid plan or add a card.
4. Supply `DATABASE_URL`, `HIVORA_OWNER_USERNAME`, `HIVORA_OWNER_PASSWORD` and at least one provider key in the environment settings. Use Render's generated `DJANGO_SECRET_KEY`. If the service already exists, set the variables before deploying.
5. Apply the Blueprint. The build installs dependencies, builds React and collects static files. Startup migrates the database, creates missing built-in agents and bootstraps the owner. Open the HTTPS service URL and sign in.
6. Check `/api/health/` and test a small goal. Remove `HIVORA_OWNER_PASSWORD` from Render after the first successful bootstrap. It does not reset an existing password.

For a manual Web Service, choose Python, **Free**, repository root, build command `bash build.sh`, start command `bash start.sh`, and health check path `/api/health/`. Set the same environment variables and Python/Node versions shown in `render.yaml`. Use the service's actual hostname for `ALLOWED_HOSTS` if adding custom domains. Add their HTTPS origins to `CSRF_TRUSTED_ORIGINS`.

Render Free spins down after 15 minutes without inbound traffic. A cold start can take about a minute. Its filesystem is ephemeral. Render advertises 750 free instance hours per workspace per month, with separate bandwidth and build-minute quotas. Neon Free also has compute, storage and transfer limits (see the official plan link above) and scales to zero after inactivity. Groq and Gemini apply model-specific request and token quotas. A running job can be interrupted by a restart. Opening an unfinished run resumes queue processing and an expired worker lease marks an abandoned run failed. The owner can rerun it. No paid worker or persistent disk is required.

## Environment variables

| Variable | Where to get it / behavior |
| --- | --- |
| `DJANGO_SECRET_KEY` | Generate a long random value locally or use Render's generated secret. Required. |
| `DJANGO_DEBUG` | Optional. Defaults to false. Render always disables debug. |
| `DATABASE_URL` | Neon **Connect** dialog. Blank uses SQLite locally. Required on Render. Remote PostgreSQL requires TLS. |
| `HIVORA_OWNER_USERNAME` | Choose the single allowed Django username. Required for login and bootstrap. |
| `HIVORA_OWNER_PASSWORD` | Choose a unique password in a password manager. Used only to create the owner. Remove it after bootstrap. |
| `GROQ_API_KEY` | Create in Groq Console. Optional if Gemini is configured. |
| `GEMINI_API_KEY` | Create in Google AI Studio. Optional if Groq is configured. |
| `GROQ_MODEL` | Optional allowlisted model ID from Groq docs. Default `openai/gpt-oss-20b`. |
| `GEMINI_MODEL` | Optional allowlisted model ID from Gemini docs. Default `gemini-3.5-flash-lite`. |
| `ALLOWED_HOSTS` | Comma-separated hostnames you control, without schemes or ports. Local loopback is the default. Render's service hostname is added automatically. |
| `CSRF_TRUSTED_ORIGINS` | Optional comma-separated full HTTPS origins for extra trusted domains. Same-origin requests need no entry. |
| `VITE_API_URL` | Frontend build setting, defaults to `/api`. Keep it same-origin. Never put secrets in `VITE_` variables. |
| `PYTHON_VERSION`, `NODE_VERSION` | Runtime versions pinned in the Blueprint. Render reads these at build time. |
| `RENDER`, `RENDER_EXTERNAL_HOSTNAME`, `PORT` | Set by Render automatically. Do not set locally. |
| `DJANGO_SETTINGS_MODULE` | Set automatically by Django entry points to `hivora.settings`. |
| `CHROMIUM_PATH` | Optional test-only path to an installed Chromium executable. Normally Playwright manages the browser. |

The backend accepts `openai/gpt-oss-120b` and `gemini-3.8-flash` as alternative allowlisted model IDs. A provider may reject a model when its free quota or availability changes. Restart the service after changing environment settings.

## Using the workspace

- Enter a goal and select **Execute Workflow**, or press **Ctrl+Enter**.
- Drag nodes, pan the canvas, zoom or fit the view. The theme menu offers Dark, Light, Purple, Ocean and Sunset.
- Open **Executions** to search or filter history, load a run, rerun it or delete a completed run.
- Open **Agents** to edit prompts, models and enabled flags or add a custom agent. Built-in slugs remain stable. Disabled agents stay visible in historical runs.
- Inspect task outputs and record approval decisions. **Esc** closes open menus or panels.

The Django admin at `/admin/` provides read-only inspection for the owner. Use the workspace to manage agents and history. For a local password reset, run `python manage.py changepassword <owner-username>` in the activated backend environment. Existing owner credentials and edited prompts are preserved on redeploy.

The planner validates up to eight tasks, retries invalid JSON once and falls back to logged keyword routing. Code and game tasks require a later review. A failed review gets one revision. The second failure marks the run failed. Provider requests have timeouts, bounded retries and fallback. Free quotas can be exhausted during a multi-agent run.

## API

All endpoints require the owner session except the health and session bootstrap endpoints and login. For writes use the latest session CSRF token in `X-CSRFToken` and keep the browser's session cookie.

| Method | Endpoint |
| --- | --- |
| GET | `/api/health/`, `/api/auth/session/` |
| POST | `/api/auth/login/`, `/api/auth/logout/` |
| GET | `/api/agents/`, `/api/agents/{slug}/`, `/api/agents/manage/` |
| POST | `/api/agents/manage/` |
| PATCH | `/api/agents/manage/{slug}/` |
| GET, POST | `/api/runs/` (GET supports search, status, offset and limit) |
| GET, DELETE | `/api/runs/{id}/` (delete terminal runs only) |
| POST | `/api/runs/{id}/rerun/` |
| POST | `/api/approvals/{id}/approve/`, `/api/approvals/{id}/reject/` |

## Verification

From `backend` with the environment activated and configured

```sh
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test
python scripts/check_sqlite_concurrency.py
```

From `frontend`

```sh
npm run build
npm run test:types
npx playwright install chromium
npm test
```

Backend tests mock provider calls. Browser tests use a mock API. The concurrency check uses a disposable SQLite database. PostgreSQL tests require a disposable database role that can create and drop a test database.

To smoke-test the same production static URL layout locally on Linux or macOS, run `bash build.sh` and `bash start.sh` from the project root with the backend virtual environment active and local environment configured. Visit `http://localhost:8000`. The startup command binds all interfaces for Render, so use a trusted development network or use `runserver 127.0.0.1:8000` locally.

## Limits and roadmap

Agents produce text from supplied context. They cannot inspect a repository, browse the web or run tests. A reviewer verdict covers the provided text. Provider costs are not measured. Approval decisions have no external effects. Login throttling is local to the process and resets on restart.

Future work includes durable workers, streaming events, per-run token accounting, stronger audit records and a permissioned tool layer with explicit approval controls.
