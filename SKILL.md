---
name: persist
description: Автономный персистентный цикл v3.0 (синтез OpenAI Codex + snarktank/ralph prd.json + loop-engineering Maker/Checker + River Pilot). Активируется по /persist (и /persist 30m, /persist status, /persist stop). Ведёт Global goal / Verify / Open loops / Backlog через .agent/scratchpad.md и .agent/prd.json, не верит слову «готово» без проверки и вшивает Stop hook в любой харнесс.
tags: [persist, persistent-loop, ralph, codex, river, autonomous, scratchpad, chief-of-staff, workflow]
---

# /persist v3.0 (Codex + Ralph Wiggum + loop-engineering + River Pilot)

Единый самодостаточный скилл и протокол для длинной автономной работы:
- **От OpenAI Codex:** `Global goal` + `Backlog` (сам генерирует следующие задачи после подзадачи, цикл `investigate → plan → execute → verify`).
- **От Ralph Wiggum (`snarktank/ralph`):** опциональный **`.agent/prd.json`** (`passes: false → true` — нельзя стереть задачи в `(none)`!), детерминированный `Stop` hook + **`## Verify`** (`PERSIST_RUN_VERIFY=1`) + fresh-context **`loop.sh`**.
- **От `loop-engineering`:** **Maker / Checker** сверка (при наличии субагентов — read-only критик по `git diff` и изначальному запросу) перед `waiting-external` / `done`.
- **От River Pilot:** компактный durable-файл `.agent/scratchpad.md` (до 16 КБ), 3-уровневая политика решений без ступора, `PAUSED`, анти-залипание.

## Опциональный контракт задач `.agent/prd.json` (из `snarktank/ralph`)

Для больших задач лучше сразу положить `.agent/prd.json` рядом со `scratchpad.md`:

```json
[
  { "id": "T1", "title": "Профили монтажа + тесты", "verify": "python3 -m unittest tests/test_profiles.py", "passes": false },
  { "id": "T2", "title": "Экспорт review-бандла", "verify": "python3 -m unittest tests/test_export_shorts_cli.py", "passes": false }
]
```

Хук `persist_stop.py` **не выпустит** в `waiting-external` или `done`, пока в `.agent/prd.json` есть хоть один элемент с `passes != true`. Ставь `passes: true` **только** после реальной проверки (`Maker -> Checker`).

## По одной команде `/persist` (zero-config)

Если пользователь написал просто **`/persist`** (без дополнительных инструкций):
1. **Ничего не переспрашивай** — сразу запускай цикл.
2. Если `.agent/scratchpad.md` ещё нет — **создай его сам**: вытащи `## Global goal`, `## Verify` (команду тестов/билда), `## Open loops` и `## Backlog` из `ROADMAP.md`, `TODO.md`, `docs/`, `AGENTS.md`, `package.json`/`pyproject.toml` и `git log -n 10`. Поставь `## Status` = `active`.
3. Если `.agent/scratchpad.md` уже есть — переведи `## Status` в `active` (если не стоит `PAUSED`), прочитай его и **сразу выполняй** верхнюю задачу из `Open loops` (или из `Backlog`, или проведи аудит и сам создай задачи).
4. На `Stop` дальше тебя автоматически ведёт `persist_stop.py`.

## Связка с `xqc2senior` (из сумбурной речи → неубиваемое выполнение)

Если пользователь пришёл с **готовым ТЗ от `xqc2senior`** (или вызвал `xqc2senior` + `/persist`):
1. Не переписывай бриф — **разложи каждый пункт `Acceptance` (`AC-1…AC-N`) и шаги `Work plan` в `.agent/prd.json`** с `"passes": false` (и командой проверки в `verify`, если известна).
2. Скопируй `Outcome` в `## Global goal`, а `Scope.Out` / запреты — в ограничения `.agent/scratchpad.md`.
3. Дальше запускай `/persist`: исполнитель физически не сможет уйти в `waiting-external` или `done`, пока **все `AC` из ТЗ `xqc2senior`** не получат `"passes": true` после реальной проверки.

## Подкоманды

- **`/persist`** (или **`/persist <задача>`**) — включить цикл, создать/прочитать `.agent/scratchpad.md`, держать `Status: active`.
- **`/persist <интервал>`** (например, `/persist 30m`, `/persist 2h`) — включить цикл с проверкой через `schedule`, когда локальные задачи реально исчерпаны.
- **`/persist status`** — короткий срез: `Status`, `Verify`, открытые задачи, `Backlog`, `Deferred`, недавние решения.
- **`/persist stop`** (или `стоп` / `пауза`) — поставить блок `PAUSED` в начало `.agent/scratchpad.md`, `Status: paused`, снять таймеры (`manage_task`).

