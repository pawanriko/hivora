#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
python -m pip install -r backend/requirements.txt
(
    cd frontend
    unset DJANGO_SECRET_KEY DATABASE_URL GROQ_API_KEY GEMINI_API_KEY HIVORA_OWNER_PASSWORD
    export VITE_API_URL=/api
    npm ci --include=dev
    npm run build -- --base=/static/app/
)
cd backend
python manage.py collectstatic --noinput --clear
