#!/usr/bin/env python3
"""Automated positive + negative tests for persist_stop.py v2.1, install.py, loop.sh, and SKILL.md parity."""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / "hooks" / "persist_stop.py"
INSTALLER = ROOT / "install.py"
LOOP = ROOT / "loop.sh"
SKILL = ROOT / "SKILL.md"


def run_hook(args: list[str], payload: dict, env_extra: dict[str, str] | None = None) -> dict:
    env = os.environ.copy()
    if env_extra:
        env.update(env_extra)
    out = subprocess.check_output(["python3", str(HOOK), *args], input=json.dumps(payload), text=True, env=env)
    return json.loads(out)


def test_skill_embedded_hook_parity() -> None:
    skill_text = SKILL.read_text(encoding="utf-8")
    hook_text = HOOK.read_text(encoding="utf-8").strip()
    m = re.search(r"##\s*7\.\s*Self-Install.*?```python\s*\n(.*?)\n```", skill_text, re.DOTALL)
    assert m, "Embedded python block not found in SKILL.md Section 7"
    assert m.group(1).strip() == hook_text, "SKILL.md embedded persist_stop.py drifted from hooks/persist_stop.py"


def test_hook_modes_v21() -> None:
    with tempfile.TemporaryDirectory() as d:
        ag = Path(d) / ".agent"
        ag.mkdir()
        sp = ag / "scratchpad.md"

        # Malformed stdin -> safe {}
        bad = subprocess.check_output(["python3", str(HOOK)], input="{not json", text=True)
        assert json.loads(bad) == {}

        # Non-numeric env vars must not crash
        sp.write_text("# S\n\n## Status\nactive\n\n## Open loops\n- [ ] x\n", encoding="utf-8")
        rn = run_hook([], {"cwd": d, "conversationId": "env1", "terminationReason": "NO_TOOL_CALL", "continuationActive": False},
                      {"PERSIST_MAX_CONTINUES": "abc", "PERSIST_VERIFY_TIMEOUT": ""})
        assert rn.get("decision") == "continue" and "#1 ∞" in rn["reason"], rn

        # Prose word "paused" before Status (below line 8) must NOT pause loop
        sp.write_text(
            "# S\n\n## Global goal\nFix paused video playback\nline1\nline2\nline3\nline4\nline5\n\n## Status\nactive\n\n## Open loops\n- [ ] fix\n",
            encoding="utf-8",
        )
        assert run_hook([], {"cwd": d, "conversationId": "p1", "terminationReason": "NO_TOOL_CALL", "continuationActive": False}).get("decision") == "continue"

        # Standalone PAUSED line still pauses
        sp.write_text("# PAUSED\n\n## Open loops\n- [ ] x\n", encoding="utf-8")
        assert run_hook([], {"cwd": d, "conversationId": "p2", "terminationReason": "NO_TOOL_CALL", "continuationActive": False}) == {}

        # Inline `## Status: active`, markdown bold, CRLF
        sp.write_text("# S\r\n\r\n## Status: **active**\r\n\r\n## Open loops\r\n* [ ] star task\r\n1. [ ] num task\r\n", encoding="utf-8")
        ri = run_hook([], {"cwd": d, "conversationId": "in1", "terminationReason": "NO_TOOL_CALL", "continuationActive": False})
        assert ri.get("decision") == "continue" and "2 открытых" in ri["reason"], ri

        # Fenced code blocks ignored for headings/tasks
        sp.write_text("# S\n\n## Status\ndone\n\n## Open loops\n```md\n- [ ] fake task\n## Backlog\n- [ ] fake\n```\n- [x] real done\n", encoding="utf-8")
        assert run_hook([], {"cwd": d, "conversationId": "f1", "terminationReason": "NO_TOOL_CALL", "continuationActive": False}) == {}

        # waiting-external WITH Backlog MUST continue (no escape hatch!)
        sp.write_text("# S\n\n## Status\nwaiting-external\n\n## Open loops\n- [x] done\n\n## Backlog\n- [ ] next\n", encoding="utf-8")
        rw = run_hook([], {"cwd": d, "conversationId": "w1", "terminationReason": "NO_TOOL_CALL", "continuationActive": False})
        assert rw.get("decision") == "continue" and "Backlog" in rw["reason"], rw

        # waiting-external with NO loops and NO backlog triggers 1 Codex re-audit before allowing stop
        sp.write_text("# S\n\n## Status\nwaiting-external\n\n## Open loops\n- [x] done\n", encoding="utf-8")
        rwa = run_hook([], {"cwd": d, "conversationId": "w2", "terminationReason": "NO_TOOL_CALL", "continuationActive": False})
        assert rwa.get("decision") == "continue" and "PLAN_*.md" in rwa["reason"], rwa
        assert run_hook([], {"cwd": d, "conversationId": "w2", "terminationReason": "NO_TOOL_CALL", "continuationActive": True}) == {}

        # done + Backlog MUST continue
        sp.write_text("# S\n\n## Status\ndone\n\n## Backlog\n- [ ] montage\n", encoding="utf-8")
        assert run_hook([], {"cwd": d, "conversationId": "d1", "terminationReason": "NO_TOOL_CALL", "continuationActive": False}).get("decision") == "continue"

        # Verify gate (PERSIST_RUN_VERIFY=1) + timeout
        sp.write_text("# S\n\n## Status\ndone\n\n## Verify\npython3 -c \"raise SystemExit(1)\"\n", encoding="utf-8")
        rvf = run_hook([], {"cwd": d, "conversationId": "v1", "terminationReason": "NO_TOOL_CALL", "continuationActive": False}, {"PERSIST_RUN_VERIFY": "1"})
        assert rvf.get("decision") == "continue" and "Verify failed" in rvf["reason"], rvf

        sp.write_text("# S\n\n## Status\ndone\n\n## Verify\npython3 -c \"import time; time.sleep(3)\"\n", encoding="utf-8")
        rvt = run_hook([], {"cwd": d, "conversationId": "v2", "terminationReason": "NO_TOOL_CALL", "continuationActive": False},
                       {"PERSIST_RUN_VERIFY": "1", "PERSIST_VERIFY_TIMEOUT": "1"})
        assert rvt.get("decision") == "continue" and "timeout" in rvt["reason"], rvt

        sp.write_text("# S\n\n## Status\ndone\n\n## Verify\npython3 -c \"raise SystemExit(0)\"\n", encoding="utf-8")
        assert run_hook([], {"cwd": d, "conversationId": "v3", "terminationReason": "NO_TOOL_CALL", "continuationActive": False}, {"PERSIST_RUN_VERIFY": "1"}) == {}

        # Unlimited default: passes 10+ consecutive ticks while progressing (simulated via editing scratchpad)
        for i in range(1, 10):
            sp.write_text(f"# S\n\n## Status\nactive\n\n## Open loops\n- [ ] step {i}\n", encoding="utf-8")
            ru = run_hook([], {"cwd": d, "conversationId": "inf1", "terminationReason": "NO_TOOL_CALL", "continuationActive": (i > 1)})
            assert ru.get("decision") == "continue" and f"#{i} ∞" in ru["reason"], (i, ru)

        # Stall breaker stops identical no-progress loop at PERSIST_MAX_STALL
        sp.write_text("# S\n\n## Status\nactive\n\n## Open loops\n- [ ] stuck\n", encoding="utf-8")
        env_st = {"PERSIST_MAX_STALL": "2", "PERSIST_MAX_CONTINUES": "0"}
        assert run_hook([], {"cwd": d, "conversationId": "st1", "terminationReason": "NO_TOOL_CALL", "continuationActive": False}, env_st).get("decision") == "continue"
        assert run_hook([], {"cwd": d, "conversationId": "st1", "terminationReason": "NO_TOOL_CALL", "continuationActive": True}, env_st).get("decision") == "continue"
        assert run_hook([], {"cwd": d, "conversationId": "st1", "terminationReason": "NO_TOOL_CALL", "continuationActive": True}, env_st) == {}
        # Stays capped on subsequent Stop with continuationActive=True!
        assert run_hook([], {"cwd": d, "conversationId": "st1", "terminationReason": "NO_TOOL_CALL", "continuationActive": True}, env_st) == {}

        # Explicit MAX_CONTINUES cap stays capped even on subsequent Stop
        env_cap = {"PERSIST_MAX_CONTINUES": "1", "PERSIST_MAX_STALL": "0"}
        assert run_hook([], {"cwd": d, "conversationId": "c1", "terminationReason": "NO_TOOL_CALL", "continuationActive": False}, env_cap).get("decision") == "continue"
        assert run_hook([], {"cwd": d, "conversationId": "c1", "terminationReason": "NO_TOOL_CALL", "continuationActive": True}, env_cap) == {}
        assert run_hook([], {"cwd": d, "conversationId": "c1", "terminationReason": "NO_TOOL_CALL", "continuationActive": True}, env_cap) == {}

        # Nested subdir / submodule .git must still find parent scratchpad
        sub = Path(d) / "nested" / "sub"
        sub.mkdir(parents=True)
        (Path(d) / "nested" / ".git").mkdir()
        assert run_hook([], {"cwd": str(sub), "conversationId": "sub1", "terminationReason": "NO_TOOL_CALL", "continuationActive": False}).get("decision") == "continue"

        # workspacePaths fallback
        other = tempfile.mkdtemp()
        try:
            assert run_hook([], {"cwd": other, "workspacePaths": [d], "conversationId": "wp1", "terminationReason": "NO_TOOL_CALL", "continuationActive": False}).get("decision") == "continue"
        finally:
            subprocess.call(["rm", "-rf", other])

        # ZCode & Claude modes return "block" and accept --format=VALUE
        assert run_hook(["--format=zcode"], {"cwd": d, "session_id": "z1", "stop_hook_active": False}).get("decision") == "block"
        assert run_hook(["--format=claude"], {"cwd": d, "conversationId": "cl1", "stop_hook_active": False}).get("decision") == "block"

        # .agent/prd.json (snarktank/ralph contract): passes != true blocks BOTH waiting-external and done
        prd = ag / "prd.json"
        prd.write_text(json.dumps([
            {"id": "T1", "title": "Export CLI", "passes": True},
            {"id": "T2", "title": "Critic tests", "passes": False},
        ]), encoding="utf-8")
        sp.write_text("# S\n\n## Status\ndone\n\n## Open loops\n- [x] done\n", encoding="utf-8")
        rp1 = run_hook([], {"cwd": d, "conversationId": "prd1", "terminationReason": "NO_TOOL_CALL", "continuationActive": False})
        assert rp1.get("decision") == "continue" and "T2: Critic tests" in rp1["reason"], rp1

        sp.write_text("# S\n\n## Status\nwaiting-external\n\n## Open loops\n- [x] done\n", encoding="utf-8")
        rp2 = run_hook([], {"cwd": d, "conversationId": "prd2", "terminationReason": "NO_TOOL_CALL", "continuationActive": False})
        assert rp2.get("decision") == "continue" and "prd.json" in rp2["reason"], rp2

        # Invalid prd.json also blocks stopping
        prd.write_text("{broken", encoding="utf-8")
        sp.write_text("# S\n\n## Status\ndone\n", encoding="utf-8")
        rp_bad = run_hook([], {"cwd": d, "conversationId": "prd3", "terminationReason": "NO_TOOL_CALL", "continuationActive": False})
        assert rp_bad.get("decision") == "continue" and "invalid JSON" in rp_bad["reason"], rp_bad

        # All passes: true (in {"tasks": [...]} form) allows `done`
        prd.write_text(json.dumps({"tasks": [{"id": "T1", "title": "ok", "passes": True}]}), encoding="utf-8")
        assert run_hook([], {"cwd": d, "conversationId": "prd4", "terminationReason": "NO_TOOL_CALL", "continuationActive": False}) == {}
        prd.unlink()

        # Negative: USER_CANCELED / ERROR / waiting-user
        assert run_hook([], {"cwd": d, "conversationId": "a1", "terminationReason": "USER_CANCELED", "continuationActive": True}) == {}
        assert run_hook([], {"cwd": d, "conversationId": "a1", "terminationReason": "ERROR", "continuationActive": True}) == {}
        sp.write_text("# S\n\n## Status\nwaiting-user\n\n## Open loops\n- [ ] x\n", encoding="utf-8")
        assert run_hook([], {"cwd": d, "conversationId": "wu1", "terminationReason": "NO_TOOL_CALL", "continuationActive": False}) == {}

        # Top-of-file PAUSED marker MUST override `## Status: active`
        sp.write_text("# PAUSED\n\n## Status\nactive\n\n## Open loops\n- [ ] x\n", encoding="utf-8")
        assert run_hook([], {"cwd": d, "conversationId": "ov1", "terminationReason": "NO_TOOL_CALL", "continuationActive": False}) == {}

        # Inline `## Status = active` accepted
        sp.write_text("# S\n\n## Status = active\n\n## Open loops\n- [ ] eq task\n", encoding="utf-8")
        assert run_hook([], {"cwd": d, "conversationId": "eq1", "terminationReason": "NO_TOOL_CALL", "continuationActive": False}).get("decision") == "continue"

        # Inline backticks in `## Verify` are stripped (not executed as bash command substitution)
        sp.write_text("# S\n\n## Status\ndone\n\n## Verify\n`python3 -c \"raise SystemExit(0)\"`\n", encoding="utf-8")
        assert run_hook([], {"cwd": d, "conversationId": "bt1", "terminationReason": "NO_TOOL_CALL", "continuationActive": False}, {"PERSIST_RUN_VERIFY": "1"}) == {}

        # Proactive audit branch (active + empty Open loops & Backlog)
        sp.write_text("# S\n\n## Status\nactive\n\n## Global goal\nShip v2\n", encoding="utf-8")
        ra = run_hook([], {"cwd": d, "conversationId": "aud1", "terminationReason": "NO_TOOL_CALL", "continuationActive": False})
        assert ra.get("decision") == "continue" and "Global goal" in ra["reason"], ra

        # >16 KB scratchpad warning
        sp.write_text("# S\n\n## Status\nactive\n\n## Open loops\n- [ ] big\n\n" + ("x" * 17000), encoding="utf-8")
        rbig = run_hook([], {"cwd": d, "conversationId": "big1", "terminationReason": "NO_TOOL_CALL", "continuationActive": False})
        assert rbig.get("decision") == "continue" and "16 КБ" in rbig["reason"], rbig

        # `capped: true` resets when continuationActive=False (new user turn re-arms /persist!)
        sp.write_text("# S\n\n## Status\nactive\n\n## Open loops\n- [ ] x\n", encoding="utf-8")
        env_cap2 = {"PERSIST_MAX_CONTINUES": "1", "PERSIST_MAX_STALL": "0"}
        assert run_hook([], {"cwd": d, "conversationId": "rearm1", "terminationReason": "NO_TOOL_CALL", "continuationActive": False}, env_cap2).get("decision") == "continue"
        assert run_hook([], {"cwd": d, "conversationId": "rearm1", "terminationReason": "NO_TOOL_CALL", "continuationActive": True}, env_cap2) == {}
        assert run_hook([], {"cwd": d, "conversationId": "rearm1", "terminationReason": "NO_TOOL_CALL", "continuationActive": False}, env_cap2).get("decision") == "continue"

        # Mere timestamp churn in scratchpad prose must NOT defeat MAX_STALL
        env_st2 = {"PERSIST_MAX_STALL": "2", "PERSIST_MAX_CONTINUES": "0"}
        sp.write_text("# S\n\n## Status\nactive\n\n## Open loops\n- [ ] x\n\n## Notes\nt=1\n", encoding="utf-8")
        assert run_hook([], {"cwd": d, "conversationId": "ch1", "terminationReason": "NO_TOOL_CALL", "continuationActive": False}, env_st2).get("decision") == "continue"
        sp.write_text("# S\n\n## Status\nactive\n\n## Open loops\n- [ ] x\n\n## Notes\nt=2\n", encoding="utf-8")
        assert run_hook([], {"cwd": d, "conversationId": "ch1", "terminationReason": "NO_TOOL_CALL", "continuationActive": True}, env_st2).get("decision") == "continue"
        sp.write_text("# S\n\n## Status\nactive\n\n## Open loops\n- [ ] x\n\n## Notes\nt=3\n", encoding="utf-8")
        assert run_hook([], {"cwd": d, "conversationId": "ch1", "terminationReason": "NO_TOOL_CALL", "continuationActive": True}, env_st2) == {}


