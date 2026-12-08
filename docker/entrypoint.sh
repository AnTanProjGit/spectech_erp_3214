#!/usr/bin/env sh
# ==============================================================================
# SpecialTech AI ERP — Backend container entrypoint
# Default CMD ("serve"):
#   1. Validates FastAPI security settings (fail-fast in APP_ENV=production).
#   2. Waits for PostgreSQL to accept TCP/SQL connections.
#   3. Runs init_db.py --if-missing when meta.users is absent (if AUTO_INIT_DB=true).
#   4. Runs alembic upgrade head (if AUTO_MIGRATE_DB=true).
#   5. Starts uvicorn.
# Any other command (e.g. `python init_db.py --set-password`, `pytest`, `alembic`)
# is executed directly without restarting uvicorn.
# ==============================================================================
set -eu

if [ "${1:-serve}" != "serve" ]; then
    exec "$@"
fi

DB_WAIT_TIMEOUT="${DB_WAIT_TIMEOUT:-60}"
AUTO_INIT_DB="${AUTO_INIT_DB:-true}"
AUTO_MIGRATE_DB="${AUTO_MIGRATE_DB:-true}"
UVICORN_WORKERS="${UVICORN_WORKERS:-1}"
APP_HOST="${APP_HOST:-0.0.0.0}"
APP_PORT="${APP_PORT:-8000}"

# 1. Fail-fast config validation (e.g., JWT_SECRET_KEY >= 32, strong DB password in production)
python -c "from app.core.config import get_settings; s = get_settings(); s.validate_security_settings()"

# 2. Wait for PostgreSQL readiness and check whether schema is already initialized
SCHEMA_PRESENT="$(python - "$DB_WAIT_TIMEOUT" <<'PY'
import sys
import time
import os
from urllib.parse import unquote, urlparse

import psycopg
from app.core.config import get_settings

timeout = max(5, int(sys.argv[1]))
raw_url = get_settings().database_url.strip()
for prefix in ("postgresql+asyncpg://", "postgresql+psycopg://", "postgres://"):
    if raw_url.startswith(prefix):
        raw_url = "postgresql://" + raw_url[len(prefix):]
        break

parsed = urlparse(raw_url)
host = parsed.hostname or "db"
port = parsed.port or 5432
user = unquote(parsed.username) if parsed.username else "postgres"
password = unquote(parsed.password) if parsed.password is not None else ""
dbname = unquote((parsed.path or "").lstrip("/")) or "buildingmachinedb"

deadline = time.monotonic() + timeout
last_err = None
while time.monotonic() < deadline:
    try:
        with psycopg.connect(
            host=host,
            port=port,
            user=user,
            password=password,
            dbname=dbname,
            connect_timeout=5,
            sslmode=os.getenv("DB_SSLMODE", "disable"),
        ) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT to_regclass('meta.users')")
                row = cur.fetchone()
                print("yes" if (row and row[0] is not None) else "no")
                sys.exit(0)
    except psycopg.OperationalError as exc:
        last_err = exc
        msg = str(exc).lower()
        # Database does not exist yet on reachable server -> let init_db.py create it
        if "does not exist" in msg and dbname.lower() in msg:
            print("missing_db")
            sys.exit(0)
        time.sleep(2)

print(f"[entrypoint] PostgreSQL ({host}:{port}/{dbname}) unavailable after {timeout}s: {last_err}", file=sys.stderr)
sys.exit(1)
PY
)"

# 3. Primary initialization only if DB or meta.users does not exist yet
if [ "$AUTO_INIT_DB" = "true" ] && [ "$SCHEMA_PRESENT" != "yes" ]; then
    echo "[entrypoint] Initializing PostgreSQL schema and initial seed data..."
    python /app/backend/init_db.py --if-missing
fi

# 4. Idempotent Alembic migrations (0001 -> 0002 -> 0003 -> ...)
if [ "$AUTO_MIGRATE_DB" = "true" ]; then
    echo "[entrypoint] Running Alembic migrations (upgrade head)..."
    alembic -c /app/backend/alembic.ini upgrade head
fi

# 5. Start FastAPI under Uvicorn
TRUST_PROXY_LOWER="$(printf '%s' "${TRUST_PROXY_HEADERS:-false}" | tr '[:upper:]' '[:lower:]')"
if [ "$TRUST_PROXY_LOWER" = "true" ]; then
    exec uvicorn app.main:app \
        --host "$APP_HOST" \
        --port "$APP_PORT" \
        --workers "$UVICORN_WORKERS" \
        --proxy-headers \
        --forwarded-allow-ips="${FORWARDED_ALLOW_IPS:-127.0.0.1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16}" \
        --no-access-log
else
    exec uvicorn app.main:app \
        --host "$APP_HOST" \
        --port "$APP_PORT" \
        --workers "$UVICORN_WORKERS" \
        --no-access-log
fi
