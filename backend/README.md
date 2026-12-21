# Hivora backend

See the [project README](../README.md) for setup, environment variables, API routes, free-tier links and limitations.

The main modules are

- `core/llm.py` for bounded Groq and Gemini text requests
- `core/planning.py` and `core/routing.py` for plan validation and fallback
- `core/executor.py` for parallel waves, review and synthesis
- `core/queue.py` for leased, single-active-run background execution
- `core/views.py` and `core/serializers.py` for the API

Run `python manage.py test` with a local Django secret configured. Tests mock provider calls. Run `python scripts/check_sqlite_concurrency.py` for a disposable file-backed SQLite concurrency check.

The local API is intended for loopback use. Hosted data access requires a Django staff session. For an approved hosted setup, configure a trusted same-origin proxy and CSRF, use a free PostgreSQL database with TLS, and run migrations and `seed_agents` before serving traffic.
