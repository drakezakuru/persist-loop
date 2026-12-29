#!/usr/bin/env python3
"""Universal Stop hook for /persist v2.0 autonomous loops.

Combines:
  - OpenAI Codex:      checks `## Global goal`, `## Open loops`, and `## Backlog`
  - Ralph Wiggum:      optional deterministic `## Verify` gate (`PERSIST_RUN_VERIFY=1`)
  - River Pilot:       compact `.agent/scratchpad.md` state + strict safety brakes

Supports multiple agent harness payload schemas:
  --format agy     (default) Antigravity 2.0 / CLI: returns {"decision": "continue", "reason": ...}
  --format zcode   ZCode CLI (Claude-style):       returns {"decision": "block", "reason": ...}
  --format claude  Claude Code (alias of zcode):   returns {"decision": "block", "reason": ...}

Environment knobs:
  PERSIST_MAX_CONTINUES   max consecutive auto-continuations per user turn (default: 6)
  PERSIST_RUN_VERIFY      set to "1" to run `## Verify` shell command before allowing `done`
  PERSIST_VERIFY_TIMEOUT  seconds for `## Verify` command timeout (default: 60)
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

MAX_CONTINUES = int(os.environ.get("PERSIST_MAX_CONTINUES", "6"))
RUN_VERIFY = os.environ.get("PERSIST_RUN_VERIFY", "0") == "1"
VERIFY_TIMEOUT = int(os.environ.get("PERSIST_VERIFY_TIMEOUT", "60"))
STOP_STATUSES = {"paused", "waiting-user", "stopped"}


def find_scratchpad(payload: dict) -> Path | None:
    candidates: list[Path] = []
    cwd = payload.get("cwd")
    if cwd:
        p = Path(cwd)
        candidates.append(p / ".agent" / "scratchpad.md")
        for parent in p.parents:
            if (parent / ".git").exists() or (parent / ".agent" / "scratchpad.md").exists():
                candidates.append(parent / ".agent" / "scratchpad.md")
                break
    for wp in payload.get("workspacePaths") or []:
        candidates.append(Path(wp) / ".agent" / "scratchpad.md")
    seen: set[str] = set()
    for c in candidates:
        key = str(c)
        if key in seen:
            continue
        seen.add(key)
        if c.is_file():
            return c
    return None


def section_body(text: str, heading: str) -> str:
    pattern = rf"(?is)^##\s*{re.escape(heading)}\s*\n(.*?)(?=^##\s|\Z)"
    m = re.search(pattern, text, re.MULTILINE)
    return m.group(1).strip() if m else ""


def parse_status(text: str) -> str:
    head = "\n".join(text.splitlines()[:8]).upper()
    if "PAUSED" in head and "## STATUS" not in head:
        return "paused"
    body = section_body(text, "Status")
    if not body:
        return ""
    first_line = body.splitlines()[0].strip().lower()
    return re.split(r"[\s|—:]+", first_line, maxsplit=1)[0]


def unchecked_items(text: str, heading: str) -> list[str]:
    body = section_body(text, heading)
    if not body:
        return []
    return [line.strip() for line in body.splitlines() if re.match(r"^\s*-\s*\[\s\]\s+", line)]


def parse_verify_cmd(text: str) -> str:
    body = section_body(text, "Verify")
    if not body:
        return ""
    # Support optional fenced code block or plain first non-comment line
    fence = re.search(r"```(?:sh|bash|shell)?\s*\n(.*?)\n```", body, re.DOTALL | re.IGNORECASE)
    if fence:
        return fence.group(1).strip()
    for line in body.splitlines():
        s = line.strip()
        if s and not s.startswith("#") and s.lower() not in {"none", "n/a", "-"}:
            return s
    return ""


def run_verify(cmd: str, workdir: Path) -> tuple[bool, str]:
    try:
        res = subprocess.run(
            cmd,
            shell=True,
            cwd=str(workdir),
            capture_output=True,
            text=True,
            timeout=VERIFY_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        return False, f"timeout after {VERIFY_TIMEOUT}s"
    except Exception as exc:
        return False, f"error: {exc}"
    if res.returncode == 0:
        return True, ""
    tail = (res.stderr or res.stdout or "").strip()[-400:]
    return False, f"exit {res.returncode}: {tail}"


def counter_path(conv_id: str, scratchpad: Path) -> Path:
    safe = re.sub(r"[^a-zA-Z0-9._-]+", "_", conv_id or "default")[:80]
    return scratchpad.parent / f".persist-continues-{safe}.json"


def read_count(path: Path) -> int:
    try:
        return int(json.loads(path.read_text(encoding="utf-8")).get("count", 0))
    except Exception:
        return 0


def write_count(path: Path, count: int) -> None:
    try:
        if count <= 0:
            path.unlink(missing_ok=True)
        else:
            path.write_text(json.dumps({"count": count}), encoding="utf-8")
    except Exception:
        pass


def detect_format(argv: list[str]) -> str:
    for i, arg in enumerate(argv):
        if arg == "--format" and i + 1 < len(argv):
            return argv[i + 1].strip().lower()
        if arg.startswith("--format="):
            return arg.split("=", 1)[1].strip().lower()
    return "agy"


def main() -> int:
    fmt = detect_format(sys.argv[1:])
    claude_style = fmt in {"zcode", "claude"}
    try:
        payload = json.load(sys.stdin)
    except Exception:
        print("{}")
        return 0

    if not claude_style:
        if payload.get("terminationReason") != "NO_TOOL_CALL":
            print("{}")
            return 0
        conv_id = str(payload.get("conversationId") or "default")
        continuation_active = bool(payload.get("continuationActive", False))
        decision_value = "continue"
    else:
        conv_id = str(payload.get("session_id") or payload.get("conversationId") or "default")
        continuation_active = bool(payload.get("stop_hook_active", False))
        decision_value = "block"

    scratchpad = find_scratchpad(payload)
    if not scratchpad:
        print("{}")
        return 0

    cpath = counter_path(conv_id, scratchpad)
    if not continuation_active:
        count = 0
        write_count(cpath, 0)
    else:
        count = read_count(cpath)

    try:
        text = scratchpad.read_text(encoding="utf-8", errors="replace")
    except Exception:
        print("{}")
        return 0

    status = parse_status(text)
    loops = unchecked_items(text, "Open loops")
    backlog = unchecked_items(text, "Backlog")

    if status in STOP_STATUSES:
        write_count(cpath, 0)
        print("{}")
        return 0
    if status not in {"active", "waiting-external", "done"}:
        write_count(cpath, 0)
        print("{}")
        return 0

    if count >= MAX_CONTINUES:
        write_count(cpath, 0)
        print("{}")
        return 0

    verify_failure = ""
    if status == "done" and RUN_VERIFY:
        verify_cmd = parse_verify_cmd(text)
        if verify_cmd:
            ok, detail = run_verify(verify_cmd, scratchpad.parent.parent)
            if not ok:
                verify_failure = f"Verify failed ({verify_cmd}) -> {detail}"

    if status == "waiting-external" and not loops:
        write_count(cpath, 0)
        print("{}")
        return 0

    if status == "done" and not loops and not backlog and not verify_failure:
        write_count(cpath, 0)
        print("{}")
        return 0

    next_count = count + 1
    write_count(cpath, next_count)

    if verify_failure:
        reason = (
            f"[/persist v2 {next_count}/{MAX_CONTINUES}] Нельзя завершить как done: "
            f"{verify_failure}. Исправь причину, перепроверь Verify и обнови {scratchpad}."
        )
    elif loops:
        preview = "; ".join(item[:90] for item in loops[:3])
        reason = (
            f"[/persist v2 {next_count}/{MAX_CONTINUES}] В {scratchpad} осталось "
            f"{len(loops)} открытых задач: {preview}. Не сдавай ход (и не прячь за "
            "waiting-external/done): сделай следующий реальный шаг (код/тест/замер), "
            "обнови scratchpad и двигайся дальше."
        )
    elif backlog:
        preview = "; ".join(item[:90] for item in backlog[:3])
        reason = (
            f"[/persist v2 {next_count}/{MAX_CONTINUES}] Open loops пуст, но в ## Backlog "
            f"осталось {len(backlog)} задач: {preview}. Перенеси следующую самую важную "
            f"в ## Open loops, держи Status = active и начинай делать в {scratchpad}."
        )
    else:
        reason = (
            f"[/persist v2 {next_count}/{MAX_CONTINUES}] Status=active, Open loops и Backlog "
            f"пусты в {scratchpad}. Сверься с ## Global goal, ROADMAP/TODO/docs/AGENTS.md: "
            "проведи 1 проактивный аудит (недоделанные глобальные фичи, слабая метрика, "
            "негативные тесты, узкое место), добавь 1–3 реальные задачи и начни первую. "
            "Если глобальная цель реально исчерпана — переведи Status в done."
        )

    print(json.dumps({"decision": decision_value, "reason": reason}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
