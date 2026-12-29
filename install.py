#!/usr/bin/env python3
"""Auto-detect installed AI coding harnesses and install /persist v2.1 skill + Stop hook.

Supported harnesses:
  - Antigravity (`~/.gemini/config`): skill + `hooks.json` Stop hook (`continue`)
  - ZCode (`~/.zcode`):               skill + `cli/config.json` Stop hook (`block`)
  - Claude Code (`~/.claude`):        skill + `settings.json` Stop hook (`block`)
  - OpenCode / Agents (`~/.agents`):  skill only (no universal Stop hook config)
  - Codex (`~/.codex`):               skill only (no universal Stop hook config)

Usage:
  python3 install.py              # auto-detect and install into all detected harnesses
  python3 install.py --dry-run    # show what would change without modifying files
  python3 install.py --home DIR   # override HOME (useful for testing)
  python3 install.py --uninstall  # remove persist-loop skill & Stop hook entries
"""
from __future__ import annotations

import argparse
import json
import shlex
import shutil
from datetime import datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
SKILL_SRC = REPO_ROOT / "SKILL.md"
HOOK_SRC = REPO_ROOT / "hooks" / "persist_stop.py"
STAMP = datetime.now().strftime("%Y%m%d-%H%M%S")
HOOK_TIMEOUT_SECS = 75
HOOK_TIMEOUT_MS = HOOK_TIMEOUT_SECS * 1000


def backup_file(path: Path, dry_run: bool) -> None:
    if not path.exists() or dry_run:
        return
    shutil.copy2(path, path.with_name(f"{path.name}.bak-persist-{STAMP}"))


def install_skill(target_dir: Path, dry_run: bool) -> str:
    dst = target_dir / "SKILL.md"
    if dry_run:
        return f"[dry-run] copy {SKILL_SRC} -> {dst}"
    target_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(SKILL_SRC, dst)
    return f"skill -> {dst}"


def remove_skill(target_dir: Path, dry_run: bool) -> str:
    if not target_dir.exists() and not target_dir.is_symlink():
        return f"skill absent: {target_dir}"
    if dry_run:
        return f"[dry-run] remove {target_dir}"
    if target_dir.is_symlink() or target_dir.is_file():
        target_dir.unlink()
    else:
        shutil.rmtree(target_dir)
    return f"removed skill: {target_dir}"


def install_hook_script(home: Path, dry_run: bool) -> Path:
    dst = home / ".persist-loop" / "persist_stop.py"
    if not dry_run:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(HOOK_SRC, dst)
        dst.chmod(0o755)
    return dst


def load_json(path: Path) -> tuple[dict | None, str]:
    if not path.exists():
        return {}, ""
    raw = path.read_text(encoding="utf-8")
    if not raw.strip():
        return {}, ""
    try:
        data = json.loads(raw)
        if not isinstance(data, dict):
            return None, f"expected JSON object in {path}"
        return data, ""
    except json.JSONDecodeError as exc:
        return None, f"invalid JSON in {path}: {exc}"


def save_json(path: Path, data: dict, dry_run: bool) -> None:
    if dry_run:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    backup_file(path, dry_run=False)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _prefix(dry_run: bool) -> str:
    return "[dry-run] " if dry_run else ""


def configure_agy(home: Path, hook_path: Path, dry_run: bool, uninstall: bool) -> list[str]:
    base = home / ".gemini" / "config"
    if not base.exists():
        return []
    out = [f"Antigravity ({base}):"]
    skill_dir = base / "skills" / "persist"
    hooks_file = base / "hooks.json"
    data, err = load_json(hooks_file)
    if err:
        out.append(f"  skipped hook ({err})")
        if not uninstall:
            out.append("  " + install_skill(skill_dir, dry_run))
        return out
    assert data is not None
    if uninstall:
        out.append("  " + remove_skill(skill_dir, dry_run))
        if "persist-stop-gate" in data:
            data.pop("persist-stop-gate", None)
            save_json(hooks_file, data, dry_run)
            out.append(f"  {_prefix(dry_run)}removed persist-stop-gate from {hooks_file}")
        return out
    out.append("  " + install_skill(skill_dir, dry_run))
    quoted = shlex.quote(str(hook_path))
    data["persist-stop-gate"] = {
        "Stop": [
            {
                "type": "command",
                "command": f"python3 {quoted} --format agy",
                "timeout": HOOK_TIMEOUT_SECS,
            }
        ]
    }
    save_json(hooks_file, data, dry_run)
    out.append(f"  {_prefix(dry_run)}hook -> {hooks_file} (persist-stop-gate, format=agy, timeout={HOOK_TIMEOUT_SECS}s)")
    return out


