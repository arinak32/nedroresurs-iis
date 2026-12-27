#!/usr/bin/env bash
# Сквозные тесты на отдельном чистом стеке (порты 8180/8100, своя база) — рабочая база не затрагивается.
set -euo pipefail
cd "$(dirname "$0")/.."
export WEB_PORT=8180 API_PORT=8100 DEMO_HISTORY=0
export POSTGRES_USER=e2e POSTGRES_PASSWORD=e2e POSTGRES_DB=e2e JWT_SECRET=e2e-secret-e2e-secret-e2e-secret-e2e SEED_PASSWORD=e2e-pass-123
docker compose -p nedro-e2e up -d --build
trap 'docker compose -p nedro-e2e down -v' EXIT
for i in $(seq 1 60); do curl -sf http://localhost:8180/api/health >/dev/null && break; sleep 2; done
# отдельное окружение Python для тестов, чтобы не трогать системный
[ -d e2e/.venv ] || python3 -m venv e2e/.venv
e2e/.venv/bin/pip install -q -r e2e/requirements.txt
e2e/.venv/bin/python -m playwright install ${CI:+--with-deps} chromium
E2E_URL=http://localhost:8180 E2E_PASSWORD=$SEED_PASSWORD e2e/.venv/bin/python -m pytest e2e -v
