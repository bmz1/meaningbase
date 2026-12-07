#!/usr/bin/env bash
set -euo pipefail

API_URL="http://127.0.0.1:18000"
WEB_URL="http://127.0.0.1:13000"
PID_DIR=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --api-url) API_URL="$2"; shift 2 ;;
    --web-url) WEB_URL="$2"; shift 2 ;;
    --pid-dir) PID_DIR="$2"; shift 2 ;;
    *) echo "Unknown arg: $1" >&2; exit 2 ;;
  esac
done

echo "=== meaningbase Verification Doctor ==="
echo "API_URL: $API_URL"
echo "WEB_URL: $WEB_URL"

if [[ -n "$PID_DIR" ]]; then
  for name in api web; do
    if [[ -f "$PID_DIR/$name.pid" ]]; then
      PID="$(cat "$PID_DIR/$name.pid")"
      if kill -0 "$PID" 2>/dev/null; then
        echo "[OK]   owned $name process alive (pid=$PID)"
      else
        echo "[FAIL] owned $name process dead (pid=$PID)"
        exit 1
      fi
    fi
  done
fi

HEALTH_JSON="$(curl -fsS "$API_URL/health")"
echo "[OK]   API /health -> $HEALTH_JSON"

ME_JSON="$(curl -fsS "$API_URL/v1/me")"
echo "[OK]   API /v1/me  -> $ME_JSON"

WEB_HTML="$(curl -fsS "$WEB_URL/")"
if echo "$WEB_HTML" | grep -q "Semantic Ontology"; then
  echo "[OK]   Web SSR / rendered Ontology Studio shell"
else
  echo "[FAIL] Web SSR / missing expected heading"
  exit 1
fi

if echo "$WEB_HTML" | grep -q "API Online"; then
  echo "[OK]   Web Effect v4 ServerRuntime connected to API (API Online badge rendered)"
else
  echo "[WARN] Web SSR rendered 'API Offline' — check BACKEND_URL=$API_URL"
fi

# Non-fatal optional Docker infra probes
for svc in "Postgres:127.0.0.1:5432" "ClickHouse:127.0.0.1:8123" "Valkey:127.0.0.1:6379"; do
  IFS=: read -r label host port <<<"$svc"
  if nc -z -w 1 "$host" "$port" 2>/dev/null; then
    echo "[LIVE] $label reachable on $host:$port"
  else
    echo "[SKIP] $label not running on $host:$port (stand-in/demo mode only)"
  fi
done
