# Hivora v0.16.0 — free deployment & launch checklist

Hivora is a **multi-user** AI workflow workspace, live at
<https://hivora.onrender.com>. Anyone can sign up (public signup, no invite),
but **runs use each user's own free AI provider key** (bring-your-own-key):
server environment keys belong to the owner only, and a new member must add
an OpenRouter, Groq or Gemini key during onboarding / in Connectors before
their first run. Free keys are available from all three providers; OpenRouter
is the recommended default.

Keep every service on its free plan; if a signup or upgrade asks for a
payment card, stop. Availability and account eligibility vary; quotas and
model IDs can change. Never enable paid billing just to make a check pass,
and never put secrets in Git or chat — enter them only in Render.

## 1. Prepare the source locally

- [ ] Work from the repository root (it contains `render.yaml`, `build.sh`,
  `start.sh`, `backend/`, and `frontend/`).
- [ ] Follow the README's local setup. Install dependencies, migrate, seed
  agents, bootstrap an owner, and build the frontend
  (`cd frontend && npm run build`). Run the backend and Playwright tests.
  Do not use live credentials in test commands.
- [ ] Make sure `.env`, SQLite databases, virtual environments, installed
  packages, test reports and credentials are not tracked. Only blank
  `.env.example` templates should be committed.
- [ ] Push/deploy only after explicit approval for that release.

## 2. Neon — database

