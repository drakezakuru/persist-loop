#!/usr/bin/env bash
# Fresh-context outer loop runner (Ralph Wiggum style) for /persist v2.0.
# Each iteration launches a fresh agent session reading `.agent/scratchpad.md`
# and `git status` so multi-hour runs never suffer context rot.
#
# Usage:
#   ./loop.sh --cli claude --max 10
#   ./loop.sh --cli codex  --max 10
#   ./loop.sh --cli agy    --max 10
#   PERSIST_CLI='my-agent -p "{prompt}"' ./loop.sh --max 5
#   ./loop.sh --dry-run
set -euo pipefail

MAX_ITERS=10
CLI="claude"
DRY_RUN=0
SLEEP_SECS=2
SCRATCHPAD=".agent/scratchpad.md"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --max) MAX_ITERS="$2"; shift 2 ;;
    --cli) CLI="$2"; shift 2 ;;
    --sleep) SLEEP_SECS="$2"; shift 2 ;;
    --dry-run) DRY_RUN=1; shift ;;
    -h|--help)
      sed -n '2,12p' "$0"
      exit 0
      ;;
    *) echo "Unknown flag: $1" >&2; exit 2 ;;
  esac
done

status_of() {
  python3 - "$SCRATCHPAD" <<'PY'
import re, sys
from pathlib import Path
p = Path(sys.argv[1])
if not p.is_file():
    print("missing")
    raise SystemExit(0)
t = p.read_text(encoding="utf-8", errors="replace")
head = "\n".join(t.splitlines()[:8]).upper()
if "PAUSED" in head and "## STATUS" not in head:
    print("paused")
    raise SystemExit(0)
m = re.search(r"(?im)^##\s*Status\s*\n+\s*([^\n#]+)", t)
print(re.split(r"[\s|—:]+", m.group(1).strip().lower(), 1)[0] if m else "")
PY
}

build_prompt() {
  local iter="$1"
  cat <<EOF
/persist (fresh-context iteration ${iter}/${MAX_ITERS})
Прочитай ${SCRATCHPAD} и проверь \`git status --short\`.
1. Выполни следующую задачу из ## Open loops (код → тесты → проверка → обнови scratchpad).
2. Если ## Open loops пуст — подтяни верхнюю задачу из ## Backlog.
3. Если и ## Backlog пуст — сверься с ## Global goal, ROADMAP/TODO/docs/AGENTS.md, проведи проактивный аудит, добавь 1–3 реальные задачи и сделай первую.
4. Не ставь Status=done, пока ## Verify не проходит (exit 0) и глобальная цель не достигнута.
EOF
}

run_once() {
  local prompt="$1"
  if [[ -n "${PERSIST_CLI:-}" ]]; then
    local cmd="${PERSIST_CLI//\{prompt\}/$prompt}"
    bash -lc "$cmd"
    return $?
  fi
  case "$CLI" in
    claude) claude -p "$prompt" ;;
    codex)  codex exec "$prompt" ;;
    agy)    agy -p "$prompt" ;;
    *) echo "Unsupported --cli '$CLI'. Set PERSIST_CLI='...' instead." >&2; exit 2 ;;
  esac
}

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
  run_once "$prompt"
  sleep "$SLEEP_SECS"
done

echo "[loop] reached MAX_ITERS=$MAX_ITERS"