def test_loop_sh_safe_env_and_dry_run() -> None:
    with tempfile.TemporaryDirectory() as d:
        ag = Path(d) / ".agent"
        ag.mkdir()
        (ag / "scratchpad.md").write_text("# S\n\n## Status\nactive\n\n## Open loops\n- [ ] x\n", encoding="utf-8")
        out = subprocess.check_output(["bash", str(LOOP), "--cli", "codex", "--max", "3", "--dry-run"], cwd=d, text=True)
        assert "iteration 1/3" in out and "Backlog" in out and "Verify" in out, out

        # Ensure PERSIST_CLI receives prompt via env var without executing backticks in prompt
        env = os.environ.copy()
        env["PERSIST_CLI"] = "python3 -c 'import os; print(\"LEN=\" + str(len(os.environ[\"PERSIST_PROMPT\"])))'"
        out_env = subprocess.check_output(["bash", str(LOOP), "--max", "1"], cwd=d, text=True, env=env)
        assert "LEN=" in out_env, out_env

        (ag / "scratchpad.md").write_text("# S\n\n## Status: paused\n", encoding="utf-8")
        out2 = subprocess.check_output(["bash", str(LOOP), "--cli", "codex", "--max", "3", "--dry-run"], cwd=d, text=True)
        assert "stopping at iteration 1: Status=paused" in out2, out2

        # Fenced `## Status: paused` before real `## Status: active` must NOT stop loop.sh
        (ag / "scratchpad.md").write_text("# S\n```md\n## Status: paused\n```\n## Status: active\n## Open loops\n- [ ] x\n", encoding="utf-8")
        out3 = subprocess.check_output(["bash", str(LOOP), "--cli", "codex", "--max", "3", "--dry-run"], cwd=d, text=True)
        assert "iteration 1/3" in out3, out3

        # Fatal exit code 127 must stop immediately without retrying
        env127 = os.environ.copy()
        env127["PERSIST_CLI"] = "nonexistent_cmd_xyz_persist_test"
        res127 = subprocess.run(["bash", str(LOOP), "--max", "3", "--sleep", "0"], cwd=d, text=True, capture_output=True, env=env127)
        assert res127.returncode == 127 and "fatal exit 127" in res127.stderr, (res127.returncode, res127.stderr)


