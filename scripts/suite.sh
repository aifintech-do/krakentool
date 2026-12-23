#!/usr/bin/env bash
# Start and stop the krakentool tickerplant, realtime database, browser, and feed.
# Copyright (C) 2026 aifintech-do
# SPDX-License-Identifier: GPL-3.0-or-later
#
#   ./scripts/suite.sh start
#   ./scripts/suite.sh stop
#   ./scripts/suite.sh status
#   ./scripts/suite.sh restart
#
# KRAKENTOOL_SYMBOLS   default: BTC/USD EUR/USD
# KRAKENTOOL_CHANNELS  default: ticker,trade
# A later start repeats the feed that was running at the last stop.

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
RUN="$ROOT/run"
TICK_PORT="${KRAKENTOOL_TICK_PORT:-5010}"
BROWSER_PORT="${KRAKENTOOL_BROWSER_PORT:-5012}"
ADDR="localhost:${TICK_PORT}"
SYMBOLS="${KRAKENTOOL_SYMBOLS:-BTC/USD EUR/USD}"
CHANNELS="${KRAKENTOOL_CHANNELS:-ticker,trade}"

mkdir -p "$RUN"

if [[ -n "${QHOME:-}" && -x "${QHOME}/bin/q" ]]; then
  Q="${QHOME}/bin/q"
elif [[ -n "${QHOME:-}" && -x "${QHOME}/l64/q" ]]; then
  Q="${QHOME}/l64/q"
elif [[ -x /home/vijay/.kx/bin/q ]]; then
  QHOME=/home/vijay/.kx
  Q="${QHOME}/bin/q"
elif [[ -x /home/vijay/q/l64/q ]]; then
  QHOME=/home/vijay/q
  Q="${QHOME}/l64/q"
else
  echo "q was not found. Set QHOME to the directory that contains bin/q or l64/q." >&2
  exit 1
fi
export QHOME

find_uv() {
  local candidate
  if command -v uv >/dev/null 2>&1; then
    command -v uv
    return 0
  fi
  for candidate in "${HOME:-}/.local/bin/uv" /usr/local/bin/uv /home/vijay/.local/bin/uv; do
    if [[ -n "$candidate" && -x "$candidate" ]]; then
      echo "$candidate"
      return 0
    fi
  done
  return 1
}
UV="$(find_uv)" || {
  echo "uv was not found. Install it or add it to PATH." >&2
  exit 1
}
export KRAKENTOOL_UV="$UV"
export PATH="$(dirname "$UV"):${PATH:-/usr/bin:/bin}"

usage() {
  echo "Usage: ./scripts/suite.sh start|stop|status|restart" >&2
  exit 2
}

cmd_of() {
  ps -p "$1" -o args= 2>/dev/null || true
}

port_pid() {
  local port="$1"
  ss -ltnp 2>/dev/null | sed -n "s/.*:${port} .*pid=\\([0-9][0-9]*\\).*/\\1/p" | head -1
}

port_open() {
  ss -ltn 2>/dev/null | grep -q ":${1} "
}

wait_port() {
  local port="$1"
  local i
  for i in $(seq 1 50); do
    if port_open "$port"; then
      return 0
    fi
    sleep 0.1
  done
  return 1
}

alive() {
  [[ -n "${1:-}" && -d "/proc/$1" ]]
}

stop_tree() {
  local pid="$1"
  local child
  alive "$pid" || return 0
  for child in $(ps -o pid= --ppid "$pid" 2>/dev/null); do
    stop_tree "$child"
  done
  kill "$pid" 2>/dev/null || true
}

wait_dead() {
  local pid="$1"
  local i
  for i in $(seq 1 30); do
    alive "$pid" || return 0
    sleep 0.1
  done
  kill -9 "$pid" 2>/dev/null || true
}

read_pid() {
  local file="$RUN/$1.pid" pid=""
  if [[ -f "$file" ]]; then
    pid="$(tr -d '[:space:]' < "$file" || true)"
  fi
  if alive "$pid"; then
    echo "$pid"
  fi
}

remember() {
  echo "$2" > "$RUN/$1.pid"
}

