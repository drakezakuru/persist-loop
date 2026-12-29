#!/usr/bin/env python3
"""Universal Stop hook for /persist autonomous loops.

Supports multiple agent harness payload schemas:
  --format agy     (default) Antigravity 2.0 / CLI: returns {"decision": "continue", "reason": ...}
  --format zcode   ZCode CLI (Claude-style):       returns {"decision": "block", "reason": ...}
  --format claude  Claude Code (alias of zcode):   returns {"decision": "block", "reason": ...}

Safety brakes:
  - Never fires if `.agent/scratchpad.md` does not exist.
  - Only fires when `## Status` is `active`.
  - Immediately yields on `paused`, `done`, `waiting-external`, `waiting-user`, `stopped`.
  - Immediately yields on `USER_CANCELED`, `ERROR`, budget exhaustion, etc. (agy mode).
  - Caps consecutive auto-continuations per user turn (default: 6, env `PERSIST_MAX_CONTINUES`).
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

MAX_CONTINUES = int(os.environ.get("PERSIST_MAX_CONTINUES", "6"))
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


def parse_status(text: str) -> str:
    head = "\n".join(text.splitlines()[:8]).upper()
    if "PAUSED" in head and "## STATUS" not in head:
        return "paused"
    m = re.search(r"(?im)^##\s*Status\s*\n+\s*([^\n#]+)", text)
    if not m:
        return ""
    raw = m.group(1).strip().lower()
    return re.split(r"[\s|—:]+", raw, maxsplit=1)[0]


def open_loops(text: str) -> list[str]:
    m = re.search(r"(?is)^##\s*Open loops\s*\n(.*?)(?=^##\s|\Z)", text, re.MULTILINE)
    if not m:
        return []
    return [line.strip() for line in m.group(1).splitlines() if re.match(r"^\s*-\s*\[\s\]\s+", line)]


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
    loops = open_loops(text)
    if status in STOP_STATUSES:
        write_count(cpath, 0)
        print("{}")
        return 0
    # Do not let agents escape via `waiting-external` or `done` while unchecked local tasks remain.
    if status in {"waiting-external", "done"} and not loops:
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

    next_count = count + 1
    write_count(cpath, next_count)

    if loops:
        preview = "; ".join(l[:100] for l in loops[:3])
        reason = (
            f"[/persist hook {next_count}/{MAX_CONTINUES}] Status=active и в "
            f"{scratchpad} осталось {len(loops)} открытых задач: {preview}. "
            "Не сдавай ход: сделай следующий реальный шаг (код/тест/замер/улучшение), "
            "обнови scratchpad и двигайся дальше. Если реально всё заблокировано на внешнем "
            "процессе — поставь короткий schedule и смени Status на waiting-external."
        )
    else:
        reason = (
            f"[/persist hook {next_count}/{MAX_CONTINUES}] Status=active, но Open loops пуст в "
            f"{scratchpad}. Проведи один проактивный аудит: найди самую слабую метрику, "
            "непокрытые негативные тесты, мёртвый код или реальное узкое место — "
            "добавь 1–3 конкретные задачи в Open loops и начни первую. "
            "Если улучшать реально нечего или ждёшь внешний процесс — переведи Status в done "
            "или waiting-external."
        )

    print(json.dumps({"decision": decision_value, "reason": reason}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
