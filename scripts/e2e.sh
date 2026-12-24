#!/usr/bin/env bash
# Runs the browser tests against a server and database of their own. Needs PostgreSQL. Extra arguments go to Playwright.
#   scripts/e2e.sh                 build, prepare the data, run everything
#   KEEP=1 scripts/e2e.sh          use the data and build of the last run
set -euo pipefail
cd "$(dirname "$0")/.."
export DEBUG=1 REDIS_URL= POSTGRES_HOST="${POSTGRES_HOST:-localhost}" POSTGRES_USER="${POSTGRES_USER:-hrms}" POSTGRES_PASSWORD="${POSTGRES_PASSWORD:-hrms}"
export POSTGRES_DB=hrms_e2e POSTGRES_PRACTICE_DB=hrms_e2e_practice DEMO_PASSWORD="${DEMO_PASSWORD:-demo-pass-2026}" MEDIA_ROOT="${TMPDIR:-/tmp}/hrms-e2e-files"
export PGPASSWORD="$POSTGRES_PASSWORD" API_PORT="${API_PORT:-8011}" WEB_PORT="${WEB_PORT:-4183}"
export API_URL="http://127.0.0.1:$API_PORT" E2E_URL="http://127.0.0.1:$WEB_PORT" SITE_URL="http://127.0.0.1:$WEB_PORT"
pg() { "$1" -h "$POSTGRES_HOST" -p "${POSTGRES_PORT:-5432}" -U "$POSTGRES_USER" "${@:2}"; }
if [ -z "${KEEP:-}" ]; then
  for db in "$POSTGRES_DB" "$POSTGRES_PRACTICE_DB"; do pg dropdb --if-exists --force "$db"; done
  pg createdb "$POSTGRES_DB"
  (cd backend && python manage.py migrate -v0)
  pg createdb -T "$POSTGRES_DB" "$POSTGRES_PRACTICE_DB"   # the same tables, still empty
  (cd backend && python manage.py setup_system && python manage.py seed_demo --size "${SIZE:-150}" -v0 && python manage.py seed_demo --size 60 --practice -v0 &&
    python manage.py shell -v0 -c "
from core.models import User
hr = User.objects.get(username='demo.hr_head')
User.objects.filter(is_active=True).update(password=hr.password)
User.objects.update(preferences={'tour': True})")
  (cd frontend && npx vite build --logLevel warn)
fi
trap 'kill $(jobs -p) 2>/dev/null || true' EXIT
(cd backend && exec python manage.py runserver "127.0.0.1:$API_PORT" --noreload) > "${TMPDIR:-/tmp}/hrms-e2e.log" 2>&1 &
(cd frontend && exec node_modules/.bin/vite preview --host 127.0.0.1 --port "$WEB_PORT" --strictPort --bypass-lock) > /dev/null 2>&1 &
# The same data once more in demo mode, where nobody types a password.
export DEMO_URL="http://127.0.0.1:$((WEB_PORT + 1))"
(cd backend && DEMO_MODE=1 CSRF_TRUSTED_ORIGINS="$DEMO_URL" SITE_URL="$DEMO_URL" exec python manage.py runserver "127.0.0.1:$((API_PORT + 1))" --noreload) > "${TMPDIR:-/tmp}/hrms-e2e-demo.log" 2>&1 &
(cd frontend && API_URL="http://127.0.0.1:$((API_PORT + 1))" exec node_modules/.bin/vite preview --host 127.0.0.1 --port "$((WEB_PORT + 1))" --strictPort --bypass-lock) > /dev/null 2>&1 &
for _ in $(seq 60); do curl -fs "$DEMO_URL/api/auth/state/" > /dev/null && break; sleep 0.5; done
for _ in $(seq 60); do curl -fs "$E2E_URL/api/auth/state/" > /dev/null && break; sleep 0.5; done
curl -fsS "$E2E_URL/api/auth/state/" > /dev/null || { echo "The test server did not start. See ${TMPDIR:-/tmp}/hrms-e2e.log"; exit 1; }
export E2E_MAIL="${TMPDIR:-/tmp}/hrms-e2e.log"
cd frontend && npx playwright test "$@"
