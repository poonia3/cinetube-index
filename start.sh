#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_DIR="$SCRIPT_DIR/.venv"
VENV_BIN="$VENV_DIR/bin"
export PATH="$VENV_BIN:$PATH"

OPEN_BROWSER=1
for arg in "$@"; do
  case "$arg" in
    --no-open)
      OPEN_BROWSER=0
      ;;
    -h|--help)
      echo "Usage: ./start.sh [--no-open]"
      echo "  Bootstraps dependencies on first run, starts FastAPI (:8000) & Vite (:5173), and opens the GUI."
      exit 0
      ;;
  esac
done

cd "$SCRIPT_DIR"

# 1. Bootstrap Python virtual environment if missing (fresh clone)
if [[ ! -x "$VENV_BIN/uvicorn" ]]; then
  echo "Setting up Python virtual environment in .venv..."
  python3 -m venv "$VENV_DIR"
  "$VENV_BIN/pip" install --upgrade pip
  "$VENV_BIN/pip" install -e "$SCRIPT_DIR"
fi

# 2. Ensure Node.js & npm exist (prefer .venv/bin, fall back to system PATH, else install via nodeenv)
if ! command -v node >/dev/null 2>&1 || ! command -v npm >/dev/null 2>&1; then
  echo "Node.js not found on PATH; provisioning local Node.js LTS inside .venv via nodeenv..."
  "$VENV_BIN/pip" install nodeenv
  "$VENV_BIN/nodeenv" -p --node=lts
fi

NODE_BIN="$(command -v node)"
NPM_BIN="$(command -v npm)"

# 3. Bootstrap frontend packages if missing
if [[ ! -d "$SCRIPT_DIR/frontend/node_modules" ]]; then
  echo "Installing frontend dependencies..."
  (cd "$SCRIPT_DIR/frontend" && "$NPM_BIN" install)
fi

# 4. Copy .env.example -> .env on fresh clone if .env does not exist
if [[ ! -f "$SCRIPT_DIR/.env" && -f "$SCRIPT_DIR/.env.example" ]]; then
  echo "Creating .env from .env.example..."
  cp "$SCRIPT_DIR/.env.example" "$SCRIPT_DIR/.env"
fi

# 5. Seed demo database automatically if no database exists yet
if [[ ! -f "$SCRIPT_DIR/data/youtube_movies.db" ]]; then
  echo "Database not found; seeding demo catalog..."
  "$VENV_BIN/python" -m backend.cli seed-demo
fi

BACK_PID=""
FRONT_PID=""

kill_tree() {
  local pid="$1"
  if [[ -z "$pid" ]]; then
    return
  fi
  local child
  for child in $(pgrep -P "$pid" 2>/dev/null || true); do
    kill_tree "$child"
  done
  if kill -0 "$pid" 2>/dev/null; then
    kill -TERM "$pid" 2>/dev/null || true
  fi
}

cleanup() {
  trap - INT TERM EXIT
  echo ""
  echo "Shutting down CineTube Index servers..."
  kill_tree "$FRONT_PID"
  kill_tree "$BACK_PID"
  wait "$FRONT_PID" 2>/dev/null || true
  wait "$BACK_PID" 2>/dev/null || true
}
trap 'cleanup; exit 0' INT TERM
trap cleanup EXIT

echo "Starting FastAPI backend on http://127.0.0.1:8000 ..."
"$VENV_BIN/uvicorn" backend.main:app --host 127.0.0.1 --port 8000 &
BACK_PID=$!

echo "Starting Vite frontend on http://127.0.0.1:5173 ..."
(
  cd "$SCRIPT_DIR/frontend"
  exec "$NODE_BIN" "$SCRIPT_DIR/frontend/node_modules/vite/bin/vite.js" --host 127.0.0.1 --port 5173
) &
FRONT_PID=$!

# Wait for both servers to become ready
READY=0
for _ in $(seq 1 40); do
  if curl -sf http://127.0.0.1:8000/api/health >/dev/null 2>&1 \
    && curl -sf http://127.0.0.1:5173 >/dev/null 2>&1; then
    READY=1
    break
  fi
  if ! kill -0 "$BACK_PID" 2>/dev/null || ! kill -0 "$FRONT_PID" 2>/dev/null; then
    echo "Error: One of the servers exited unexpectedly."
    exit 1
  fi
  sleep 0.5
done

if [[ "$READY" -eq 1 ]]; then
  echo ""
  echo "CineTube Index is running!"
  echo "  GUI: http://127.0.0.1:5173"
  echo "  API: http://127.0.0.1:8000/docs"
  echo "  Press Ctrl+C to stop both servers."
  echo ""

  if [[ "$OPEN_BROWSER" -eq 1 ]]; then
    if [[ "${OSTYPE:-}" == darwin* ]] && command -v open >/dev/null 2>&1; then
      open "http://127.0.0.1:5173" >/dev/null 2>&1 &
    elif [[ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]] && command -v xdg-open >/dev/null 2>&1; then
      xdg-open "http://127.0.0.1:5173" >/dev/null 2>&1 &
    fi
  fi
else
  echo "Warning: Timed out waiting for servers to respond; check output above."
fi

wait "$BACK_PID" "$FRONT_PID"
