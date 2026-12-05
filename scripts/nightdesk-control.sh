#!/usr/bin/env bash
# GNOME helper: start Night Desk, open it in a browser, or stop it.
set -euo pipefail

HUNTER_DIR="${HUNTER_DIR:-$(cd "$(dirname "$0")/.." && pwd)}"
HUNTER_PORT="${PORT:-8787}"
HUNTER_URL="http://127.0.0.1:${HUNTER_PORT}"
LOG_DIR="${XDG_STATE_HOME:-$HOME/.local/state}/nightdesk"
ICON="$HUNTER_DIR/app/static/nightdesk-icon.png"
export DISPLAY="${DISPLAY:-:0}"
export GDK_BACKEND="${GDK_BACKEND:-x11}"

mkdir -p "$LOG_DIR"

notify() {
  notify-send --icon="$ICON" "Night Desk" "$1" 2>/dev/null || true
}

die() {
  notify "$1"
  zenity --error --title="Night Desk" --text="$1" --width=420 --window-icon="$ICON" 2>/dev/null || true
  exit 1
}

hunter_pids() {
  pgrep -f '[u]vicorn app.main:app' || true
}

port_up() {
  ss -ltn "( sport = :$1 )" 2>/dev/null | grep -q '127.0.0.1'
}

http_ok() {
  local url="$1"
  local code
  code="$(curl -sS --noproxy '*' -o /dev/null -w '%{http_code}' -m 1 "$url" 2>/dev/null || true)"
  [[ "$code" == "200" ]]
}

wait_url() {
  local url="$1" label="$2" tries="${3:-40}"
  local i
  for i in $(seq 1 "$tries"); do
    if http_ok "$url"; then
      return 0
    fi
    sleep 0.25
  done
  die "${label} did not become ready at ${url}.\nSee ${LOG_DIR}/"
}

fmt_pids() {
  local pids="$1"
  if [[ -z "$pids" ]]; then
    echo "stopped"
  else
    echo "running  pid $(echo "$pids" | tr '\n' ' ' | sed 's/ $//')"
  fi
}

status_text() {
  printf "Night Desk  :%s  %s\n\nStart: launch the desk and open your default browser.\nStop: stop the Night Desk process." \
    "$HUNTER_PORT" "$(fmt_pids "$(hunter_pids)")"
}

start_hunter() {
  if http_ok "${HUNTER_URL}/"; then
    return 0
  fi
  if port_up "$HUNTER_PORT"; then
    die "Port ${HUNTER_PORT} is in use but Night Desk is not answering.\nUse Stop, then Start."
  fi
  [[ -x "$HUNTER_DIR/run.sh" ]] || die "run.sh missing:\n${HUNTER_DIR}/run.sh"
  (
    cd "$HUNTER_DIR"
    export PORT="$HUNTER_PORT"
    nohup ./run.sh >>"$LOG_DIR/hunter.log" 2>&1 &
    echo $! >"$LOG_DIR/hunter.pid"
  )
}

open_browser() {
  xdg-open "$HUNTER_URL" >/dev/null 2>&1 || \
    firefox --new-window "$HUNTER_URL" >/dev/null 2>&1 || \
    die "Started, but could not open a browser.\nOpen ${HUNTER_URL} yourself."
}

do_start() {
  start_hunter
  wait_url "${HUNTER_URL}/" "Night Desk" 48
  open_browser
  notify "Running. Opened ${HUNTER_URL}"
}

do_stop() {
  pkill -f 'uvicorn app.main:app' 2>/dev/null || true
  local i
  for i in $(seq 1 20); do
    if [[ -z "$(hunter_pids)" ]]; then
      break
    fi
    sleep 0.2
  done
  if [[ -n "$(hunter_pids)" ]]; then
    pkill -9 -f 'uvicorn app.main:app' 2>/dev/null || true
  fi
  rm -f "$LOG_DIR/hunter.pid"
  notify "Night Desk stopped."
}

ACTION="${1:-}"
if [[ -z "$ACTION" ]]; then
  ACTION="$(zenity --list \
    --title="Night Desk" \
    --window-icon="$ICON" \
    --text="$(status_text)" \
    --column="Action" \
    --hide-header \
    --width=460 --height=300 \
    "Start" \
    "Stop" \
    2>/dev/null || true)"
fi

case "$ACTION" in
  "Start"|start) do_start ;;
  "Stop"|stop)   do_stop ;;
  *)             exit 0 ;;
esac
