#!/usr/bin/env bash
# Fresh-context outer loop runner (Ralph Wiggum style) for /persist v2.1.
# Each iteration launches a fresh agent session reading `.agent/scratchpad.md`,
# `git log -n 3 --oneline`, and `git status --short` so multi-hour runs never
# suffer context rot.
#
# Usage:
#   ./loop.sh --cli claude --max 10
#   ./loop.sh --cli codex  --max 10
#   ./loop.sh --cli agy    --max 10
#   PERSIST_CLI='my-agent -p "$PERSIST_PROMPT"' ./loop.sh --max 5
#   ./loop.sh --dry-run
set -euo pipefail

MAX_ITERS=10
CLI="claude"
DRY_RUN=0
SLEEP_SECS=2
SCRATCHPAD=".agent/scratchpad.md"
LOG_DIR=".agent/logs"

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
    --dry-run) DRY_RUN=1; shift ;;
    -h|--help)
      sed -n '2,12p' "$0"
      exit 0
      ;;
    *) echo "Unknown flag: $1" >&2; exit 2 ;;
  esac
done

if ! is_uint "$MAX_ITERS" || [[ "$MAX_ITERS" -lt 1 ]]; then
  echo "--max must be a positive integer (got '$MAX_ITERS')" >&2
  exit 2
fi
if ! is_uint "$SLEEP_SECS"; then
  echo "--sleep must be a non-negative integer (got '$SLEEP_SECS')" >&2
  exit 2
fi

status_of() {
  python3 - "$SCRATCHPAD" <<'PY'
import re, sys
from pathlib import Path
p = Path(sys.argv[1])
if not p.is_file():
    print("missing")
    raise SystemExit(0)
t = p.read_text(encoding="utf-8", errors="replace")
m = re.search(r"(?im)^##\s*Status(?:\s*[:—-]\s*([^\n]+)|\s*\n+\s*([^\n#]+))", t)
if m:
    raw = (m.group(1) or m.group(2) or "").strip().lower()
    raw = re.sub(r"^[-*+]\s+", "", raw).strip("`*_ ")
    print(re.split(r"[\s|—:]+", raw, maxsplit=1)[0])
    raise SystemExit(0)
for line in t.splitlines()[:8]:
    if re.match(r"^\s*(?:#+\s*)?PAUSED(?:\b|\s*[:—-])", line.strip()):
        print("paused")
        raise SystemExit(0)
print("")
PY
}

build_prompt() {
  local iter="$1"
  local recent_git=""
  if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    recent_git="$(git log -n 3 --oneline 2>/dev/null || true)"
  fi
  cat <<EOF
/persist (fresh-context iteration ${iter}/${MAX_ITERS})
Прочитай ${SCRATCHPAD} и проверь \`git status --short\`.
Последние коммиты:
${recent_git:-<none>}

1. Выполни следующую задачу из ## Open loops (код -> тесты -> проверка -> обнови scratchpad).
2. Если ## Open loops пуст — подтяни верхнюю задачу из ## Backlog.
3. Если и ## Backlog пуст — сверься с ## Global goal, ROADMAP/TODO/docs/AGENTS.md, проведи проактивный аудит, добавь 1–3 реальные задачи и сделай первую.
4. Не ставь Status=done, пока ## Verify не проходит (exit 0) и Backlog/Open loops не пусты.
EOF
}

run_once() {
  local prompt="$1"
  local log_file="$2"
  # Pass prompt safely via env var (NEVER string-interpolate untrusted text/backticks into bash -lc).
  export PERSIST_PROMPT="$prompt"
  if [[ -n "${PERSIST_CLI:-}" ]]; then
    bash -lc "$PERSIST_CLI" 2>&1 | tee "$log_file"
    return "${PIPESTATUS[0]}"
  fi
  case "$CLI" in
    claude) claude -p "$prompt" 2>&1 | tee "$log_file"; return "${PIPESTATUS[0]}" ;;
    codex)  codex exec "$prompt" 2>&1 | tee "$log_file"; return "${PIPESTATUS[0]}" ;;
    agy)    agy -p "$prompt" 2>&1 | tee "$log_file"; return "${PIPESTATUS[0]}" ;;
    *) echo "Unsupported --cli '$CLI'. Set PERSIST_CLI='my-agent -p \"\$PERSIST_PROMPT\"'." >&2; exit 2 ;;
  esac
}

if [[ "$DRY_RUN" -eq 0 && ! -f "$SCRATCHPAD" ]]; then
  echo "[loop] $SCRATCHPAD not found; run '/persist' once or create it first." >&2
  exit 1
fi

mkdir -p "$LOG_DIR" 2>/dev/null || true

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
  if ! run_once "$prompt" "$log_file"; then
    echo "[loop] iteration $i exited non-zero (see $log_file); continuing after backoff..." >&2
    sleep $(( SLEEP_SECS * 2 + 1 ))
    continue
  fi
  sleep "$SLEEP_SECS"
done

echo "[loop] reached MAX_ITERS=$MAX_ITERS"