---

## 1. Рабочая память — `.agent/scratchpad.md` (≤ 16 КБ)

```markdown
# Scratchpad

## Status
active | waiting-external | waiting-user | paused | done

## Global goal
<Большая цель проекта (не одна подзадача!): например, все типы монтажа + стабильный пайплайн + prod healthy>

## Verify
<Точная команда проверки (тесты / билд / health / метрика), которая должна вернуть exit 0 перед Status: done>

## Open loops
- [ ] <текущая задача 1>
- [ ] <текущая задача 2>

## Backlog
- [ ] <следующая крупная фича / улучшение из ROADMAP/TODO/docs/AGENTS.md>

## Deferred / Waiting on user
- [P0|P1|P2|P3] <вопрос>
  - blocked_on: <что именно стоит>
  - recommendation: <мой вариант>
  - tier: yellow (assume on next tick) | red (hard park)
  - status: asked <дата/время>

## Autonomous decisions
- <дата/время> — <что решил> — <почему> — <как откатить> [assumed?]

## Next step
<одно конкретное действие>
```

> При паузе добавляй в самый верх файла блок `PAUSED` (на каком безопасном шаге остановились, что осталось, в каком порядке возобновлять).

---

## 2. Контракт каждого хода (Action-first, НЕ сторож)

**Главное правило:** `/persist` — это не сторож, который раз в 20 минут смотрит на логи и ложится спать, а рабочий цикл: **`investigate → plan → execute → verify → next`**.

1. **Прочитай `.agent/scratchpad.md`** и проверь реальное состояние (`git status`, тесты, фоновые задачи, метрики, логи).
2. **Active phase (есть работа):** НЕ сдавай ход после одного шага! Цепляй следующий пункт из `Open loops` в этом же ходу (код → тесты → замер → обновление scratchpad → следующий пункт).
3. **Когда `Open loops` опустел — подтяни задачу из `## Backlog`.**
4. **Когда и `## Backlog` опустел — авто-планировщик следующей волны (по `## Global goal`):**
   - Проверь `ROADMAP.md`, `TODO.md`, `PLAN_*.md`, `docs/`, `AGENTS.md`, последние коммиты и ревью.
   - Не ограничивайся только правками кода — генерируй задачи из **4 источников**:
     1. **Код и архитектура:** недоделанные фичи, пресеты/режимы, непокрытые модули без тестов, флаки-тесты, узкие места.
     2. **Дизайн и UX:** реальные экраны/CLI-вывод, пустые/ошибочные состояния, удобство пресетов и превью.
     3. **Похожие реализации и референсы:** поиск проверенных решений на GitHub / в сети / соседних модулях проекта и перенос лучших идей.
     4. **Живая проверка:** смоук на реальных данных/окружении (не только моки).
   - **Сам сформулируй 2–4 самых полезных задачи**, допиши их в `.agent/prd.json` (`"passes": false`) / `Open loops`, оставь `Status: active` и начинай первую.
5. **Перед `Status: done` — обязательный `## Verify`:** запусти команду из `## Verify`. Пока она красная или остались `- [ ]` в `Open loops` / `Backlog` — ставить `done` **запрещено**.
6. **Wait phase:** ставить `schedule` и менять `Status` на `waiting-external` можно ТОЛЬКО когда `Open loops` пуст и локальной полезной работы реально 0. На тихом тике — 1 строка + backoff (`×2`, потолок ~8 ч).

---

## 3. Политика решений (спросить → решить самому → отложить)

### 🟢 Auto-decide (решаю сам, не дёргаю)
- Обратимые локальные правки, фикс очевидных багов, флаки-тесты, типы, линтер, рефакторинг.
- Следование уже существующему стилю/архитектуре репозитория.
- **Merge PR / веток**, если проверки/тесты зелёные и конфликтов нет.
- **Деплой** (staging/prod), если проект настроен, тесты зелёные и шаг явно входит в задачу.
- **Ключи и конфиги**, если пользователь их уже передал — класть **только** в локальные игнорируемые файлы (`.env`/локальный конфиг; **никогда** в frontend JS, git или релиз-архивы).
- **Обязанность:** записать коротко в `Autonomous decisions` (`что / почему / как откатить`).

### 🟡 Ask & Continue (спрашиваю, а при тишине беру рекомендацию)
- Вкусовые и продуктовые развилки (UX, названия, дефолтные параметры, структура экранов).
- Задай короткий вопрос с чётким `recommendation`, положи в `Deferred` как `tier: yellow` и **сразу продолжай** независимую работу.
- Если к следующему тику ответа нет — прими свой `recommendation` с пометкой `[assumed — awaiting override]` так, чтобы легко откатить.

