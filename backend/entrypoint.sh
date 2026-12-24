#!/bin/sh
# One image, five jobs: setup (tables and first data), web, worker, beat, cameras.
set -e
case "$1" in
  setup)
    python - <<'PY'
import os
import psycopg
name = os.environ.get("POSTGRES_PRACTICE_DB", "hrms_practice")
with psycopg.connect(host=os.environ.get("POSTGRES_HOST", "db"), port=os.environ.get("POSTGRES_PORT", "5432"), user=os.environ.get("POSTGRES_USER", "hrms"),
                     password=os.environ["POSTGRES_PASSWORD"], dbname=os.environ.get("POSTGRES_DB", "hrms"), autocommit=True) as c:
    if not c.execute("SELECT 1 FROM pg_database WHERE datname = %s", [name]).fetchone():
        c.execute(psycopg.sql.SQL("CREATE DATABASE {}").format(psycopg.sql.Identifier(name)))
PY
    python manage.py migrate --noinput -v1 & live=$!
    python manage.py migrate --noinput -v0 --database practice & practice=$!
    wait $live && wait $practice
    if [ "${DEMO_DATA:-0}" = 1 ] || [ "${DEMO_MODE:-0}" = 1 ]; then python manage.py seed_demo; fi   # with employees already there it adds nothing, except the days a demo missed
    python manage.py setup_system
    # Practice mode has its own invented people. It is filled once and can be reset by each user.
    python manage.py seed_demo --practice --size 90 -v0
    echo "Ready." ;;
  web) exec gunicorn config.wsgi:application --bind 0.0.0.0:8000 --workers "${WEB_WORKERS:-3}" --threads "${WEB_THREADS:-4}" --timeout 120 --worker-tmp-dir /dev/shm --access-logfile - ;;
  worker) exec celery -A config worker --loglevel INFO --concurrency "${WORKER_PROCESSES:-2}" ;;
  cameras)
    n="${CAMERA_PROCESSES:-1}"
    if [ "$n" = 1 ]; then exec python manage.py watch_cameras; fi
    # If one of them stops, all stop and the container starts again as a whole.
    exec bash -c 'trap "kill \$(jobs -p) 2>/dev/null; wait; exit 0" TERM INT; for i in $(seq "$1"); do python manage.py watch_cameras --part "$i/$1" & done; wait -n; kill $(jobs -p) 2>/dev/null; wait; exit 1' cameras "$n" ;;
  beat) exec celery -A config beat --loglevel INFO --schedule /tmp/celerybeat-schedule ;;
  *) exec "$@" ;;
esac
