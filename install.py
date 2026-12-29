#!/usr/bin/env python3
"""Auto-detect installed AI coding harnesses and install /persist skill + Stop hook.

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
import shutil
from datetime import datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
SKILL_SRC = REPO_ROOT / "SKILL.md"
HOOK_SRC = REPO_ROOT / "hooks" / "persist_stop.py"
STAMP = datetime.now().strftime("%Y%m%d-%H%M%S")


def backup_file(path: Path, dry_run: bool) -> None:
    if not path.exists():
        return
    bak = path.with_name(f"{path.name}.bak-persist-{STAMP}")
    if not dry_run:
        shutil.copy2(path, bak)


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


def load_json(path: Path) -> dict:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, data: dict, dry_run: bool) -> None:
    if dry_run:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    backup_file(path, dry_run=False)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def configure_agy(home: Path, hook_path: Path, dry_run: bool, uninstall: bool) -> list[str]:
    base = home / ".gemini" / "config"
    if not base.exists():
        return []
    out = [f"Antigravity ({base}):"]
    skill_dir = base / "skills" / "persist"
    hooks_file = base / "hooks.json"
    if uninstall:
        out.append("  " + remove_skill(skill_dir, dry_run))
        if hooks_file.exists():
            data = load_json(hooks_file)
            if "persist-stop-gate" in data:
                data.pop("persist-stop-gate", None)
                save_json(hooks_file, data, dry_run)
                out.append(f"  removed persist-stop-gate from {hooks_file}")
        return out
    out.append("  " + install_skill(skill_dir, dry_run))
    data = load_json(hooks_file)
    data["persist-stop-gate"] = {
        "Stop": [
            {
                "type": "command",
                "command": f"python3 {hook_path} --format agy",
                "timeout": 10,
            }
        ]
    }
    save_json(hooks_file, data, dry_run)
    out.append(f"  hook -> {hooks_file} (persist-stop-gate, format=agy)")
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
            data = load_json(cfg_file)
            stops = data.get("hooks", {}).get("events", {}).get("Stop", [])
            new_stops = [
                g for g in stops
                if "persist_stop.py" not in json.dumps(g)
            ]
            if len(new_stops) != len(stops):
                if new_stops:
                    data["hooks"]["events"]["Stop"] = new_stops
                else:
                    data["hooks"]["events"].pop("Stop", None)
                save_json(cfg_file, data, dry_run)
                out.append(f"  removed Stop hook from {cfg_file}")
        return out
    out.append("  " + install_skill(skill_dir, dry_run))
    if cfg_file.exists():
        data = load_json(cfg_file)
        hooks = data.setdefault("hooks", {})
        hooks.setdefault("enabled", True)
        hooks.setdefault("timeoutMs", 8000)
        events = hooks.setdefault("events", {})
        stops = [g for g in events.get("Stop", []) if "persist_stop.py" not in json.dumps(g)]
        stops.append(
            {
                "hooks": [
                    {
                        "type": "process",
                        "command": "python3",
                        "args": [str(hook_path), "--format", "zcode"],
                        "timeoutMs": 8000,
                        "statusMessage": "persist loop check",
                    }
                ]
            }
        )
        events["Stop"] = stops
        save_json(cfg_file, data, dry_run)
        out.append(f"  hook -> {cfg_file} (Stop, format=zcode)")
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
    if uninstall:
        out.append("  " + remove_skill(skill_dir, dry_run))
        if settings_file.exists():
            data = load_json(settings_file)
            stops = data.get("hooks", {}).get("Stop", [])
            new_stops = [g for g in stops if "persist_stop.py" not in json.dumps(g)]
            if len(new_stops) != len(stops):
                if new_stops:
                    data["hooks"]["Stop"] = new_stops
                else:
                    data["hooks"].pop("Stop", None)
                save_json(settings_file, data, dry_run)
                out.append(f"  removed Stop hook from {settings_file}")
        return out
    out.append("  " + install_skill(skill_dir, dry_run))
    data = load_json(settings_file)
    hooks = data.setdefault("hooks", {})
    stops = [g for g in hooks.get("Stop", []) if "persist_stop.py" not in json.dumps(g)]
    stops.append(
        {
            "matcher": "",
            "hooks": [
                {
                    "type": "command",
                    "command": f"python3 {hook_path} --format claude",
                    "timeout": 10,
                }
            ],
        }
    )
    hooks["Stop"] = stops
    save_json(settings_file, data, dry_run)
    out.append(f"  hook -> {settings_file} (Stop, format=claude)")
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
