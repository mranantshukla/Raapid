#!/usr/bin/env bash
# Start the full MVP locally: FastAPI backend (port 8000) and Streamlit UI (port 8501).
# Usage: scripts/run_mvp.sh        (stop with Ctrl-C)
set -euo pipefail
cd "$(dirname "$0")/.."
API_PORT="${API_PORT:-8000}"
UI_PORT="${UI_PORT:-8501}"
export API_URL="http://127.0.0.1:${API_PORT}"

python3 -m uvicorn app.api:create_app --factory --port "$API_PORT" --log-level warning &
API_PID=$!
python3 -m streamlit run app/ui/streamlit_app.py --server.port "$UI_PORT" --server.headless true \
  --browser.gatherUsageStats false &
UI_PID=$!
trap 'kill $API_PID $UI_PID 2>/dev/null || true' EXIT INT TERM

for _ in $(seq 1 60); do
  if curl -sf "$API_URL/health" >/dev/null && curl -sf "http://127.0.0.1:${UI_PORT}/" >/dev/null; then
    echo "MVP running:"
    echo "  UI   http://localhost:${UI_PORT}"
    echo "  API  http://localhost:${API_PORT}/docs"
    wait
    exit 0
  fi
  sleep 1
done
echo "MVP failed to start; see logs above." >&2
exit 1
