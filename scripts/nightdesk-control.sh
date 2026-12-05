#!/usr/bin/env bash
# GNOME helper: start sniper then hunter, open Night Desk, or stop both.
set -euo pipefail

HUNTER_DIR="${HUNTER_DIR:-$(cd "$(dirname "$0")/.." && pwd)}"
SNIPER_DIR="${SNIPER_DIR:-$HOME/ebay-sniper}"
HUNTER_PORT="${PORT:-8787}"
SNIPER_PORT="${SNIPER_PORT:-8765}"
# Sniper defaults to TLS (SNIPER_TLS=1). Night Desk must use https to reach it.
SNIPER_URL="${SNIPER_URL:-https://127.0.0.1:${SNIPER_PORT}}"
HUNTER_URL="http://127.0.0.1:${HUNTER_PORT}"
LOG_DIR="${XDG_STATE_HOME:-$HOME/.local/state}/nightdesk"
ICON="$HUNTER_DIR/app/static/nightdesk-icon.png"
export DISPLAY="${DISPLAY:-:0}"
export GDK_BACKEND="${GDK_BACKEND:-x11}"
export SNIPER_URL

mkdir -p "$LOG_DIR"

notify() {
  notify-send --icon="$ICON" "Night Desk" "$1" 2>/dev/null || true
}

die() {
  notify "$1"
  zenity --error --title="Night Desk" --text="$1" --width=420 --window-icon="$ICON" 2>/dev/null || true
  exit 1
}

sniper_pids() {
  pgrep -f '[p]ython -m ebay_sniper' || true
}

hunter_pids() {
  pgrep -f '[u]vicorn app.main:app' || true
}

port_up() {
  ss -ltn "( sport = :$1 )" 2>/dev/null | grep -q '127.0.0.1'
}

http_ok() {
  local url="$1"
  local extra=()
  [[ "$url" == https://* ]] && extra+=(-k)
  local code
  code="$(curl -sS --noproxy '*' "${extra[@]}" -o /dev/null -w '%{http_code}' -m 1 "$url" 2>/dev/null || true)"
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
  local sp hp
  sp="$(sniper_pids)"
  hp="$(hunter_pids)"
  printf "Sniper  :8765  %s\nHunter  :8787  %s\n\nStart both: sniper first, then hunter, then your default browser.\nStop both: pkill sniper and hunter." \
    "$(fmt_pids "$sp")" "$(fmt_pids "$hp")"
}

start_sniper() {
  if http_ok "${SNIPER_URL}/api/health"; then
    return 0
  fi
  if port_up "$SNIPER_PORT"; then
    die "Port ${SNIPER_PORT} is in use but sniper health failed.\nUse Stop both, then Start both."
  fi
  [[ -x "$SNIPER_DIR/.venv/bin/python" ]] || die "Sniper venv missing:\n${SNIPER_DIR}/.venv"
  (
    cd "$SNIPER_DIR"
    nohup .venv/bin/python -m ebay_sniper >>"$LOG_DIR/sniper.log" 2>&1 &
    echo $! >"$LOG_DIR/sniper.pid"
  )
}

start_hunter() {
  if http_ok "${HUNTER_URL}/"; then
    return 0
  fi
  if port_up "$HUNTER_PORT"; then
    die "Port ${HUNTER_PORT} is in use but Night Desk is not answering.\nUse Stop both, then Start both."
  fi
  [[ -x "$HUNTER_DIR/run.sh" ]] || die "Hunter run.sh missing:\n${HUNTER_DIR}/run.sh"
  (
    cd "$HUNTER_DIR"
    export SNIPER_URL PORT="$HUNTER_PORT"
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
  start_sniper
  wait_url "${SNIPER_URL}/api/health" "Sniper" 48
  start_hunter
  wait_url "${HUNTER_URL}/" "Night Desk (hunter)" 48
  open_browser
  notify "Running. Opened ${HUNTER_URL}"
}

do_stop() {
  pkill -f 'uvicorn app.main:app' 2>/dev/null || true
  pkill -f 'python -m ebay_sniper' 2>/dev/null || true
  local i
  for i in $(seq 1 20); do
    if [[ -z "$(sniper_pids)" && -z "$(hunter_pids)" ]]; then
      break
    fi
    sleep 0.2
  done
  if [[ -n "$(sniper_pids)" || -n "$(hunter_pids)" ]]; then
    pkill -9 -f 'uvicorn app.main:app' 2>/dev/null || true
    pkill -9 -f 'python -m ebay_sniper' 2>/dev/null || true
  fi
  rm -f "$LOG_DIR/sniper.pid" "$LOG_DIR/hunter.pid"
  notify "Sniper and hunter stopped."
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
    "Start both" \
    "Stop both" \
    2>/dev/null || true)"
fi

case "$ACTION" in
  "Start both"|start) do_start ;;
  "Stop both"|stop)   do_stop ;;
  *)                  exit 0 ;;
esac
