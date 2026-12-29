#!/usr/bin/env python3
"""Automated positive + negative tests for persist_stop.py and install.py."""
from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / "hooks" / "persist_stop.py"
INSTALLER = ROOT / "install.py"


def run_hook(args: list[str], payload: dict) -> dict:
    out = subprocess.check_output(["python3", str(HOOK), *args], input=json.dumps(payload), text=True)
    return json.loads(out)


def test_hook_modes() -> None:
    with tempfile.TemporaryDirectory() as d:
        ag = Path(d) / ".agent"
        ag.mkdir()
        sp = ag / "scratchpad.md"

        # Negative: no scratchpad
        assert run_hook([], {"cwd": d, "terminationReason": "NO_TOOL_CALL"}) == {}

        # Positive: agy active + open loops
        sp.write_text("# S\n\n## Status\nactive\n\n## Open loops\n- [ ] fix FPR\n- [x] done\n", encoding="utf-8")
        r = run_hook([], {"cwd": d, "conversationId": "a1", "terminationReason": "NO_TOOL_CALL", "continuationActive": False})
        assert r.get("decision") == "continue" and "1/6" in r["reason"] and "1 открытых" in r["reason"], r

        # Positive: empty open loops triggers proactive audit
        sp.write_text("# S\n\n## Status\nactive\n\n## Open loops\n- [x] done\n", encoding="utf-8")
        r2 = run_hook([], {"cwd": d, "conversationId": "a1", "terminationReason": "NO_TOOL_CALL", "continuationActive": True})
        assert r2.get("decision") == "continue" and "2/6" in r2["reason"] and "проактивный аудит" in r2["reason"], r2

        # Negative: USER_CANCELED / ERROR / paused / waiting-external / done
        assert run_hook([], {"cwd": d, "conversationId": "a1", "terminationReason": "USER_CANCELED", "continuationActive": True}) == {}
        assert run_hook([], {"cwd": d, "conversationId": "a1", "terminationReason": "ERROR", "continuationActive": True}) == {}
        for st in ("paused", "waiting-user", "stopped"):
            sp.write_text(f"# S\n\n## Status\n{st}\n\n## Open loops\n- [ ] x\n", encoding="utf-8")
            assert run_hook([], {"cwd": d, "conversationId": "a1", "terminationReason": "NO_TOOL_CALL", "continuationActive": True}) == {}, st

        # waiting-external / done WITH unchecked open loops MUST continue (no escape hatch!)
        for st in ("waiting-external", "done"):
            sp.write_text(f"# S\n\n## Status\n{st}\n\n## Open loops\n- [ ] fix flaky test\n", encoding="utf-8")
            rw = run_hook([], {"cwd": d, "conversationId": "a1", "terminationReason": "NO_TOOL_CALL", "continuationActive": True})
            assert rw.get("decision") == "continue", (st, rw)

            # Without unchecked open loops they MAY stop
            sp.write_text(f"# S\n\n## Status\n{st}\n\n## Open loops\n- [x] all local done\n", encoding="utf-8")
            assert run_hook([], {"cwd": d, "conversationId": "a1", "terminationReason": "NO_TOOL_CALL", "continuationActive": True}) == {}, st

        # Positive: zcode & claude modes return "block"
        sp.write_text("# S\n\n## Status\nactive\n\n## Open loops\n- [ ] x\n", encoding="utf-8")
        for fmt in ("zcode", "claude"):
            rz1 = run_hook(["--format", fmt], {"cwd": d, "session_id": f"s-{fmt}", "stop_hook_active": False})
            assert rz1.get("decision") == "block" and "1/6" in rz1["reason"], (fmt, rz1)
            rz2 = run_hook(["--format", fmt], {"cwd": d, "session_id": f"s-{fmt}", "stop_hook_active": True})
            assert rz2.get("decision") == "block" and "2/6" in rz2["reason"], (fmt, rz2)

        # Negative: continuation cap reached
        (ag / ".persist-continues-s-zcode.json").write_text(json.dumps({"count": 6}), encoding="utf-8")
        assert run_hook(["--format", "zcode"], {"cwd": d, "session_id": "s-zcode", "stop_hook_active": True}) == {}


def test_installer_roundtrip() -> None:
    with tempfile.TemporaryDirectory() as h:
        home = Path(h)
        (home / ".gemini" / "config").mkdir(parents=True)
        (home / ".gemini" / "config" / "hooks.json").write_text('{"other": {}}\n', encoding="utf-8")
        (home / ".zcode" / "cli").mkdir(parents=True)
        (home / ".zcode" / "cli" / "config.json").write_text('{"hooks": {"events": {"PreToolUse": [{"matcher": "Bash"}]}}}\n', encoding="utf-8")
        (home / ".claude").mkdir(parents=True)
        (home / ".agents").mkdir(parents=True)

        # Dry run must not write
        subprocess.check_call(["python3", str(INSTALLER), "--home", str(home), "--dry-run"])
        assert not (home / ".gemini" / "config" / "skills" / "persist" / "SKILL.md").exists()

        # Real install
        subprocess.check_call(["python3", str(INSTALLER), "--home", str(home)])
        assert (home / ".persist-loop" / "persist_stop.py").exists()
        assert (home / ".gemini" / "config" / "skills" / "persist" / "SKILL.md").exists()
        assert (home / ".zcode" / "skills" / "persist" / "SKILL.md").exists()
        assert (home / ".claude" / "skills" / "persist" / "SKILL.md").exists()
        assert (home / ".agents" / "skills" / "persist" / "SKILL.md").exists()

        agy_hooks = json.loads((home / ".gemini" / "config" / "hooks.json").read_text(encoding="utf-8"))
        assert "other" in agy_hooks and "persist-stop-gate" in agy_hooks

        zcode_cfg = json.loads((home / ".zcode" / "cli" / "config.json").read_text(encoding="utf-8"))
        assert "PreToolUse" in zcode_cfg["hooks"]["events"] and "Stop" in zcode_cfg["hooks"]["events"]

        claude_cfg = json.loads((home / ".claude" / "settings.json").read_text(encoding="utf-8"))
        assert "Stop" in claude_cfg["hooks"]

        # Uninstall cleans only our entries
        subprocess.check_call(["python3", str(INSTALLER), "--home", str(home), "--uninstall"])
        assert not (home / ".persist-loop" / "persist_stop.py").exists()
        agy_after = json.loads((home / ".gemini" / "config" / "hooks.json").read_text(encoding="utf-8"))
        assert "other" in agy_after and "persist-stop-gate" not in agy_after
        zcode_after = json.loads((home / ".zcode" / "cli" / "config.json").read_text(encoding="utf-8"))
        assert "PreToolUse" in zcode_after["hooks"]["events"] and "Stop" not in zcode_after["hooks"]["events"]


if __name__ == "__main__":
    test_hook_modes()
    test_installer_roundtrip()
    print("ALL PERSIST-LOOP TESTS PASSED")
