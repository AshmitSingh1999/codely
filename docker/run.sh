#!/bin/bash
# Runs both servers. If either stops, the container stops, so Docker can restart it.
set -e
trap 'kill $(jobs -p) 2>/dev/null; wait; exit 0' TERM INT
(cd backend && exec uvicorn app.main:app --host 127.0.0.1 --port 8321 --log-level warning) &
for _ in $(seq 60); do python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8321/api/settings')" 2>/dev/null && break; sleep 0.5; done
(cd web && HOSTNAME=0.0.0.0 PORT=3210 exec node server.js) &
echo "Prep Forge is ready: open http://localhost:${PREP_PORT:-3210}"
wait -n
exit 1
