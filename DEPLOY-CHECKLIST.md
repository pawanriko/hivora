# Hivora Phase 5 — free deployment checklist

This is a manual guide, not a deployment receipt. Hivora has not been pushed or deployed by this phase. Keep every service on its free plan; if a signup or upgrade asks for a payment card, stop. Availability and account eligibility vary; quotas and model IDs can change. Never enable paid billing just to make a check pass.

## 1. Prepare the source locally

- [ ] Extract the ZIP. Open the inner `Hivora/` directory. It contains `render.yaml`, `build.sh`, `start.sh`, `backend/`, and `frontend/`.
- [ ] Follow the README's local setup. Install dependencies, migrate, seed agents, bootstrap an owner, and build the frontend. Run the backend and browser tests. Do not use live credentials in the test commands.
- [ ] Make sure `.env`, SQLite databases, virtual environments, installed packages, test reports and credentials are not tracked. Only blank `.env.example` templates should be committed.
- [ ] If you decide to deploy, create/connect a Git repository yourself and put the contents of the inner Hivora folder at its root. Push only after your own approval. No application approval record performs a push or deployment.

## 2. Neon — database

1. Open [Neon Console](https://console.neon.tech/), sign up or sign in, and choose the **Free** plan (no billing upgrade or card).
2. In the Projects view, choose **New Project** / **Create project**. Name it `hivora`. Choose a region near the planned Render service if offered. Keep the initial database and role unless you have a reason to change them.
3. In the project dashboard choose **Connect**. Select the main/default branch, database, and role. Turn connection pooling off for the direct connection because Hivora performs migrations on startup. Copy the PostgreSQL connection string; retain its TLS options (including `sslmode=require`). This is your `DATABASE_URL`. Store it privately, not in Git or chat.
4. Confirm the project is Free on the [plan page](https://neon.com/docs/introduction/plans). Check usage periodically. Free compute, storage and transfer have limits, and inactive compute scales to zero. Database health probes may keep compute awake while Render is awake.

## 3. Provider keys (at least one)

1. In [Groq Console → API Keys](https://console.groq.com/keys), sign in with a free account, create a key, and privately copy it as `GROQ_API_KEY`. Leave the account on the free tier.
2. In [Google AI Studio → API keys](https://aistudio.google.com/app/apikey), create a key for an eligible free-tier project, without attaching billing. Copy it privately as `GEMINI_API_KEY`.
3. Either provider is optional individually. Use the currently available free model IDs from the [Groq rate limits](https://console.groq.com/docs/rate-limits) and [Gemini pricing](https://ai.google.dev/gemini-api/docs/pricing) pages. The project defaults are `openai/gpt-oss-20b` and `gemini-3.5-flash-lite`. If those are unavailable, the README lists alternative supported IDs. Do not select a paid model/account. The allowlist is not a billing guarantee.

## 4. Render — one free Web Service

### Blueprint method

1. Open [Render Dashboard](https://dashboard.render.com/), sign in, and choose **New → Blueprint**.
2. Connect the Git provider and choose the repository and branch containing `render.yaml` at the root.
3. Give the Blueprint a name, review the proposed resources, and confirm **one web service**, `hivora`, Python runtime, **Free** plan. Do not accept any paid resource, additional disk, database or worker.
4. Enter the prompted environment variables privately: `DATABASE_URL` from Neon; a chosen `HIVORA_OWNER_USERNAME`; `HIVORA_OWNER_PASSWORD` (at least 12 characters, Django password validators apply); and the free provider keys you have. Set unused provider keys blank. If the form requires both keys, use the manual Web Service method instead and omit the unused provider.
5. Render generates `DJANGO_SECRET_KEY`. The Blueprint pins Python and Node and sets `DJANGO_DEBUG=false`. Render supplies its own hostname; extra hostnames/origins are unnecessary on the default HTTPS domain.
6. Review the Free plan and then choose **Deploy Blueprint** / **Apply** only when you want to deploy. Do not add a payment method. Watch the build and startup logs. The build does not require either provider key to make a request.

### Manual Web Service method (alternative)

1. In the dashboard choose **New → Web Service**, connect the repo, select the branch, name and region, and choose **Python** runtime.
2. Leave Root Directory empty (repository root). Enter Build Command: `bash build.sh`; Start Command: `bash start.sh`. Choose **Free** instance type.
3. In Environment add the same settings from the Blueprint. Generate a strong `DJANGO_SECRET_KEY` (use Render's generator if offered), set `PYTHON_VERSION=3.12.16`, `NODE_VERSION=24.24.0`, `DJANGO_DEBUG=false`, `DATABASE_URL`, owner username/password, and whichever provider keys you have. Optional model overrides use README's allowlist. Do not put secrets in `VITE_API_URL` or other Vite variables.
4. In Advanced/Health Check, set **Health Check Path** to `/api/health/`. Use the default Render HTTPS URL. Only if you later add your own domain, set explicit `ALLOWED_HOSTS` (hostnames) and `CSRF_TRUSTED_ORIGINS` (full HTTPS origins).
5. Confirm Free, then choose **Deploy Web Service** / **Create Web Service**. Do not use a paid pre-deploy command.

## 5. Check scripts and validate the app

The Blueprint invokes `build.sh` → installs pinned Python dependencies and locked npm dependencies, builds React with same-origin `/api`, and runs Django collectstatic. `start.sh` → migrates, seeds missing agents without overwriting edits, bootstraps the owner if absent, and starts Gunicorn with one worker/four threads on Render's port. WhiteNoise serves the built app. Migrations are intentionally in startup; no paid pre-deploy step.

- [ ] Wait for a successful build/start. Open your service's HTTPS URL; the sign-in page should appear.
- [ ] Open `/api/health/` anonymously. Expect HTTP 200 and `{"status":"ok","db":true,"groq_configured":true,"gemini_configured":false}` for only a configured Groq key (the flags reflect actual key presence). HTTP 503 with `db:false` means the DB is unavailable. Health does not check provider validity.
- [ ] Log in with the chosen owner credentials. On Providers, select the configured provider and click its check button **once**. Check model, elapsed time, reported tokens or “not reported,” and any safe error code/status. This consumes one small real request. Do not hammer the button.
- [ ] Enter a small harmless goal, e.g. “Write three bullet notes explaining database normalization.” Execute once, watch live task updates, check inspector/history token counts, and download JSON and Markdown.
- [ ] Inspect Audit log for the login, run creation and terminal event. Record an approval only if one exists and you intend to mark it; it cannot execute an external action.
- [ ] After initial bootstrap, remove `HIVORA_OWNER_PASSWORD` from the Render environment; existing credentials remain hashed in the database. Keep the username, secret key, DB URL, and chosen provider keys.
- [ ] Monitor Render and Neon free quotas and provider rate limits. Never upgrade or attach a card to bypass quotas. Render may spin down after 15 minutes without inbound traffic; a cold start can take around a minute. Restarted jobs can fail, and expired leases are recorded as failed rather than silently replayed. Open an unfinished run to resume queue processing; rerun explicitly if needed.

Official references: [Render Blueprints](https://render.com/docs/blueprint-spec), [Free web services](https://render.com/docs/free), [Health checks](https://render.com/docs/health-checks), [Neon plans](https://neon.com/docs/introduction/plans), [Neon connection strings](https://neon.com/docs/connect/connect-from-any-app). Dashboard wording may vary. Stop if the no-card route is not available for your account.


## Phase 6 additions (OpenRouter, OAuth, automations)

- [ ] Optional OpenRouter: create a free key at openrouter.ai/keys, set `OPENROUTER_API_KEY` on Render (never in Git/chat). Default model `openrouter/free`; do not buy credits for free models.
- [ ] Optional Google sign-in (External audience, In production): Google Cloud Console → APIs & Services → Credentials → OAuth client ID (Web application). Authorized redirect URI: `https://hivora.onrender.com/api/auth/oauth/google/callback/`. Set `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, and `HIVORA_OWNER_EMAIL` (your Google email) on Render.
- [ ] Optional GitHub sign-in: GitHub Settings → Developer settings → OAuth Apps → New OAuth App. Authorization callback URL: `https://hivora.onrender.com/api/auth/oauth/github/callback/`. Set `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET`, and `HIVORA_OWNER_GITHUB_USERNAME` on Render.
- [ ] Migrations including `0011_oauth_and_member_agents` run automatically in `start.sh` on deploy.
- [ ] After deploy, verify `/api/health/` shows `openrouter_configured`, test Google/GitHub sign-in with the owner and a separate member account, and create/run one automation.
