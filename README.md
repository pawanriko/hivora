# Hivora

Hivora is a multi-user AI workflow workspace. An Orchestrator plans a goal, specialist agents produce text in parallel waves, and a Code Reviewer checks implementation proposals. The canvas shows progress, and each user can inspect results and record approval decisions.

## Getting started

Visitors see interactive examples at `/`. Sign in or create an account to open your private workspace. The interface uses American English. Chat accepts English and Hinglish input. Loading placeholders and short transitions respect reduced-motion preferences.

### Crew templates

Open **Crew templates** from an empty workflow canvas or Automations. Preview the example goal and agents for Blog writer, Research, Code review, Social media, Study notes or Daily Website Builder. **Clone crew** saves a private automation (manual, except Daily Website Builder, which is daily at 09:00 IST). Edit the goal and choose **Run now** or set a schedule. Cloning makes no model call.

### Kai Builder

**Kai Builder** (agent slug `kai-builder`) builds real websites and small apps — ek complete single-file HTML website, preview ke saath — powered by [Kai AI](https://kai-ai-02i0.onrender.com), Pawan's own AI assistant. Ask in Chat ("Ek website banao mere cafe ke liye") to build now, or schedule it ("Roz ek fresh website banao") as a daily automation; the **Daily Website Builder** crew template does the same. Kai builds run on Kai's server keys, so no provider key is needed for a Kai-only run; public users get 10 Kai builds per day (the owner is unlimited). The generated HTML is stored as a task artifact (`artifact: {kind: "html", html}` in the run detail) and is only rendered in a sandboxed preview (`sandbox="allow-scripts"` with an opaque origin — no access to Hivora's session, storage or navigation) in the run summary, run trace and the chat run card, with a larger-preview dialog and an HTML download. Server setup: set the same `KAI_SERVICE_TOKEN` value in both the Hivora and Kai Render services (`KAI_BASE_URL` defaults to `https://kai-ai-02i0.onrender.com`); until then Kai builds fail with a clear setup message for the owner.

Authenticated clients can list `GET /api/templates/` and send `POST /api/templates/{slug}/clone/` with an empty JSON object. To retry a request safely, send the same UUID in `idempotency_key` for that copy.

### Webhooks

1. Open **Automations → Webhook → Create webhook** on a saved automation. Save the URL and one-time token separately in your sending app’s secret store.
2. With the automation enabled, send a POST over HTTPS. The following example reads both values from the local environment.

```sh
curl --fail-with-body -X POST "$HIVORA_WEBHOOK_URL" \
  -H "Authorization: Bearer $HIVORA_WEBHOOK_TOKEN" \
  -H 'Content-Type: application/json' --data '{}'
```

3. A 202 response means queued. Review **Executions** in the issuing workspace for the result. Each successful delivery starts a new run using that workspace’s agents and credentials. It leaves the schedule unchanged. Only an empty body or `{}` is accepted, with no query parameters.
4. **Rotate token** invalidates the old token and keeps the URL. **Remove webhook** revokes access. Treat the token as permission to use your provider quota. Never put it in a URL, chat, or log.

Session clients use GET, POST and DELETE at `/api/automations/{id}/webhook/` to inspect, issue or rotate, and revoke access. Writes require CSRF. The public trigger accepts only its own bearer credential. Invalid credentials return 404, a blocked or disabled automation returns 409, and deliveries above 10 per webhook per 60-second window return 429.

### Run limits

Set optional limits on a workflow or a saved automation. Manual, scheduled and webhook runs snapshot the automation limits. A fresh rerun keeps its original limits. To use the API, pass `token_limit` as a positive integer and/or `cost_limit_usd` as a positive decimal. Cost limits require a positive `usd_per_million`, your own blended USD estimate per million prompt and completion tokens. Use null to clear a limit. The default rate is zero for free-tier use.

For example, 2,500 reported tokens at $2 per million cost an estimated $0.005. Reports use the saved rate even if you change it later. This is a planning estimate. Only your provider knows the actual bill. A capped run checks reported usage between calls, stops when it reaches the threshold and stops if usage cannot be determined. A request already in flight can exceed the limit before the provider reports usage. Provider settings and model selection remain unchanged.

### Approval gates, trace and retry

Choose specialist steps in an automation and mark those that need review. `approval_steps` contains the selected specialist slugs. A paused run releases the worker. Open it in Executions, review the instruction and approve, edit and approve, or reject. Rejecting ends the run. A gate approval resumes work inside Hivora. The separate final action proposals remain records only.

Open **Run trace** for a timeline of task instructions, outputs, elapsed times, provider usage and estimated cost. The orchestrator groups planning and synthesis. Missing receipts remain unknown. A step can include more than one call.

When a failed step offers retry, correct the cause first. Retry reuses the existing run, completed work, approvals and accumulated usage. A fresh rerun starts a separate run. The API accepts an empty JSON object at `POST /api/runs/{id}/tasks/{task_id}/retry/` for an eligible task. An approval may include an edited `instruction` in the POST body.

## Architecture

```text
Browser · React canvas
       │ same-origin session + CSRF
       ▼
Django REST API ── WhiteNoise ── built React assets
       │
       ├── PostgreSQL (Neon) or local SQLite
       │     runs, tasks, token receipts (aggregates), approvals, audit, sessions
       │
       └── leased background thread
              Orchestrator → specialists → reviewer → summary
                     OpenRouter → Gemini → Groq (unless explicitly selected)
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

## Google and GitHub signup and sign-in (v0.11.0)

Anyone can sign in with either configured provider. The first sign-in creates a member account without a usable password. Return with the same provider. Google requires a verified email and uses its stable subject ID. GitHub uses the numeric account ID and works with private email. Hivora ignores GitHub profile emails. If a Google email matches an existing account, use the original sign-in method. Hivora refuses automatic linking.

Members have separate built-in agent copies, workflows, runs, automations and saved keys. Existing agent rows remain in the owner workspace. Member automations that referenced a custom owner agent need a replacement step.

Keep the active staff or superuser account, `HIVORA_OWNER_USERNAME` and both existing owner identifiers unchanged. The owner email and GitHub username select that workspace on first login. Confirm both values still belong to the owner before rollout. The first successful owner login pins each provider ID. A different ID cannot subsequently claim that workspace by reusing the same name or email.

### Google

1. In [Google Cloud Console](https://console.cloud.google.com/), select or create a project. Open **Google Auth Platform → Branding → Get started** if prompted. Enter Hivora, a support email and a developer contact email.
2. Under **Audience**, choose **External** and publish to **In production** for public access. Testing mode can restrict sign-in to test users.
3. Under **Data Access**, select the basic OpenID, email and profile scopes (`openid`, `userinfo.email`, `userinfo.profile`).
4. Go to **Clients → Create client → Web application**. Name it Hivora. Under **Authorized redirect URIs**, add exactly the following URL, including the final slash.

   `https://hivora.onrender.com/api/auth/oauth/google/callback/`

5. Click **Create**. Copy the client ID and secret directly into Render. No JavaScript origin is required for this server-side flow.

### GitHub

1. Open [Developer settings → OAuth Apps → New OAuth App](https://github.com/settings/applications/new). Set **Application name** to Hivora and **Homepage URL** to `https://hivora.onrender.com/`.
2. Set **Authorization callback URL** to exactly the following URL. Leave Device Flow off.

   `https://hivora.onrender.com/api/auth/oauth/github/callback/`

3. Click **Register application**, copy the Client ID, then click **Generate a new client secret**. Copy the secret directly into Render.

### Render and verification

Open **Render Dashboard → Hivora web service → Environment → Edit**. Set the client ID and secret for each provider. Owner identifiers are optional for public signup. Keep secrets out of Git, frontend variables, screenshots and chat.

| Variable | Value |
| --- | --- |
| `GOOGLE_CLIENT_ID` | Google Web application client ID |
| `GOOGLE_CLIENT_SECRET` | Secret for that Google client |
| `HIVORA_OWNER_EMAIL` | Exact verified email returned by the owner's Google account |
| `GITHUB_CLIENT_ID` | GitHub OAuth App client ID |
| `GITHUB_CLIENT_SECRET` | Secret generated for that OAuth App |
| `HIVORA_OWNER_GITHUB_USERNAME` | Owner's GitHub login without @, not the display name or email |

Choose **Save and deploy** and wait for the deployment to go live. In a private window, open [the session endpoint](https://hivora.onrender.com/api/auth/session/). Each configured provider should be `true` under `oauth`. This checks client credential presence only. To verify the credentials, open the home page, sign in with the owner account, check **Profile → Owner**, then sign out and repeat for the other provider.

If disabled, check for missing or blank values. If sign-in fails, check the exact HTTPS callback, client pairing, test audience and owner identity. Start again in the same browser within ten minutes. Update owner settings before relinquishing a GitHub username or email address since another person may later claim it.

## Password recovery for members

Save the one-time code shown at signup in a password manager. Existing members can choose **Profile → Regenerate recovery code** while signed in. Generating a code invalidates the previous one.

Choose **Forgot password?** at sign-in, enter your username and code, then enter and confirm a new password. Save the replacement code and sign in again. Only the code hash is stored.

Email is a second recovery path. An email address is required at signup and must be unique; a verification link valid for 3 days is emailed, and **Forgot password? → Email me a reset link** emails a 1-hour reset link to the address on file. The reset request always shows the same message whether or not the account exists. Verification is a soft gate: unverified accounts are not locked out, they just see a banner with a resend option. Existing accounts without an email keep working and can add one from that banner. Both flows need the `EMAIL_*` SMTP env vars above to actually deliver; until they are set, mail is dropped with a log warning and the recovery code remains the working path. Without a working session, password, code or email on file, there is no self-service recovery.

## Deploy to Render and Neon

Follow [DEPLOY-CHECKLIST.md](DEPLOY-CHECKLIST.md) for the exact free-tier setup, a manual Web Service alternative, and verification steps. The repository root must contain `render.yaml`, `build.sh`, and `start.sh`. Use a Neon direct TLS connection string because startup runs migrations. Render builds static assets, then starts the single Gunicorn process after migrations, create-only agent seeding and owner bootstrap. No external deployment or account creation is performed by Hivora.

Render Free spins down after 15 minutes without inbound traffic. The first request after idle takes about 17 seconds on this deployment and can take longer. To keep it warm during active hours, configure an external uptime monitor to GET `https://hivora.onrender.com/api/health/` every 10 minutes. This consumes Render instance hours and Neon compute. For continuous availability, use an always-on instance. Its filesystem is ephemeral. Render advertises 750 free instance hours per workspace per month, with separate bandwidth and build-minute quotas. Neon Free also has compute, storage and transfer limits (see the official plan link above) and scales to zero after inactivity. Health probes query the database while the service is awake and can consume Neon compute quota. Groq and Gemini apply model-specific request and token quotas. A running job can be interrupted by a restart. Opening an unfinished run resumes queue processing and an expired worker lease marks an abandoned run failed. The owner can rerun it. No paid worker or persistent disk is required.

## Environment variables

| Variable | Where to get it / behavior |
| --- | --- |
| `DJANGO_SECRET_KEY` | Generate a long random value locally or use Render's generated secret. Required. |
| `DJANGO_DEBUG` | Optional. Defaults to false. Render always disables debug. |
| `DATABASE_URL` | Neon **Connect** dialog. Blank uses SQLite locally. Required on Render. Remote PostgreSQL requires TLS. |
| `HIVORA_OWNER_USERNAME` | Choose the single allowed Django username. Required for login and bootstrap. |
| `HIVORA_OWNER_PASSWORD` | Choose a unique password in a password manager. Used only to create the owner. Remove it after bootstrap. |
| `GROQ_API_KEY` | [Groq Console](https://console.groq.com/keys) · free tier. |
| `GEMINI_API_KEY` | [Google AI Studio](https://aistudio.google.com/apikey) · use a Gemini-enabled key with free quota. |
| `GROQ_MODEL` | Optional allowlisted model ID from Groq docs. Default `openai/gpt-oss-20b`. |
| `GEMINI_MODEL` | Optional allowlisted model ID from Gemini docs. Default `gemini-3.5-flash-lite`. |
| `OPENROUTER_API_KEY` | [OpenRouter](https://openrouter.ai/keys) · use free models. |
| `OPENROUTER_MODEL` | Optional free model: `openrouter/free` (default) or any `:free` variant. Paid IDs are rejected. |
| `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` | Google OAuth web client. Enables Continue with Google. |
| `HIVORA_OWNER_EMAIL` | Owner Google email (must be verified by Google). Also the owner's password-reset address when no email is stored on the owner account. |
| `GITHUB_CLIENT_ID` / `GITHUB_CLIENT_SECRET` | GitHub OAuth app. Enables Continue with GitHub. |
| `HIVORA_OWNER_GITHUB_USERNAME` | Owner GitHub username. |
| `EMAIL_HOST` | SMTP server for verification / password-reset email, e.g. `smtp.gmail.com`. Unset: mail is printed to the console locally and dropped with a log warning in production; signup and recovery codes still work. |
| `EMAIL_PORT` | SMTP port. Defaults to 587 (STARTTLS) or 465 when `EMAIL_USE_SSL=true`. |
| `EMAIL_HOST_USER` / `EMAIL_HOST_PASSWORD` | SMTP login. For Gmail use an app password, set only in the host's env settings, never in chat or code. |
| `EMAIL_USE_TLS` / `EMAIL_USE_SSL` | STARTTLS (default true) or implicit SSL. Set at most one. |
| `DEFAULT_FROM_EMAIL` | From address for account email. Defaults to `EMAIL_HOST_USER`. |
| `HIVORA_PUBLIC_BASE_URL` | Optional public origin for emailed links, e.g. `https://hivora.onrender.com`. Defaults to the request host. |
| `KAI_BASE_URL` | Kai AI service origin for Kai Builder. Defaults to `https://kai-ai-02i0.onrender.com`. |
| `KAI_SERVICE_TOKEN` | Shared secret for Kai's service endpoint. Set the same value in both the Hivora and Kai Render services; never in chat or code. Unset: Kai builds fail closed with a setup message. |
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
- Drag nodes, pan the canvas, zoom or fit the view. The theme menu offers Dark, Light, Purple, Ocean, Sunset and Mono (black/grey/white).
- Open **Executions** to search or filter history, load a run, rerun it or delete a completed run.
- Open **Agents** to edit prompts, models and enabled flags or add a custom agent. Built-in slugs remain stable. Disabled agents stay visible in historical runs.
- Open **Providers** to run an explicit one-shot diagnostic on Groq, Gemini or OpenRouter.
- Open **Automations** to create/edit/delete saved workflows (name, goal, ordered agent steps, provider/model, manual/hourly/daily/weekly trigger, enabled) and run them now. Scheduled automations fire when the service is awake; on free hosting that may be after the exact time. `python manage.py run_due_automations` enqueues due ones. Open **Audit log** for recent recorded actions.
- Open **Chat** to describe work in plain English/Hinglish ("Roz tech news ka summary banao, naam Daily Tech rakho") and get an automation created, then keep chatting to edit it (rename, reschedule, disable, enable, add or remove agents, change the goal) or pick an existing automation to edit. With a provider key configured the Groq → Gemini → OpenRouter chain parses the instruction; without one a deterministic local keyword parser does, and every reply is labeled with the mode used. Unclear instructions get a clarifying question instead of a guess. Paid models and credential-looking text are rejected.
- Inspect task outputs and token counts, download the selected run as JSON or Markdown, and record approval decisions. **Esc** closes open menus or panels.

The Django admin at `/admin/` provides read-only inspection for the owner. Use the workspace to manage agents and history. For a local password reset, run `python manage.py changepassword <owner-username>` in the activated backend environment. Existing owner credentials and edited prompts are preserved on redeploy.

The planner validates up to eight tasks, retries invalid JSON once and falls back to logged keyword routing. Code and game tasks require a later review. A failed review gets one revision. The second failure marks the run failed. Provider requests have timeouts, bounded retries and fallback. Free quotas can be exhausted during a multi-agent run.

## Phase 5: live operation

### Provider diagnostics

In the activated backend environment:

```sh
python manage.py smoke_provider --provider auto
python manage.py smoke_provider --provider groq
python manage.py smoke_provider --provider gemini
python manage.py smoke_provider --provider openrouter
```

### Check every configured provider

One working key is enough to start. Enabled keys in **Connectors** take precedence over the owner's Render environment variables. Other accounts only use their own keys. Model and provider selections still take priority in workflows. Each run skips providers that already rejected authentication, including during planning. Free quotas vary by account and region.

After signing in, run this in the Hivora browser console to test your configured providers once each. The check consumes a small amount of quota and creates no run.

```js
const { csrfToken } = await fetch('/api/auth/session/').then(r => r.json())
const check = await fetch('/api/providers/smoke/', {
  method: 'POST',
  headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken },
  body: JSON.stringify({ provider: 'all' })
})
const report = await check.json()
console.table(report.providers ?? report)
```

An empty table means no accessible keys. Each row lists the key source, model, HTTP status and result. For `invalid-key`, replace the key at the reported source. For `access-denied`, check account permissions, key restrictions and region. For `quota` or `rate-limited`, check remaining credits and reset times. For `model-unavailable`, verify model access and the configured ID. Other errors such as `http_error` can indicate a rejected request. A generic HTTP 400 alone cannot establish model retirement. An `ok` confirms a small generation succeeded.

Each invocation independently makes at most **one** request, only to the selected provider, with a fixed small prompt and a 256-token output cap. Auto selects OpenRouter, then Gemini, then Groq, by configured key; it does not retry or switch providers after a failure. The owner-only Providers panel performs the same check. The JSON report includes the provider, allowlisted model, elapsed milliseconds, prompt/completion token counts (nullable), success boolean, safe error code/message and exact upstream HTTP status when available. Error bodies, model-generated text, request headers and credentials are not returned. A configuration failure makes no request. The command exits nonzero on failure. Smoke calls consume the provider's quota; they are not attributed to workflow runs. No automatic diagnostic runs on startup.

### Live updates

The canvas uses session-authenticated, bounded long polling. A cursor identifies the last run snapshot; the server responds on changes or after up to eight seconds. Only two concurrent requests may wait, leaving other request threads available. Under saturation or connection failures, the client backs off and falls back to ordinary detail polling. Updates include queued/working/finished statuses and completed task outputs, not token-by-token generation. Closing the browser does not cancel a run, but Render restarts can interrupt it.

### Token accounting

Groq counts come from `usage.prompt_tokens` and `usage.completion_tokens`; Gemini counts come from `usageMetadata.promptTokenCount` and `usageMetadata.candidatesTokenCount` (separately reported thoughts are not included). Hivora does not estimate counts or equate these fields with billing. Planning, repair, specialist work, reviewer retries, synthesis and reported usage on failed attempts/fallbacks contribute to task and run totals. The orchestrator accounts for planning and synthesis. If any receipt is unavailable, the relevant full count is null / **not reported**, and any reported subtotal is shown separately. Genuine zero is displayed as zero; historical runs have unknown usage. `usage_calls` counts logical invocations, not individual HTTP retries. A process crash may lose a response before the database transaction; expired runs mark affected totals unknown rather than pretending they are complete.

### Audit and exports

The newest-first Audit log tracks successful logins, run creation and terminal status, approval decisions, and agent creation/edits through Hivora. It stores event metadata, not secrets, goals, outputs or prompt text. Normal application and ORM update/delete paths are blocked; records survive run deletion. It is not a tamper-proof external ledger, and direct database administrators can still change it. Export buttons download the selected run's goal, statuses, timestamps, task instructions/outputs, approvals and nullable token totals as JSON or Markdown; Markdown fences untrusted text. Export is read-only.

The public health endpoint checks database connectivity and returns readiness plus booleans for key presence, without invoking AI. HTTP 503 means the database is unavailable; provider configuration does not prove a key is valid. Use the explicit smoke check for that.

## API

Workspace endpoints require a session. Administrative actions require the owner. For writes use the latest session CSRF token in `X-CSRFToken` and keep the browser's session cookie.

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
| GET | `/api/runs/{id}/events/?cursor={cursor}` (omit cursor for initial snapshot) |
| GET | `/api/runs/{id}/export/?format=json\|md` |
| POST | `/api/providers/smoke/` (JSON body: provider = all, auto, groq, gemini or openrouter) |
| GET, POST | `/api/automations/` |
| GET, PATCH, DELETE | `/api/automations/{id}/` |
| POST | `/api/automations/{id}/run/` |
| POST | `/api/automation-chat/` (JSON body: `message`, optional `automation_id` to edit; returns `reply`, `mode` = provider/local-parser, `action` = created/updated/clarify, `automation`, `changes`) |
| GET | `/api/audit/?limit=50&offset=0` |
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

Agents produce text from supplied context. They cannot inspect a repository, browse the web or run tests. A reviewer verdict covers the provided text. Provider-reported token counts are recorded, and cost estimates use the rate entered for the run. Missing usage remains unknown. Approval decisions have no external effects. Login throttling is local to the process and resets on restart.

Future work includes durable workers, token-level streaming, independently tamper-evident audit storage and a permissioned tool layer with explicit approval controls.


## Phase 6: OpenRouter, OAuth sign-in, automations, Mono theme

- **OpenRouter** is the third provider (Groq → Gemini → OpenRouter). Default model `openrouter/free`; any `:free` variant is allowed via `OPENROUTER_MODEL`, paid model IDs are rejected so credits cannot be spent by typo. Free models are rate-limited by OpenRouter.
- **Sign in** offers username/password plus Continue with Google / Continue with GitHub. OAuth uses authorization code + PKCE and single-use session state. A missing client ID or secret disables the corresponding button. Redirect URIs to register: `https://hivora.onrender.com/api/auth/oauth/google/callback/` and `https://hivora.onrender.com/api/auth/oauth/github/callback/`.
- **Automations** are saved workflows with full create/edit/delete, ordered agent steps (empty = Orchestrator plans), provider/model choice, trigger and enabled flag. Run now executes immediately; hourly/daily/weekly fire opportunistically when the service wakes or the Automations page is opened.
- **Mono** theme (black + grey + white), smaller zoom/theme controls, and a profile button with Sign out below it.

## Phase 7 — onboarding & connectors (v0.8.0)

- Animated H splash → login → name → personalization questions → provider
  connect → guided tour (skippable, replay from the profile menu).
- Provider connect: OpenRouter, Gemini and Groq (free) first, then
  "Add provider" (custom name + base URL + model + key), then Codex,
  ChatGPT, Cursor and Claude key cards. Keys are Fernet-encrypted at rest
  (derived from `DJANGO_SECRET_KEY`), write-only via the API, shown masked.
- Connectors page: plugins and MCP servers. HTTP MCP servers can be tested
  live (initialize + tools/list, public addresses only). Stdio servers are
  stored as configuration only — Hivora does not run local commands.

## v0.8.1 — bugfix release (22 Dec 2026)

- Saved in-app keys (OpenRouter/Gemini/Groq) are now actually used by chat,
  planning, automation runs and provider tests; server env keys are the
  fallback. Chain order matches the UI: OpenRouter → Gemini → Groq, and a
  provider/model choice moves that provider first. Every provider card has a
  prominent **Test key** button; saving a key auto-tests it and shows the
  result (model + latency, or the exact error) inline. Coding-tool and
  custom-provider keys are labeled stored-only.
- Automation delete works (inline confirmation), Run now no longer hijacks
  the create form, chat has a 150s timeout + idempotency key (no duplicates
  on retry), and daily/weekly automations support a time of day (IST) —
  chat understands "roz subah 9 baje".
- MCP test: pinned public IP (no DNS-rebinding/redirect SSRF),
  notifications/initialized sent, tools/list failure is an error, sanitized
  messages. Onboarding answers personalize planner/chat context. Optional
  `HIVORA_KEY_ENCRYPTION_SECRET` separates key encryption from
  `DJANGO_SECRET_KEY`; unreadable saved keys are flagged in the UI.

## v0.8.2 — inspection cleanup (24 Dec 2026)

- Ruff-clean backend: removed unused imports (`os` in automation chat, smoke
  and views; `urllib.request` in onboarding views) and sorted queue imports.
- The public health endpoint now reports the app `version`, single-sourced
  from `core.__version__` (also used as the MCP clientInfo version), so a
  live deployment can be verified after a push.

## v0.9.0 — public signup & multi-user workspaces (24 Dec 2026)

- Anyone can now create an account from the login page (username +
  password, rate-limited, Django password validators).
- Runs, automations and audit entries are scoped per user. Legacy owner rows are assigned
  to the owner account by migration.
- Server environment provider keys are owner-only: other accounts use
  their own saved keys from the Connectors page.
- Fix list from the v0.8.2 live test: opening a saved run no longer shows
  "Executing…", chat suggestion chips wrap, Automations/Connectors show a
  loading state instead of a false empty state, bigger minimap, clearer
  canvas text, sticky inspector tabs and form save bars, English connector
  copy, agent/provider helper text, relative audit timestamps.
