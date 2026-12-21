# Hivora backend

See the [project README](../README.md) for setup, environment variables, API routes, free-tier links and limitations.

The main modules are

- `core/llm.py` for bounded Groq and Gemini text requests
- `core/planning.py` and `core/routing.py` for plan validation and fallback
- `core/executor.py` for parallel waves, review and synthesis
- `core/queue.py` for leased, single-active-run background execution
- `core/views.py` and `core/serializers.py` for the API

Run `python manage.py test` with a local Django secret configured. Tests mock provider calls. Run `python scripts/check_sqlite_concurrency.py` for a disposable file-backed SQLite concurrency check.

The local API is intended for loopback use. Data access requires the configured single-owner Django session, with CSRF protection for writes. The included Render configuration serves the frontend and API on one HTTPS origin, uses PostgreSQL with TLS, and runs migrations, create-only agent seeding and owner bootstrap before serving traffic.