def test_installer_roundtrip_and_spaces() -> None:
    with tempfile.TemporaryDirectory(prefix="persist home ") as h:
        home = Path(h)
        (home / ".gemini" / "config").mkdir(parents=True)
        (home / ".gemini" / "config" / "hooks.json").write_text('{"other": {}}\n', encoding="utf-8")
        (home / ".zcode" / "cli").mkdir(parents=True)
        (home / ".zcode" / "cli" / "config.json").write_text(
            json.dumps({"hooks": {"events": {"PreToolUse": [{"matcher": "Bash"}], "Stop": [{"hooks": [{"type": "process", "command": "echo keep"}]}]}}}),
            encoding="utf-8",
        )
        (home / ".claude").mkdir(parents=True)
        (home / ".claude" / "settings.json").write_text(
            json.dumps({"hooks": {"Stop": [{"matcher": "", "hooks": [{"type": "command", "command": "echo keep-claude"}]}]}}),
            encoding="utf-8",
        )
        (home / ".agents").mkdir(parents=True)

        dry = subprocess.check_output(["python3", str(INSTALLER), "--home", str(home), "--dry-run"], text=True)
        assert "[dry-run] hook ->" in dry, dry
        assert not (home / ".gemini" / "config" / "skills" / "persist" / "SKILL.md").exists()

        subprocess.check_call(["python3", str(INSTALLER), "--home", str(home)])
        agy_hooks = json.loads((home / ".gemini" / "config" / "hooks.json").read_text(encoding="utf-8"))
        assert agy_hooks["persist-stop-gate"]["Stop"][0]["timeout"] == 75
        assert "'" in agy_hooks["persist-stop-gate"]["Stop"][0]["command"], "path with spaces must be shell-quoted"

        subprocess.check_call(["python3", str(INSTALLER), "--home", str(home), "--uninstall"])
        assert not (home / ".persist-loop" / "persist_stop.py").exists()
        zcode_after = json.loads((home / ".zcode" / "cli" / "config.json").read_text(encoding="utf-8"))
        assert "echo keep" in json.dumps(zcode_after["hooks"]["events"]["Stop"])
        claude_after = json.loads((home / ".claude" / "settings.json").read_text(encoding="utf-8"))
        assert "echo keep-claude" in json.dumps(claude_after["hooks"]["Stop"])

    # Corrupt JSON must not crash installer
    with tempfile.TemporaryDirectory() as h2:
        home2 = Path(h2)
        (home2 / ".gemini" / "config").mkdir(parents=True)
        (home2 / ".gemini" / "config" / "hooks.json").write_text("{corrupt", encoding="utf-8")
        out = subprocess.check_output(["python3", str(INSTALLER), "--home", str(home2)], text=True)
        assert "skipped hook" in out and "invalid JSON" in out, out


if __name__ == "__main__":
    test_skill_embedded_hook_parity()
    test_hook_modes_v21()
    test_loop_sh_safe_env_and_dry_run()
    test_installer_roundtrip_and_spaces()
    print("ALL PERSIST-LOOP V2.1 TESTS PASSED")