# The leading [k] keeps pgrep from matching its own command line.
pids_matching() {
  pgrep -f "$1" || true
}

q_pids() {
  local pid comm
  for pid in $(pids_matching "[k]db/$1"); do
    comm="$(ps -p "$pid" -o comm= 2>/dev/null || true)"
    comm="${comm#"${comm%%[![:space:]]*}"}"
    if [[ "$comm" == "q" ]]; then
      echo "$pid"
    fi
  done
}

kraken_pids() {
  pids_matching "[k]rakentool.*--q ${ADDR}"
}

cmdline_of() {
  tr '\0' ' ' < "/proc/$1/cmdline" 2>/dev/null || true
}

feed_pids() {
  local pid flat
  for pid in $(kraken_pids); do
    flat="$(cmdline_of "$pid")"
    if [[ "$flat" == *"krakentool history"* ]]; then
      continue
    fi
    echo "$pid"
  done
}

orders_pids() {
  local pid flat
  for pid in $(kraken_pids); do
    flat="$(cmdline_of "$pid")"
    if [[ "$flat" == *"krakentool history"* ]]; then
      echo "$pid"
    fi
  done
}

first_pid() {
  local line
  line="$("$@" || true)"
  if [[ -n "$line" ]]; then
    printf '%s\n' "${line%%$'\n'*}"
  fi
}

