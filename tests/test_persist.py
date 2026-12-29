#!/usr/bin/env python3
"""Automated positive + negative tests for persist_stop.py v2.0, install.py, and loop.sh."""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / "hooks" / "persist_stop.py"
INSTALLER = ROOT / "install.py"
LOOP = ROOT / "loop.sh"


def run_hook(args: list[str], payload: dict, env_extra: dict[str, str] | None = None) -> dict:
    env = os.environ.copy()
    if env_extra:
        env.update(env_extra)
    out = subprocess.check_output(["python3", str(HOOK), *args], input=json.dumps(payload), text=True, env=env)
    return json.loads(out)


def test_hook_modes_v2() -> None:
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

        # Positive: empty open loops + non-empty Backlog pulls from Backlog
        sp.write_text("# S\n\n## Status\nactive\n\n## Open loops\n- [x] done\n\n## Backlog\n- [ ] add montage presets\n", encoding="utf-8")
        rb = run_hook([], {"cwd": d, "conversationId": "a1", "terminationReason": "NO_TOOL_CALL", "continuationActive": True})
        assert rb.get("decision") == "continue" and "Backlog" in rb["reason"], rb

        # Positive: done + non-empty Backlog MUST continue (no early done escape!)
        sp.write_text("# S\n\n## Status\ndone\n\n## Open loops\n- [x] deploy\n\n## Backlog\n- [ ] add montage presets\n", encoding="utf-8")
        rdb = run_hook([], {"cwd": d, "conversationId": "a1", "terminationReason": "NO_TOOL_CALL", "continuationActive": True})
        assert rdb.get("decision") == "continue" and "Backlog" in rdb["reason"], rdb

        # Positive: empty open loops & backlog -> proactive audit against Global goal
        sp.write_text("# S\n\n## Status\nactive\n\n## Global goal\nFull pipeline\n\n## Open loops\n- [x] done\n", encoding="utf-8")
        r2 = run_hook([], {"cwd": d, "conversationId": "a1", "terminationReason": "NO_TOOL_CALL", "continuationActive": True})
        assert r2.get("decision") == "continue" and "Global goal" in r2["reason"], r2

        # Verify gate (PERSIST_RUN_VERIFY=1): failing verify blocks `done`, passing allows `done`
        sp.write_text("# S\n\n## Status\ndone\n\n## Verify\npython3 -c \"raise SystemExit(1)\"\n\n## Open loops\n- [x] done\n", encoding="utf-8")
        rv_fail = run_hook([], {"cwd": d, "conversationId": "v1", "terminationReason": "NO_TOOL_CALL", "continuationActive": False}, {"PERSIST_RUN_VERIFY": "1"})
        assert rv_fail.get("decision") == "continue" and "Verify failed" in rv_fail["reason"], rv_fail

        sp.write_text("# S\n\n## Status\ndone\n\n## Verify\npython3 -c \"raise SystemExit(0)\"\n\n## Open loops\n- [x] done\n", encoding="utf-8")
        rv_ok = run_hook([], {"cwd": d, "conversationId": "v1", "terminationReason": "NO_TOOL_CALL", "continuationActive": True}, {"PERSIST_RUN_VERIFY": "1"})
        assert rv_ok == {}, rv_ok

        # Negative: USER_CANCELED / ERROR / paused / waiting-user / stopped
        assert run_hook([], {"cwd": d, "conversationId": "a1", "terminationReason": "USER_CANCELED", "continuationActive": True}) == {}
        assert run_hook([], {"cwd": d, "conversationId": "a1", "terminationReason": "ERROR", "continuationActive": True}) == {}
        for st in ("paused", "waiting-user", "stopped"):
            sp.write_text(f"# S\n\n## Status\n{st}\n\n## Open loops\n- [ ] x\n", encoding="utf-8")
            assert run_hook([], {"cwd": d, "conversationId": "a1", "terminationReason": "NO_TOOL_CALL", "continuationActive": True}) == {}, st

        # waiting-external WITH unchecked open loops MUST continue
        sp.write_text("# S\n\n## Status\nwaiting-external\n\n## Open loops\n- [ ] fix flaky test\n", encoding="utf-8")
        rw = run_hook([], {"cwd": d, "conversationId": "a1", "terminationReason": "NO_TOOL_CALL", "continuationActive": True})
        assert rw.get("decision") == "continue", rw

        # waiting-external with NO open loops MAY stop
        sp.write_text("# S\n\n## Status\nwaiting-external\n\n## Open loops\n- [x] done\n", encoding="utf-8")
        assert run_hook([], {"cwd": d, "conversationId": "a1", "terminationReason": "NO_TOOL_CALL", "continuationActive": True}) == {}

        # ZCode & Claude modes return "block"
        sp.write_text("# S\n\n## Status\nactive\n\n## Open loops\n- [ ] x\n", encoding="utf-8")
        for fmt in ("zcode", "claude"):
            rz1 = run_hook(["--format", fmt], {"cwd": d, "session_id": f"s-{fmt}", "stop_hook_active": False})
            assert rz1.get("decision") == "block" and "1/6" in rz1["reason"], (fmt, rz1)

        # Negative: continuation cap reached
        (ag / ".persist-continues-s-zcode.json").write_text(json.dumps({"count": 6}), encoding="utf-8")
        assert run_hook(["--format", "zcode"], {"cwd": d, "session_id": "s-zcode", "stop_hook_active": True}) == {}


