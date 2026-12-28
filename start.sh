#!/bin/bash
# Starts Prep Forge on this computer only: http://localhost:3210
set -e
cd "$(dirname "$0")"
export API_PORT=8321
for p in 3210 $API_PORT; do
  if lsof -nP -iTCP:$p -sTCP:LISTEN >/dev/null 2>&1; then echo "Port $p is already in use. Is Prep Forge already running at http://localhost:3210 ?"; exit 1; fi
done
[ -x backend/.venv/bin/python ] || python3 -m venv backend/.venv
[ backend/.venv/installed -nt backend/requirements.txt ] || { backend/.venv/bin/pip install -q -r backend/requirements.txt && touch backend/.venv/installed; }
[ frontend/node_modules/.package-lock.json -nt frontend/package-lock.json ] || (cd frontend && npm ci)
trap 'kill 0' EXIT
(cd backend && exec .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port $API_PORT --log-level warning) &
for _ in $(seq 40); do curl -sf -o /dev/null http://127.0.0.1:$API_PORT/api/settings && break; sleep 0.5; done
(cd frontend && exec npx next dev -H 127.0.0.1 -p 3210) &
for _ in $(seq 60); do curl -sf -o /dev/null http://127.0.0.1:3210/api/settings && break; sleep 1; done
[ -n "$NO_OPEN" ] || open http://localhost:3210 2>/dev/null || xdg-open http://localhost:3210 2>/dev/null || echo "Open http://localhost:3210"
wait