1. Open [Neon Console](https://console.neon.tech/), sign up or sign in, and
   choose the **Free** plan (no billing upgrade or card).
2. In the Projects view, choose **New Project** / **Create project**. Name it
   `hivora`. Choose a region near the planned Render service if offered.
   Keep the initial database and role unless you have a reason to change them.
3. In the project dashboard choose **Connect**. Select the main/default
   branch, database, and role. Turn connection pooling off for the direct
   connection because Hivora performs migrations on startup. Copy the
   PostgreSQL connection string; retain its TLS options (including
   `sslmode=require`). This is your `DATABASE_URL`. Store it privately, not
   in Git or chat.
4. Confirm the project is Free on the
   [plan page](https://neon.com/docs/introduction/plans). Check usage
   periodically. Free compute, storage and transfer have limits, and
   inactive compute scales to zero.

## 3. Provider keys (owner's server keys — members bring their own)

These environment keys power **only the owner's** runs. Public members add
their own keys in the app (onboarding → Connect a provider, or Connectors);
their keys are stored encrypted per user and never shared. Set at least one
owner key; each is optional individually, leave unused ones blank.

1. **OpenRouter (recommended):** create a free key at
   <https://openrouter.ai/keys> and set it privately as `OPENROUTER_API_KEY`
   on Render. Default model `openrouter/free`; do not buy credits — free
   models only.
2. **Groq:** in [Groq Console → API Keys](https://console.groq.com/keys),
   sign in with a free account, create a key, and set it as `GROQ_API_KEY`.
   Leave the account on the free tier.
3. **Gemini:** in [Google AI Studio → API keys](https://aistudio.google.com/apikey),
   create a key for an eligible free-tier project, without attaching
   billing. Set it as `GEMINI_API_KEY`.
4. Use currently available free model IDs (see the
   [Groq rate limits](https://console.groq.com/docs/rate-limits) and
   [Gemini pricing](https://ai.google.dev/gemini-api/docs/pricing) pages).
   Defaults are `openrouter/free`, `openai/gpt-oss-20b` and
   `gemini-3.5-flash-lite`. If one is unavailable, the README lists
   alternative supported IDs. Do not select a paid model/account; the
   allowlist is not a billing guarantee.

## 4. Public signup, recovery codes & OAuth

- **Public signup is on.** Anyone can create a username/password account
  from the landing page; each user sees only their own data, and the agent
  catalogue is read-only for non-owners (only the owner can enable, edit or
  add agents).
- **Recovery codes:** password signup shows a one-time recovery code —
  members must save it. It is the password-reset path if they forget their
  password (Forgot password → username + recovery code + new password; a
  fresh code is issued each time). Members can regenerate it from the
  profile menu. The owner account does not use recovery codes.
- **Google sign-in (public, optional):** Google Cloud Console → APIs &
  Services → Credentials → OAuth client ID (Web application), External
  audience. Authorized redirect URI — exactly:
  `https://hivora.onrender.com/api/auth/oauth/google/callback/`
  Then set on Render: `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, and
  `HIVORA_OWNER_EMAIL` (the owner's Google email, so that account maps to
  the owner; everyone else gets their own member account). Until both
  client vars are set, the Google button stays disabled.
- **GitHub sign-in (public, optional):** GitHub Settings → Developer
  settings → OAuth Apps → New OAuth App. Authorization callback URL —
  exactly: `https://hivora.onrender.com/api/auth/oauth/github/callback/`
  Then set on Render: `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET`, and
  `HIVORA_OWNER_GITHUB_USERNAME` (the owner's GitHub username; everyone
  else gets their own member account). Until both client vars are set, the
  GitHub button stays disabled.
- **Account email (optional):** `EMAIL_HOST`, `EMAIL_PORT`,
  `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `EMAIL_USE_TLS` /
  `EMAIL_USE_SSL`, `DEFAULT_FROM_EMAIL` and `HIVORA_PUBLIC_BASE_URL` enable
  verification / password-reset email. Until `EMAIL_HOST` is set, those
  emails are dropped with a log warning and nothing breaks — recovery codes
  above remain the reset path.

## 5. Render — one free Web Service

### Blueprint method

1. Open [Render Dashboard](https://dashboard.render.com/), sign in, and
   choose **New → Blueprint**.
2. Connect the Git provider and choose the repository and branch containing
   `render.yaml` at the root.
3. Give the Blueprint a name, review the proposed resources, and confirm
   **one web service**, `hivora`, Python runtime, **Free** plan. Do not
   accept any paid resource, additional disk, database or worker.
4. Enter the prompted environment variables privately: `DATABASE_URL` from
   Neon; `HIVORA_OWNER_USERNAME`; `HIVORA_OWNER_PASSWORD` (at least 12
   characters, Django password validators apply); whichever owner provider
   keys you have (§3); and the optional OAuth/email vars (§4) — leave any
   you are not using blank.
5. Render generates `DJANGO_SECRET_KEY`. The Blueprint pins Python and Node
   and sets `DJANGO_DEBUG=false`. Render supplies its own hostname; extra
   hostnames/origins are unnecessary on the default HTTPS domain.
6. Review the Free plan, then **Deploy Blueprint** / **Apply** only when you
   want to deploy. Do not add a payment method. Watch build/startup logs.

### Manual Web Service method (alternative)

1. **New → Web Service**, connect the repo, select the branch, name and
   region, choose **Python** runtime.
2. Leave Root Directory empty (repository root). Build Command:
   `bash build.sh`; Start Command: `bash start.sh`. Choose **Free**.
3. In Environment add the same settings as the Blueprint. Generate a strong
   `DJANGO_SECRET_KEY` (Render's generator if offered), set
   `PYTHON_VERSION=3.12.16`, `NODE_VERSION=24.24.0`, `DJANGO_DEBUG=false`,
   `DATABASE_URL`, owner username/password, owner provider keys, and any
   optional OAuth/email vars. Do not put secrets in `VITE_API_URL` or other
   Vite variables.
4. In Advanced/Health Check, set **Health Check Path** to `/api/health/`.
   Use the default Render HTTPS URL. Only if you later add your own domain,
   set explicit `ALLOWED_HOSTS` (hostnames) and `CSRF_TRUSTED_ORIGINS`
   (full HTTPS origins) — and update the OAuth redirect URIs in §4 to match.
5. Confirm Free, then **Deploy Web Service** / **Create Web Service**. Do
   not use a paid pre-deploy command.

## 6. Validate after deploy

`build.sh` installs pinned Python + locked npm dependencies, builds React
with same-origin `/api`, and runs Django collectstatic. `start.sh` migrates
(including the OAuth/member-agent migrations), seeds missing agents without
overwriting edits, bootstraps the owner if absent, and starts Gunicorn
(one worker / four threads) on Render's port. WhiteNoise serves the built
app. Migrations intentionally run at startup; no paid pre-deploy step.

- [ ] Wait for a successful build/start. Open
  <https://hivora.onrender.com> — the public landing page should appear,
  stating Hivora is free with your own free provider key.
- [ ] Open `/api/health/` anonymously. Expect HTTP 200, e.g.
  `{"status":"ok","version":"0.16.0","db":true}`
  (flags reflect which **owner** keys are set). HTTP 503 with
  `"status":"degraded","db":false` means the DB is unavailable. Health does
  not check provider validity.
- [ ] Owner: sign in, open Providers, and check the configured provider
  **once**. Verify model, elapsed time, reported tokens or “not reported,”
  and any safe error code/status. This consumes one small real request.
- [ ] Owner run: enter a small harmless goal, e.g. “Write three bullet
  notes explaining database normalization.” Execute once, watch live task
  updates, check token counts, and download JSON and Markdown.
- [ ] **Public member flow (the launch check):** in a private window, sign
  up as a new member, save the recovery code, finish onboarding, and add a
  free key via the “Get a free OpenRouter key” link (or Groq/Gemini).
  Confirm the key tests OK, the tour's Agents step says *browse* (not
  enable/edit/add), and a first run completes. Also confirm the member sees
  only their own runs/automations, and that running **without** a key shows
  the friendly “Add a free provider key…” message with a Connectors button
  (not raw `missing_key` jargon).
- [ ] If OAuth vars are set: test Google and GitHub sign-in with the owner
  account **and** a separate member account. If they are not set, confirm
  both buttons are disabled with no error.
- [ ] Recovery: sign out, use Forgot password with the member's recovery
  code, set a new password, and save the newly issued code.
- [ ] Create/run one automation as the member; check Audit log shows only
  that member's activity.
- [ ] After initial owner bootstrap, remove `HIVORA_OWNER_PASSWORD` from
  the Render environment; existing credentials remain hashed in the DB.
  Keep the username, secret key, DB URL, and chosen provider keys.
- [ ] Monitor Render/Neon free quotas and provider rate limits. Never
  upgrade or attach a card to bypass quotas.

## 7. Render free-tier sleep — set expectations

- The free web service **spins down after ~15 minutes without inbound
  traffic**; the next visit cold-starts and can take around a minute
  (landing page and first API call are slow, then normal). This is
  expected, not an outage — check `/api/health/` before debugging.
- **Scheduled automations only fire while the service is awake.** A daily
  automation set for a time when nobody has visited recently may run late
  (on next wake) or be missed for that slot. Tell members schedules are
  best-effort on free hosting; a keep-warm ping is optional and trades
  free-tier hours, so only add one deliberately.
- Restarted/interrupted jobs can fail; expired leases are recorded as
  failed rather than silently replayed. Open an unfinished run to resume
  queue processing; rerun explicitly if needed.

Official references: [Render Blueprints](https://render.com/docs/blueprint-spec),
[Free web services](https://render.com/docs/free),
[Health checks](https://render.com/docs/health-checks),
[Neon plans](https://neon.com/docs/introduction/plans),
[Neon connection strings](https://neon.com/docs/connect/connect-from-any-app).
Dashboard wording may vary. Stop if the no-card route is not available for
your account.