def configure_zcode(home: Path, hook_path: Path, dry_run: bool, uninstall: bool) -> list[str]:
    base = home / ".zcode"
    if not base.exists():
        return []
    out = [f"ZCode ({base}):"]
    skill_dir = base / "skills" / "persist"
    cfg_file = base / "cli" / "config.json"
    if uninstall:
        out.append("  " + remove_skill(skill_dir, dry_run))
        if cfg_file.exists():
            data, err = load_json(cfg_file)
            if err:
                out.append(f"  skipped hook ({err})")
                return out
            assert data is not None
            hooks_raw = data.get("hooks")
            hooks = hooks_raw if isinstance(hooks_raw, dict) else {}
            events_raw = hooks.get("events")
            events = events_raw if isinstance(events_raw, dict) else {}
            stops_raw = events.get("Stop")
            stops = stops_raw if isinstance(stops_raw, list) else []
            new_stops = [g for g in stops if "persist_stop.py" not in json.dumps(g)]
            if len(new_stops) != len(stops):
                if new_stops:
                    events["Stop"] = new_stops
                else:
                    events.pop("Stop", None)
                hooks["events"] = events
                data["hooks"] = hooks
                save_json(cfg_file, data, dry_run)
                out.append(f"  {_prefix(dry_run)}removed Stop hook from {cfg_file}")
        return out
    out.append("  " + install_skill(skill_dir, dry_run))
    if cfg_file.exists():
        data, err = load_json(cfg_file)
        if err:
            out.append(f"  skipped hook ({err})")
            return out
        assert data is not None
        hooks = data.setdefault("hooks", {})
        hooks.setdefault("enabled", True)
        try:
            cur_to = int(hooks.get("timeoutMs", 0) or 0)
        except Exception:
            cur_to = 0
        hooks["timeoutMs"] = max(cur_to, HOOK_TIMEOUT_MS)
        events = hooks.setdefault("events", {})
        stops = [g for g in events.get("Stop", []) if "persist_stop.py" not in json.dumps(g)]
        stops.append(
            {
                "hooks": [
                    {
                        "type": "process",
                        "command": "python3",
                        "args": [str(hook_path), "--format", "zcode"],
                        "timeoutMs": HOOK_TIMEOUT_MS,
                        "statusMessage": "persist loop check",
                    }
                ]
            }
        )
        events["Stop"] = stops
        save_json(cfg_file, data, dry_run)
        out.append(f"  {_prefix(dry_run)}hook -> {cfg_file} (Stop, format=zcode, timeoutMs={HOOK_TIMEOUT_MS})")
    else:
        out.append(f"  skipped hook ({cfg_file} not found)")
    return out


def configure_claude(home: Path, hook_path: Path, dry_run: bool, uninstall: bool) -> list[str]:
    base = home / ".claude"
    if not base.exists():
        return []
    out = [f"Claude Code ({base}):"]
    skill_dir = base / "skills" / "persist"
    settings_file = base / "settings.json"
    data, err = load_json(settings_file)
    if err:
        out.append(f"  skipped hook ({err})")
        if not uninstall:
            out.append("  " + install_skill(skill_dir, dry_run))
        return out
    assert data is not None
    if uninstall:
        out.append("  " + remove_skill(skill_dir, dry_run))
        stops = data.get("hooks", {}).get("Stop", [])
        new_stops = [g for g in stops if "persist_stop.py" not in json.dumps(g)]
        if len(new_stops) != len(stops):
            if new_stops:
                data["hooks"]["Stop"] = new_stops
            else:
                data["hooks"].pop("Stop", None)
            save_json(settings_file, data, dry_run)
            out.append(f"  {_prefix(dry_run)}removed Stop hook from {settings_file}")
        return out
    out.append("  " + install_skill(skill_dir, dry_run))
    hooks = data.setdefault("hooks", {})
    stops = [g for g in hooks.get("Stop", []) if "persist_stop.py" not in json.dumps(g)]
    quoted = shlex.quote(str(hook_path))
    stops.append(
        {
            "matcher": "",
            "hooks": [
                {
                    "type": "command",
                    "command": f"python3 {quoted} --format claude",
                    "timeout": HOOK_TIMEOUT_SECS,
                }
            ],
        }
    )
    hooks["Stop"] = stops
    save_json(settings_file, data, dry_run)
    out.append(f"  {_prefix(dry_run)}hook -> {settings_file} (Stop, format=claude, timeout={HOOK_TIMEOUT_SECS}s)")
    return out


def configure_skill_only(name: str, base: Path, dry_run: bool, uninstall: bool) -> list[str]:
    if not base.exists():
        return []
    skill_dir = base / "skills" / "persist"
    action = remove_skill(skill_dir, dry_run) if uninstall else install_skill(skill_dir, dry_run)
    return [f"{name} ({base}):", f"  {action} (skill-only; wire Stop hook manually if supported)"]


def main() -> int:
    ap = argparse.ArgumentParser(description="Auto-install /persist skill + Stop hook into detected harnesses.")
    ap.add_argument("--dry-run", action="store_true", help="Print actions without writing files.")
    ap.add_argument("--uninstall", action="store_true", help="Remove /persist skill and Stop hooks.")
    ap.add_argument("--home", type=Path, default=Path.home(), help="Override HOME directory.")
    args = ap.parse_args()

    home = args.home.expanduser().resolve()
    hook_path = install_hook_script(home, dry_run=args.dry_run or args.uninstall)

    report: list[str] = []
    report.extend(configure_agy(home, hook_path, args.dry_run, args.uninstall))
    report.extend(configure_zcode(home, hook_path, args.dry_run, args.uninstall))
    report.extend(configure_claude(home, hook_path, args.dry_run, args.uninstall))
    report.extend(configure_skill_only("Agents/Shared", home / ".agents", args.dry_run, args.uninstall))
    report.extend(configure_skill_only("Codex", home / ".codex", args.dry_run, args.uninstall))

    if args.uninstall and hook_path.exists() and not args.dry_run:
        hook_path.unlink()
        report.append(f"removed hook script: {hook_path}")

    if not report:
        print(f"No supported harness directories found under {home}.")
        print("Checked: ~/.gemini/config, ~/.zcode, ~/.claude, ~/.agents, ~/.codex")
        return 1

    print("\n".join(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
