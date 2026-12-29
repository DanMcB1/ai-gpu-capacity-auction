#!/usr/bin/env bash
# Start the GPU Compute Capacity Auction demo: FastAPI backend + Streamlit UI.
# No API key required. Demo only: mock verification, no emails, no payments.
set -euo pipefail
cd "$(dirname "$0")"

API_PORT="${AUCTION_API_PORT:-8013}"
UI_PORT="${AUCTION_UI_PORT:-8501}"
mkdir -p data

if [[ ! -d .venv ]]; then
  python3 -m venv .venv
  .venv/bin/pip install -r requirements.txt
fi

cleanup() {
  if [[ -n "${API_PID:-}" ]] && kill -0 "$API_PID" 2>/dev/null; then
    kill "$API_PID" 2>/dev/null || true
  fi
}
trap cleanup EXIT INT TERM

export AUCTION_API_URL="http://127.0.0.1:${API_PORT}"
echo "Starting backend API on ${AUCTION_API_URL} (docs: ${AUCTION_API_URL}/docs) ..."
.venv/bin/python -m uvicorn api.main:app --host 127.0.0.1 --port "$API_PORT" >data/api.log 2>&1 &
API_PID=$!

for _ in $(seq 1 80); do
  if .venv/bin/python -c "import socket; s=socket.create_connection(('127.0.0.1', $API_PORT), 0.4); s.close()" 2>/dev/null; then
    break
  fi
  sleep 0.25
done
if ! kill -0 "$API_PID" 2>/dev/null; then
  echo "API failed to start. Tail of data/api.log:" >&2
  tail -n 40 data/api.log >&2
  exit 1
fi

echo "Starting UI on http://127.0.0.1:${UI_PORT} ..."
.venv/bin/streamlit run app.py --server.headless true --server.port "$UI_PORT" --server.address 127.0.0.1