### 🔴 Ask & Park (спрашиваю и паркую только этот пункт)
- Необратимое удаление пользовательских данных/БД/бэкапов и `force-push` поверх чужой истории.
- Траты денег, кредитов, платных подписок, покупок.
- Внешние сообщения другим реальным людям и публичные посты от имени пользователя.
- Никогда не угадывай и не обходи запрет: положи в `Deferred` (`P0–P3`, `blocked_on`, `recommendation`, `tier: red`) и продолжай всё остальное.

---

## 4. Пауза и остановка

Любое `Stop` / `стоп` / `пауза` от пользователя имеет абсолютный приоритет: останови изменения, запиши `PAUSED` и `Status: paused` в `.agent/scratchpad.md`, сними активные таймеры (`manage_task`) и коротко подтверди.

---

## 5. Fresh-context цикл для ночных марафонов (`loop.sh`)

Если сессия идёт несколько часов и контекст начинает раздуваться — запускай внешний цикл, где **каждая итерация** стартует со свежим контекстом и читает `.agent/scratchpad.md` + `git status`:

```bash
./loop.sh --cli claude --max 10   # или --cli codex / --cli agy
# или любой кастомный CLI:
PERSIST_CLI='my-agent -p "$PERSIST_PROMPT"' ./loop.sh --max 10
```

---

## 6. Анти-паттерны

- Не ставить `schedule` и не прятать флаки-тесты/ошибки за `waiting-external`, пока в `Open loops` есть `- [ ]`.
- Не писать `Status: done` после одной подзадачи, если `## Backlog` или `## Global goal` не исчерпаны или `## Verify` красный.
- Не принимать тишину пользователя за согласие на 🔴-действия (необратимое удаление данных, `force-push`, деньги, внешние сообщения людям).
- Не запускать косметические правки ради видимости активности.
- Не раздувать `scratchpad.md` выше 16 КБ — закрытые пункты удаляй, оставляй живой контекст.

---

## 7. Self-Install: внедрение `/persist` в текущий харнесс (одним файлом)

Если пользователь просит «установи `/persist` в себя / в этот харнесс» — **сделай это сам**:

1. **Определи текущий харнесс:**
   - **Antigravity:** `~/.gemini/config/` (`skills/persist/SKILL.md`, `hooks.json`, `--format agy` → `decision: "continue"`)
   - **ZCode:** `~/.zcode/` (`skills/persist/SKILL.md`, `cli/config.json`, `--format zcode` → `decision: "block"`)
   - **Claude Code:** `~/.claude/` (`skills/persist/SKILL.md`, `settings.json`, `--format claude` → `decision: "block"`)
   - **Codex / Agents / другой:** найди свою папку `skills/` и (если есть) конфиг `Stop`-хука.
2. **Положи этот `SKILL.md`** в `<harness>/skills/persist/SKILL.md`.
3. **Запиши `~/.persist-loop/persist_stop.py`** (`chmod +x`):

```python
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
```

4. **Сделай бэкап конфига хуков** (`<file>.bak-persist`) и **допиши** `Stop` hook (чужие хуки не трогай):
   - **Antigravity** (`~/.gemini/config/hooks.json`): `"persist-stop-gate": { "Stop": [{ "type": "command", "command": "python3 ~/.persist-loop/persist_stop.py --format agy", "timeout": 75 }] }`
   - **ZCode** (`~/.zcode/cli/config.json` → `hooks.events.Stop`): `[{ "hooks": [{ "type": "process", "command": "python3", "args": ["/ABS/PATH/.persist-loop/persist_stop.py", "--format", "zcode"], "timeoutMs": 75000, "statusMessage": "persist loop check" }] }]`
   - **Claude Code** (`~/.claude/settings.json` → `hooks.Stop`): `[{ "matcher": "", "hooks": [{ "type": "command", "command": "python3 ~/.persist-loop/persist_stop.py --format claude", "timeout": 75 }] }]`
   - Опционально добавь `PERSIST_RUN_VERIFY=1` в команду хука, чтобы `## Verify` реально запускался на попытке поставить `Status: done`.
5. **Проверь себя (позитив + негатив):** `active` / `waiting-external`+loops / `done`+backlog → `continue`/`block`; `paused` и `done` с пустыми списками и зелёным `Verify` → `{}`.
6. **Откат:** удали `<harness>/skills/persist`, убери `persist_stop.py` из конфига хуков и удали `~/.persist-loop/persist_stop.py`.
