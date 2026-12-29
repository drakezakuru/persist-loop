#!/usr/bin/env python3
"""Universal Stop hook for /persist v3.0 autonomous loops.

Combines:
  - OpenAI Codex:      checks `## Global goal`, `## Open loops`, and `## Backlog`
  - Ralph Wiggum:      optional `.agent/prd.json` (`passes: false/true` contract)
                       + optional deterministic `## Verify` gate (`PERSIST_RUN_VERIFY=1`)
  - loop-engineering:  Maker/Checker audit gate before allowing `waiting-external` / `done`
  - River Pilot:       compact `.agent/scratchpad.md` (<=16 KB) + strict safety brakes

Supports multiple agent harness payload schemas:
  --format agy     (default) Antigravity 2.0 / CLI: returns {"decision": "continue", "reason": ...}
  --format zcode   ZCode CLI (Claude-style):       returns {"decision": "block", "reason": ...}
  --format claude  Claude Code (alias of zcode):   returns {"decision": "block", "reason": ...}

Environment knobs:
  PERSIST_MAX_CONTINUES   max auto-continuations per turn (default: 0 = unlimited!)
  PERSIST_MAX_STALL       stop after N identical no-progress ticks (default: 4; 0 = unlimited)
  PERSIST_RUN_VERIFY      set to "1" to run `## Verify` shell command before allowing `done`
  PERSIST_VERIFY_TIMEOUT  seconds for `## Verify` command timeout (default: 60)
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path


def _env_int(name: str, default: int, minimum: int = 1) -> int:
    try:
        return max(minimum, int(os.environ.get(name, str(default)).strip()))
    except Exception:
        return default


MAX_CONTINUES = _env_int("PERSIST_MAX_CONTINUES", 0, 0)
MAX_STALL = _env_int("PERSIST_MAX_STALL", 4, 0)
RUN_VERIFY = os.environ.get("PERSIST_RUN_VERIFY", "0").strip() == "1"
VERIFY_TIMEOUT = _env_int("PERSIST_VERIFY_TIMEOUT", 60, 1)
MAX_SCRATCHPAD_BYTES = 16 * 1024
STOP_STATUSES = {"paused", "waiting-user", "stopped"}


def find_scratchpad(payload: dict) -> Path | None:
    candidates: list[Path] = []
    cwd = payload.get("cwd")
    if cwd:
        p = Path(cwd).expanduser().resolve()
        candidates.append(p / ".agent" / "scratchpad.md")
        for parent in p.parents:
            sp = parent / ".agent" / "scratchpad.md"
            candidates.append(sp)
            if sp.is_file():
                break
    for wp in payload.get("workspacePaths") or []:
        if wp:
            candidates.append(Path(wp).expanduser().resolve() / ".agent" / "scratchpad.md")
    seen: set[str] = set()
    for c in candidates:
        key = str(c)
        if key in seen:
            continue
        seen.add(key)
        if c.is_file():
            return c
    return None


def _strip_fences(lines: list[str]) -> list[tuple[str, bool]]:
    """Return (line, in_fence) pairs so headings/tasks inside code blocks are ignored."""
    out: list[tuple[str, bool]] = []
    in_fence = False
    for line in lines:
        if re.match(r"^\s*```", line):
            in_fence = not in_fence
            out.append((line, True))
            continue
        out.append((line, in_fence))
    return out


def section_body(text: str, heading: str) -> str:
    lines = text.splitlines()
    tagged = _strip_fences(lines)
    hpat = re.compile(rf"(?i)^##\s*{re.escape(heading)}(?:\s*[:—=-]\s*(.*))?\s*$")
    any_h = re.compile(r"^##\s+\S")
    collected: list[str] = []
    inside = False
    for line, in_fence in tagged:
        if not inside:
            if not in_fence:
                m = hpat.match(line)
                if m:
                    inside = True
                    inline = (m.group(1) or "").strip()
                    if inline:
                        collected.append(inline)
            continue
        if not in_fence and any_h.match(line):
            break
        collected.append(line)
    return "\n".join(collected).strip()


def parse_status(text: str) -> str:
    # An explicit standalone PAUSED marker at the top always overrides `## Status`.
    for line, in_fence in _strip_fences(text.splitlines()[:8]):
        if not in_fence and re.match(r"^\s*(?:#+\s*)?PAUSED(?:\b|\s*[:—=-])", line.strip()):
            return "paused"
    body = section_body(text, "Status")
    if not body:
        return ""
    first_line = body.splitlines()[0].strip().lower()
    first_line = re.sub(r"^[-*+]\s+", "", first_line)
    first_line = first_line.strip("`*_ ")
    return re.split(r"[\s|—:]+", first_line, maxsplit=1)[0]


def unchecked_items(text: str, heading: str) -> list[str]:
    body = section_body(text, heading)
    if not body:
        return []
    task_re = re.compile(r"^\s*(?:[-*+]|\d+\.)\s*\[\s\]\s+")
    return [line.strip() for line, in_fence in _strip_fences(body.splitlines()) if not in_fence and task_re.match(line)]


def pending_prd_items(scratchpad: Path) -> list[str]:
    """Read optional `.agent/prd.json` (snarktank/ralph style) and return items with passes != true."""
    prd = scratchpad.parent / "prd.json"
    if not prd.is_file():
        return []
    try:
        raw = json.loads(prd.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        return ["prd.json: invalid JSON (fix before stopping)"]
    if isinstance(raw, list):
        items = raw
    elif isinstance(raw, dict):
        items = raw.get("tasks") or raw.get("userStories") or raw.get("items") or []
    else:
        return ["prd.json: expected list or object with tasks/userStories"]
    if not isinstance(items, list):
        return ["prd.json: tasks must be a list"]
    pending: list[str] = []
    for idx, item in enumerate(items, 1):
        if not isinstance(item, dict):
            continue
        if item.get("passes") is True:
            continue
        tid = str(item.get("id") or f"#{idx}")
        title = str(item.get("title") or item.get("description") or "untitled")[:90]
        pending.append(f"{tid}: {title}")
    return pending


def parse_verify_cmd(text: str) -> str:
    body = section_body(text, "Verify")
    if not body:
        return ""
    fence = re.search(r"```(?:sh|bash|shell)?\s*\r?\n(.*?)\r?\n```", body, re.DOTALL | re.IGNORECASE)
    if fence:
        return fence.group(1).strip()
    for line in body.splitlines():
        s = line.strip()
        if s and not s.startswith("#") and s.lower() not in {"none", "n/a", "-"}:
            if s.startswith("`") and s.endswith("`") and len(s) >= 2 and s.count("`") == 2:
                s = s[1:-1].strip()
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


def _progress_sig(workdir: Path, text: str) -> str:
    """Hash meaningful progress: (status, open loops, backlog) + git HEAD/diff/untracked stats.

    Excludes prose/timestamps in scratchpad.md and `.agent/.persist-state-*.json` so:
      - mere timestamp churn cannot defeat MAX_STALL, and
      - editing an already-dirty tracked/untracked file DOES reset stall.
    """
    h = hashlib.sha1()
    h.update(parse_status(text).encode("utf-8", errors="replace"))
    h.update(b"\0")
    h.update("\n".join(unchecked_items(text, "Open loops")).encode("utf-8", errors="replace"))
    h.update(b"\0")
    h.update("\n".join(unchecked_items(text, "Backlog")).encode("utf-8", errors="replace"))
    parts = [h.hexdigest()[:12]]
    try:
        head = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=str(workdir), capture_output=True, text=True, timeout=3
        )
        if head.returncode == 0:
            parts.append(head.stdout.strip()[:12])
        diff = subprocess.run(
            ["git", "diff", "--no-color", "--", ".", ":!.agent/.persist-state-*.json"],
            cwd=str(workdir), capture_output=True, text=True, timeout=5,
        )
        cdiff = subprocess.run(
            ["git", "diff", "--cached", "--no-color", "--", ".", ":!.agent/.persist-state-*.json"],
            cwd=str(workdir), capture_output=True, text=True, timeout=5,
        )
        dh = hashlib.sha1()
        if diff.returncode == 0:
            dh.update(diff.stdout.encode("utf-8", errors="replace"))
        dh.update(b"\0")
        if cdiff.returncode == 0:
            dh.update(cdiff.stdout.encode("utf-8", errors="replace"))
        parts.append(dh.hexdigest()[:12])
        others = subprocess.run(
            ["git", "ls-files", "--others", "--exclude-standard"],
            cwd=str(workdir), capture_output=True, text=True, timeout=3,
        )
        if others.returncode == 0:
            oh = hashlib.sha1()
            for rel in sorted(others.stdout.splitlines()):
                if ".persist-state-" in rel:
                    continue
                fp = workdir / rel
                try:
                    st = fp.stat()
                    oh.update(f"{rel}:{st.st_size}:{st.st_mtime_ns}\n".encode("utf-8", errors="replace"))
                except OSError:
                    continue
            parts.append(oh.hexdigest()[:12])
    except Exception:
        pass
    return ":".join(parts)


def state_path(conv_id: str, scratchpad: Path) -> Path:
    safe = re.sub(r"[^a-zA-Z0-9._-]+", "_", conv_id or "default")[:80]
    return scratchpad.parent / f".persist-state-{safe}.json"


def read_state(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def write_state(path: Path, data: dict | None) -> None:
    try:
        if not data:
            path.unlink(missing_ok=True)
        else:
            path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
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

    spath = state_path(conv_id, scratchpad)
    if not continuation_active:
        state: dict = {"count": 0, "capped": False, "stall": 0, "sig": "", "audit": 0}
    else:
        state = read_state(spath)
        state.setdefault("count", 0)
        state.setdefault("capped", False)
        state.setdefault("stall", 0)
        state.setdefault("sig", "")
        state.setdefault("audit", 0)

    # Never re-arm after hitting MAX_CONTINUES within the same continuation turn.
    if continuation_active and state.get("capped"):
        print("{}")
        return 0

    try:
        text = scratchpad.read_text(encoding="utf-8", errors="replace")
    except Exception:
        print("{}")
        return 0

    status = parse_status(text)
    loops = unchecked_items(text, "Open loops")
    backlog = unchecked_items(text, "Backlog")
    prd_pending = pending_prd_items(scratchpad)

    if status in STOP_STATUSES or status not in {"active", "waiting-external", "done"}:
        write_state(spath, None)
        print("{}")
        return 0

    count = int(state.get("count", 0))
    if MAX_CONTINUES > 0 and count >= MAX_CONTINUES:
        state["capped"] = True
        write_state(spath, state)
        print("{}")
        return 0

    verify_failure = ""
    if status == "done" and RUN_VERIFY:
        verify_cmd = parse_verify_cmd(text)
        if verify_cmd:
            ok, detail = run_verify(verify_cmd, scratchpad.parent.parent)
            if not ok:
                verify_failure = f"Verify failed ({verify_cmd}) -> {detail}"

    audit_count = int(state.get("audit", 0))
    if status == "waiting-external" and not prd_pending and not loops and not backlog and audit_count >= 1:
        write_state(spath, None)
        print("{}")
        return 0

    if status == "done" and not prd_pending and not loops and not backlog and not verify_failure:
        write_state(spath, None)
        print("{}")
        return 0

    sig = _progress_sig(scratchpad.parent.parent, text)
    if prd_pending:
        sig += ":" + hashlib.sha1("\n".join(prd_pending).encode("utf-8", errors="replace")).hexdigest()[:8]
    stall = int(state.get("stall", 0)) + 1 if (state.get("sig") and sig == state.get("sig")) else 0
    if MAX_STALL > 0 and stall >= MAX_STALL:
        state["capped"] = True
        state["stall"] = stall
        write_state(spath, state)
        print("{}")
        return 0
    next_count = count + 1
    next_audit = audit_count + (1 if (status == "waiting-external" and not prd_pending and not loops and not backlog) else 0)
    write_state(spath, {"count": next_count, "capped": False, "stall": stall, "sig": sig, "audit": next_audit})
    tag = f"{next_count}/{MAX_CONTINUES}" if MAX_CONTINUES > 0 else f"#{next_count} ∞"

    notes: list[str] = []
    if len(text.encode("utf-8")) > MAX_SCRATCHPAD_BYTES:
        notes.append("ВАЖНО: scratchpad >16 КБ — сжать закрытые [x] и старые решения.")
    if stall >= 2:
        stall_tag = f"{stall}/{MAX_STALL}" if MAX_STALL > 0 else str(stall)
        notes.append(f"ВНИМАНИЕ: прогресс не сдвинулся ({stall_tag}) — смени подход, проверь корень проблемы или зафиксируй блокер в Deferred.")

    if verify_failure:
        reason = (
            f"[/persist v3.0 {tag}] Нельзя завершить как done: "
            f"{verify_failure}. Исправь причину, перепроверь Verify и обнови {scratchpad}."
        )
    elif prd_pending:
        preview = "; ".join(prd_pending[:3])
        reason = (
            f"[/persist v3.0 {tag}] В .agent/prd.json осталось {len(prd_pending)} непройденных "
            f"задач (passes != true): {preview}. Нельзя уходить в waiting-external/done — "
            "возьми следующую, реализуй, проверь реальным тестом (Maker -> Checker) и только потом ставь passes: true."
        )
    elif loops:
        preview = "; ".join(item[:90] for item in loops[:3])
        reason = (
            f"[/persist v3.0 {tag}] В {scratchpad} осталось "
            f"{len(loops)} открытых задач: {preview}. Не сдавай ход (и не прячь за "
            "waiting-external/done): сделай следующий реальный шаг (код/тест/замер), "
            "обнови scratchpad и двигайся дальше."
        )
    elif backlog:
        preview = "; ".join(item[:90] for item in backlog[:3])
        reason = (
            f"[/persist v3.0 {tag}] Open loops пуст, но в ## Backlog "
            f"осталось {len(backlog)} задач: {preview}. Перенеси следующую самую важную "
            f"в ## Open loops, держи Status = active и начинай делать в {scratchpad}."
        )
    else:
        reason = (
            f"[/persist v3.0 {tag}] Open loops и Backlog пусты в {scratchpad} (Status={status}). "
            "Сделай Maker/Checker сверку: перечитай изначальный запрос пользователя, ## Global goal, "
            "PLAN_*.md/ROADMAP/TODO/docs/AGENTS.md и непокрытые модули без тестов (при наличии субагентов — "
            "прогони read-only критика). Если осталось хоть что-то недоделанное — добавь 1–3 задачи в Open loops "
            "или .agent/prd.json, верни Status = active и делай первую. Уходи в waiting-external/done только "
            "если после этой сверки локальной работы реально 0."
        )

    if notes:
        reason = f"{reason} {' '.join(notes)}"

    print(json.dumps({"decision": decision_value, "reason": reason}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
