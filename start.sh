#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/backend"
python manage.py migrate --noinput
python manage.py seed_agents --create-only
python manage.py bootstrap_owner
exec gunicorn hivora.wsgi:application --bind "0.0.0.0:${PORT:-8000}" --workers 1 --threads 4 --timeout 120 --no-control-socket