def test_loop_sh_dry_run() -> None:
    with tempfile.TemporaryDirectory() as d:
        ag = Path(d) / ".agent"
        ag.mkdir()
        (ag / "scratchpad.md").write_text("# S\n\n## Status\nactive\n\n## Open loops\n- [ ] x\n", encoding="utf-8")
        out = subprocess.check_output(["bash", str(LOOP), "--cli", "codex", "--max", "3", "--dry-run"], cwd=d, text=True)
        assert "iteration 1/3" in out and "Backlog" in out and "Verify" in out, out

        (ag / "scratchpad.md").write_text("# S\n\n## Status\npaused\n", encoding="utf-8")
        out2 = subprocess.check_output(["bash", str(LOOP), "--cli", "codex", "--max", "3", "--dry-run"], cwd=d, text=True)
        assert "stopping at iteration 1: Status=paused" in out2, out2


def test_installer_roundtrip() -> None:
    with tempfile.TemporaryDirectory() as h:
        home = Path(h)
        (home / ".gemini" / "config").mkdir(parents=True)
        (home / ".gemini" / "config" / "hooks.json").write_text('{"other": {}}\n', encoding="utf-8")
        (home / ".zcode" / "cli").mkdir(parents=True)
        (home / ".zcode" / "cli" / "config.json").write_text('{"hooks": {"events": {"PreToolUse": [{"matcher": "Bash"}]}}}\n', encoding="utf-8")
        (home / ".claude").mkdir(parents=True)
        (home / ".agents").mkdir(parents=True)

        subprocess.check_call(["python3", str(INSTALLER), "--home", str(home), "--dry-run"])
        assert not (home / ".gemini" / "config" / "skills" / "persist" / "SKILL.md").exists()

        subprocess.check_call(["python3", str(INSTALLER), "--home", str(home)])
        assert (home / ".persist-loop" / "persist_stop.py").exists()
        assert (home / ".gemini" / "config" / "skills" / "persist" / "SKILL.md").exists()
        assert (home / ".zcode" / "skills" / "persist" / "SKILL.md").exists()
        assert (home / ".claude" / "skills" / "persist" / "SKILL.md").exists()
        assert (home / ".agents" / "skills" / "persist" / "SKILL.md").exists()

        subprocess.check_call(["python3", str(INSTALLER), "--home", str(home), "--uninstall"])
        assert not (home / ".persist-loop" / "persist_stop.py").exists()
        agy_after = json.loads((home / ".gemini" / "config" / "hooks.json").read_text(encoding="utf-8"))
        assert "other" in agy_after and "persist-stop-gate" not in agy_after


if __name__ == "__main__":
    test_hook_modes_v2()
    test_loop_sh_dry_run()
    test_installer_roundtrip()
    print("ALL PERSIST-LOOP V2 TESTS PASSED")
