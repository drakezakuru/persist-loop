#!/usr/bin/env bash
# Fresh-context outer loop runner (Ralph Wiggum style) for /persist v2.2.
# Each iteration launches a fresh agent session reading `.agent/scratchpad.md`
# (and git status/log when inside a git repo) so multi-hour runs never rot.
#
# Usage:
#   ./loop.sh --cli claude --max 10
#   ./loop.sh --cli codex  --max 10 --timeout 1800
#   ./loop.sh --cli agy    --max 10
#   PERSIST_CLI='my-agent -p "$PERSIST_PROMPT"' ./loop.sh --max 5
#   ./loop.sh --dry-run
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MAX_ITERS=10
CLI="claude"
DRY_RUN=0
SLEEP_SECS=2
ITER_TIMEOUT=1800
MAX_FAILS=3
SCRATCHPAD=".agent/scratchpad.md"
LOG_DIR=".agent/logs"

trap 'echo "[loop] interrupted" >&2; exit 130' INT
trap 'echo "[loop] terminated" >&2; exit 143' TERM

need_val() {
  if [[ $# -lt 2 || -z "${2:-}" ]]; then
    echo "Missing value for $1" >&2
    exit 2
  fi
}

is_uint() {
  [[ "$1" =~ ^[0-9]+$ ]]
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --max) need_val "$@"; MAX_ITERS="$2"; shift 2 ;;
    --cli) need_val "$@"; CLI="$2"; shift 2 ;;
    --sleep) need_val "$@"; SLEEP_SECS="$2"; shift 2 ;;
    --timeout) need_val "$@"; ITER_TIMEOUT="$2"; shift 2 ;;
    --max-fails) need_val "$@"; MAX_FAILS="$2"; shift 2 ;;
    --dry-run) DRY_RUN=1; shift ;;
    -h|--help)
      sed -n '2,12p' "$0"
      exit 0
      ;;
    *) echo "Unknown flag: $1" >&2; exit 2 ;;
  esac
done

for pair in "--max:$MAX_ITERS:1" "--sleep:$SLEEP_SECS:0" "--timeout:$ITER_TIMEOUT:0" "--max-fails:$MAX_FAILS:1"; do
  IFS=: read -r name val min <<< "$pair"
  if ! is_uint "$val" || [[ "$val" -lt "$min" ]]; then
    echo "$name must be an integer >= $min (got '$val')" >&2
    exit 2
  fi
done

status_of() {
  python3 - "$SCRATCHPAD" "$SCRIPT_DIR/hooks" <<'PY'
import sys
from pathlib import Path
sp = Path(sys.argv[1])
if not sp.is_file():
    print("missing")
    raise SystemExit(0)
sys.path.insert(0, sys.argv[2])
import persist_stop
print(persist_stop.parse_status(sp.read_text(encoding="utf-8", errors="replace")))
PY
}

build_prompt() {
  local iter="$1"
  local git_hint="Рабочий каталог не является git-репозиторием."
  if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    local recent_git
    recent_git="$(git log -n 3 --oneline 2>/dev/null || true)"
    git_hint="Проверь \`git status --short\`. Последние коммиты:
${recent_git:-<none>}"
  fi
  cat <<EOF
/persist (fresh-context iteration ${iter}/${MAX_ITERS})
Прочитай ${SCRATCHPAD}. ${git_hint}

1. Выполни следующую задачу из ## Open loops (код -> тесты -> проверка -> обнови scratchpad).
2. Если ## Open loops пуст — подтяни верхнюю задачу из ## Backlog.
3. Если и ## Backlog пуст — сверься с ## Global goal, ROADMAP/TODO/docs/AGENTS.md, проведи проактивный аудит, добавь 1–3 реальные задачи и сделай первую.
4. Не ставь Status=done, пока ## Verify не проходит (exit 0) и Backlog/Open loops не пусты.
EOF
}

run_with_timeout() {
  if [[ "$ITER_TIMEOUT" -gt 0 ]] && command -v timeout >/dev/null 2>&1; then
    timeout "$ITER_TIMEOUT" "$@"
  else
    "$@"
  fi
}

run_once() {
  local prompt="$1"
  local log_file="$2"
  export PERSIST_PROMPT="$prompt"
  if [[ -n "${PERSIST_CLI:-}" ]]; then
    run_with_timeout bash -lc "$PERSIST_CLI" 2>&1 | tee "$log_file"
    return "${PIPESTATUS[0]}"
  fi
  case "$CLI" in
    claude) run_with_timeout claude -p "$prompt" 2>&1 | tee "$log_file"; return "${PIPESTATUS[0]}" ;;
    codex)  run_with_timeout codex exec --skip-git-repo-check "$prompt" 2>&1 | tee "$log_file"; return "${PIPESTATUS[0]}" ;;
    agy)    run_with_timeout agy --mode auto --print-timeout "${ITER_TIMEOUT}s" -p "$prompt" 2>&1 | tee "$log_file"; return "${PIPESTATUS[0]}" ;;
    *) echo "Unsupported --cli '$CLI'. Set PERSIST_CLI='my-agent -p \"\$PERSIST_PROMPT\"'." >&2; exit 2 ;;
  esac
}

if [[ "$DRY_RUN" -eq 0 && ! -f "$SCRATCHPAD" ]]; then
  echo "[loop] $SCRATCHPAD not found; run '/persist' once or create it first." >&2
  exit 1
fi

mkdir -p "$LOG_DIR" 2>/dev/null || true
fails=0

for ((i=1; i<=MAX_ITERS; i++)); do
  st="$(status_of)"
  case "$st" in
    paused|stopped|done|waiting-user)
      echo "[loop] stopping at iteration $i: Status=$st"
      exit 0
      ;;
  esac
  prompt="$(build_prompt "$i")"
  echo "[loop] iteration $i/$MAX_ITERS (cli=$CLI, status=${st:-unknown})"
  if [[ "$DRY_RUN" -eq 1 ]]; then
    echo "--- DRY RUN PROMPT ---"
    echo "$prompt"
    echo "----------------------"
    exit 0
  fi
  log_file="${LOG_DIR}/iter-$(printf '%02d' "$i").log"
  rc=0
  run_once "$prompt" "$log_file" || rc=$?
  if [[ "$rc" -ne 0 ]]; then
    case "$rc" in
      126|127|130|143)
        echo "[loop] fatal exit $rc (see $log_file); stopping immediately." >&2
        exit "$rc"
        ;;
    esac
    fails=$((fails + 1))
    echo "[loop] iteration $i exited $rc (fail $fails/$MAX_FAILS, see $log_file)" >&2
    if [[ "$fails" -ge "$MAX_FAILS" ]]; then
      echo "[loop] reached MAX_FAILS=$MAX_FAILS; stopping." >&2
      exit "$rc"
    fi
    sleep $(( SLEEP_SECS * 2 + 1 ))
    continue
  fi
  fails=0
  sleep "$SLEEP_SECS"
done

echo "[loop] reached MAX_ITERS=$MAX_ITERS"