save_feed() {
  local pid word past=0 seen=0
  local -a args=()
  local syms="" channels="" book="" ohlc="" l3=""
  for pid in $(feed_pids); do
    if [[ -r "/proc/$pid/cmdline" ]]; then
      local flat
      flat="$(tr '\0' ' ' < "/proc/$pid/cmdline" || true)"
      if [[ "$flat" == *"bin/krakentool "* ]]; then
        mapfile -d '' args < "/proc/$pid/cmdline" || true
        break
      fi
    fi
  done
  [[ ${#args[@]} -gt 0 ]] || return 0
  for word in "${args[@]}"; do
    if [[ "$past" -eq 0 ]]; then
      if [[ "$word" == *krakentool ]]; then
        past=1
      fi
      continue
    fi
    case "$word" in
      --channels) seen=1 ;;
      --channels=*) channels="${word#--channels=}"; seen=0 ;;
      --book-depth) seen=2 ;;
      --book-depth=*) book="${word#*=}"; seen=0 ;;
      --ohlc-interval) seen=3 ;;
      --ohlc-interval=*) ohlc="${word#*=}"; seen=0 ;;
      --l3-depth) seen=4 ;;
      --l3-depth=*) l3="${word#*=}"; seen=0 ;;
      --*) seen=0 ;;
      *)
        if [[ "$seen" -eq 1 ]]; then channels="$word"
        elif [[ "$seen" -eq 2 ]]; then book="$word"
        elif [[ "$seen" -eq 3 ]]; then ohlc="$word"
        elif [[ "$seen" -eq 4 ]]; then l3="$word"
        elif [[ "$seen" -eq 0 && "$word" == */* ]]; then syms+="${syms:+ }$word"
        fi
        seen=0
        ;;
    esac
  done
  [[ -n "$channels" && -n "$syms" ]] || return 0
  {
    printf 'KRAKENTOOL_SYMBOLS=%q\n' "$syms"
    printf 'KRAKENTOOL_CHANNELS=%q\n' "$channels"
    [[ -n "$book" ]] && printf 'KRAKENTOOL_BOOK_DEPTH=%q\n' "$book"
    [[ -n "$ohlc" ]] && printf 'KRAKENTOOL_OHLC_INTERVAL=%q\n' "$ohlc"
    [[ -n "$l3" ]] && printf 'KRAKENTOOL_L3_DEPTH=%q\n' "$l3"
  } > "$RUN/feed.env"
}

load_feed() {
  if [[ -z "${KRAKENTOOL_CHANNELS+x}" && -z "${KRAKENTOOL_SYMBOLS+x}" && -f "$RUN/feed.env" ]]; then
    # shellcheck disable=SC1091
    source "$RUN/feed.env"
  fi
  SYMBOLS="${KRAKENTOOL_SYMBOLS:-BTC/USD EUR/USD}"
  CHANNELS="${KRAKENTOOL_CHANNELS:-ticker,trade}"
}

start_one() {
  local name="$1"
  shift
  if alive "$(read_pid "$name")"; then
    echo "$name already running ($(read_pid "$name"))"
    return 0
  fi
  nohup "$@" >> "$RUN/${name}.log" 2>&1 &
  remember "$name" "$!"
  disown "$!" 2>/dev/null || true
  echo "$name started ($(read_pid "$name"))"
}

do_start() {
  cd "$ROOT"
  load_feed
  local tick_pid browser_pid
  tick_pid="$(port_pid "$TICK_PORT" || true)"
  if alive "$tick_pid" && [[ "$(cmd_of "$tick_pid")" == *kdb/tick.q* ]]; then
    remember tick "$tick_pid"
    echo "tick already listening on ${TICK_PORT} (${tick_pid})"
  else
    if alive "$tick_pid"; then
      echo "port ${TICK_PORT} is in use by $(cmd_of "$tick_pid")" >&2
      exit 1
    fi
    start_one tick "$Q" kdb/tick.q -p "$TICK_PORT"
    wait_port "$TICK_PORT" || { echo "tickerplant did not open port ${TICK_PORT}" >&2; exit 1; }
  fi

  if ! alive "$(read_pid rdb)" && [[ -z "$(q_pids rdb.q)" ]]; then
    # q exits when the script ends unless stdin stays open or a port is set.
    nohup bash -c 'tail -f /dev/null | "$1" kdb/rdb.q "$2"' _ "$Q" "$ADDR" >> "$RUN/rdb.log" 2>&1 &
    disown "$!" 2>/dev/null || true
    local i existing=""
    for i in $(seq 1 20); do
      existing="$(first_pid q_pids rdb.q)"
      if [[ -n "$existing" ]]; then
        break
      fi
      sleep 0.1
    done
    remember rdb "${existing:-$!}"
    echo "rdb started ($(read_pid rdb))"
  else
    local existing
    existing="$(first_pid q_pids rdb.q)"
    if [[ -n "$existing" ]]; then
      remember rdb "$existing"
    fi
    echo "rdb already running (${existing:-$(read_pid rdb)})"
  fi

  if [[ ! -e "$ROOT/hdb/sym" && -d "$ROOT/dataset" ]]; then
    echo "loading dataset into hdb"
    "$Q" kdb/hdb.q dataset hdb >> "$RUN/hdb.log" 2>&1
  fi

  browser_pid="$(port_pid "$BROWSER_PORT" || true)"
  if alive "$browser_pid" && [[ "$(cmd_of "$browser_pid")" == *kdb/browser.q* ]]; then
    remember browser "$browser_pid"
    echo "browser already listening on ${BROWSER_PORT} (${browser_pid})"
  else
    if alive "$browser_pid"; then
      echo "port ${BROWSER_PORT} is in use by $(cmd_of "$browser_pid")" >&2
      exit 1
    fi
    if [[ -e "$ROOT/hdb/sym" ]]; then
      start_one browser "$Q" kdb/browser.q "$ADDR" hdb -p "$BROWSER_PORT"
    else
      start_one browser "$Q" kdb/browser.q "$ADDR" -p "$BROWSER_PORT"
    fi
    wait_port "$BROWSER_PORT" || { echo "browser did not open port ${BROWSER_PORT}" >&2; exit 1; }
  fi

  if [[ -n "$(feed_pids)" ]]; then
    save_feed
    remember feed "$(first_pid feed_pids)"
    echo "feed already running ($(read_pid feed))"
  else
    # shellcheck disable=SC2206
    local syms=( $SYMBOLS )
    local extra=()
    [[ -n "${KRAKENTOOL_BOOK_DEPTH:-}" ]] && extra+=(--book-depth "$KRAKENTOOL_BOOK_DEPTH")
    [[ -n "${KRAKENTOOL_OHLC_INTERVAL:-}" ]] && extra+=(--ohlc-interval "$KRAKENTOOL_OHLC_INTERVAL")
    [[ -n "${KRAKENTOOL_L3_DEPTH:-}" ]] && extra+=(--l3-depth "$KRAKENTOOL_L3_DEPTH")
    start_one feed "$UV" run krakentool "${syms[@]}" --channels "$CHANNELS" "${extra[@]}" --q "$ADDR" --q-only
    sleep 1
    if ! alive "$(read_pid feed)"; then
      echo "feed exited. Last lines of run/feed.log:" >&2
      tail -n 8 "$RUN/feed.log" >&2 || true
      exit 1
    fi
  fi

  if [[ -n "$(orders_pids)" ]]; then
    remember orders "$(first_pid orders_pids)"
    echo "orders already running ($(read_pid orders))"
  else
    start_one orders "$UV" run krakentool history --follow --q "$ADDR" --q-only
    sleep 1
    if ! alive "$(read_pid orders)"; then
      echo "orders feed exited. Last lines of run/orders.log:" >&2
      tail -n 8 "$RUN/orders.log" >&2 || true
      exit 1
    fi
  fi

  echo "browser http://localhost:${BROWSER_PORT}/"
}

stop_if() {
  local needle="$1"
  shift
  local pid
  for pid in "$@"; do
    if [[ -n "$pid" && "$(cmd_of "$pid")" == *"$needle"* ]]; then
      stop_tree "$pid"
      wait_dead "$pid"
    fi
  done
}

save_history() {
  if [[ ! -x "$Q" ]]; then
    return 0
  fi
  echo "saving history"
  (cd "$ROOT" && "$Q" kdb/flush.q >> "$RUN/hdb.log" 2>&1) || echo "history save failed" >&2
}

do_stop() {
  local pid args
  save_history
  save_feed
  stop_if "krakentool history" $(orders_pids) $(read_pid orders)
  rm -f "$RUN/orders.pid"
  stop_if "krakentool" $(feed_pids) $(read_pid feed)
  rm -f "$RUN/feed.pid"

  stop_if "kdb/browser.q" $(q_pids browser.q) $(read_pid browser) $(port_pid "$BROWSER_PORT" || true)
  rm -f "$RUN/browser.pid"

  stop_if "kdb/rdb.q" $(q_pids rdb.q) $(read_pid rdb)
  while read -r pid args; do
    if [[ "$args" == "tail -f /dev/null" ]]; then
      kill "$pid" 2>/dev/null || true
    fi
  done < <(ps -eo pid=,args=)
  rm -f "$RUN/rdb.pid"

  stop_if "kdb/tick.q" $(q_pids tick.q) $(read_pid tick) $(port_pid "$TICK_PORT" || true)
  rm -f "$RUN/tick.pid"
  echo "stopped"
}

do_status() {
  local tick_pid browser_pid rdb_pid feed_pid orders_pid
  tick_pid="$(port_pid "$TICK_PORT" || true)"
  browser_pid="$(port_pid "$BROWSER_PORT" || true)"
  rdb_pid="$(first_pid q_pids rdb.q)"
  feed_pid="$(first_pid feed_pids)"
  orders_pid="$(first_pid orders_pids)"
  if alive "$tick_pid"; then echo "tick     ${ADDR}  pid ${tick_pid}"; else echo "tick     down"; fi
  if alive "$rdb_pid"; then echo "rdb      pid ${rdb_pid}"; else echo "rdb      down"; fi
  if alive "$browser_pid"; then echo "browser  http://localhost:${BROWSER_PORT}/  pid ${browser_pid}"; else echo "browser  down"; fi
  if alive "$feed_pid"; then echo "feed     pid ${feed_pid}"; else echo "feed     down"; fi
  if alive "$orders_pid"; then echo "orders   pid ${orders_pid}"; else echo "orders   down"; fi
}

[[ $# -eq 1 ]] || usage
case "$1" in
  start) do_start ;;
  stop) do_stop ;;
  status) do_status ;;
  restart) do_stop; do_start ;;
  *) usage ;;
esac
