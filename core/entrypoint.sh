#!/usr/bin/env bash
set -euo pipefail

python manage.py migrate --noinput
if [[ "${DEMO_MODE:-false}" == "true" ]]; then
  python manage.py seed_demo
fi

gunicorn refund_desk.wsgi:application --bind 0.0.0.0:8000 --workers 2 --threads 2 --preload &
api_pid=$!
python manage.py run_worker &
worker_pid=$!

cleanup() {
  kill -TERM "$api_pid" "$worker_pid" 2>/dev/null || true
  wait "$api_pid" "$worker_pid" 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 0' TERM INT
wait -n "$api_pid" "$worker_pid"
