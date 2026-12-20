# Hivora · Phase 2

React, TypeScript and Vite workspace for the Phase 1 Django API. The archive includes the original backend files under `backend/` and the new UI under `frontend/`.

## Start the backend

Install Python 3.12. From the extracted `Hivora` folder, open a terminal.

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

**Both platforms**

```sh
python -m pip install -r requirements.txt
python -c "from pathlib import Path; import secrets; f=Path('.env'); f.open('x').write(Path('.env.example').read_text().replace('DJANGO_SECRET_KEY=', 'DJANGO_SECRET_KEY='+secrets.token_urlsafe(64)))"
python manage.py migrate
python manage.py seed_agents
python manage.py runserver 127.0.0.1:8000
```

The one-time command creates a random local Django secret and refuses to overwrite an existing `.env`. SQLite is the default. Leave provider keys blank. See `backend/README.md` for optional PostgreSQL and hosted configuration.

## Start the frontend

Open a second terminal in `Hivora`.

```sh
cd frontend
npm ci
npm run dev
```

Use Node 20.19+ in the 20.x series or Node 22.12+. Open [http://localhost:5173](http://localhost:5173). The development server proxies `/api` to Django on port 8000. The example goal is editable. Run **Execute Workflow**, inspect nodes, and use **Run summary** for the report and decisions.

## API configuration

The default API base is `/api`. To override it, create `frontend/.env.local` with `VITE_API_URL` set to the API origin or its `/api` base. Restart Vite after changing it. Every `VITE_` variable is public in the browser bundle. Keep secrets in the backend environment.

A direct cross-origin local demo requires the frontend origin to be allowed by the backend. Phase 1 permits `http://localhost:5173`. Hosted staff access requires a same-origin reverse proxy for `/api` and `/admin`, a Django staff session, HTTPS and matching backend allowed hosts. The UI sends the CSRF cookie value on same-origin writes. The development proxy handles `/api` only. The backend remains unchanged.

For a static build, run `npm run build`. Serve `frontend/dist/` with a same-origin `/api` reverse proxy. `npm run preview` serves the build locally on port 4173 with the same API proxy. Use a separately configured trusted reverse proxy for a hosted deployment.

## Workspace

- The canvas supports pointer and touch dragging, empty-space panning, pinch zoom, Ctrl+wheel zoom, fit, reset, and a recenterable minimap. Select a node to inspect it. Focus a node and use arrow keys to move it.
- Layouts, theme, and panel visibility persist in browser storage. Phone and desktop layouts are stored separately.
- Executions load historical runs, with additional pages available through **Load more**. Reports can be copied or downloaded as Markdown.
- Approve and Reject record the backend decision. Conflicts refresh the selected run. No external action is performed.

## Verification

```sh
cd frontend
npm run build
npm run test:types
npx playwright install chromium
npm test
```

Playwright runs against mocked API responses. Install the Chromium system dependencies required by Playwright if your OS needs them. To use an existing Chromium executable, set `CHROMIUM_PATH` for the test command.

The backend suite can be run from `backend/` with its virtual environment activated.

```sh
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test
```

The Phase 2 verification also exercised a live local Django server with the browser through the Vite proxy, including execution, approval, download, history and mobile navigation.

## Current limits

Phase 1 executes its mock planner synchronously and normally returns a completed snapshot. The frontend presents a clearly labeled **Replaying** wave animation for that snapshot. It polls the detail endpoint when the backend returns queued or running status. Real-time events and actual model calls remain future work.

Cost is shown as **N/A** because Phase 1 reports no model costs. The backend supplies no individual user ownership or live execution stream. Local demo access is anonymous. Hosted data access uses the existing staff session. No cloud deployment or paid service is required.
