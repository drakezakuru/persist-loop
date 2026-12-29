---
name: persist
description: Автономный персистентный цикл v2.0 (синтез OpenAI Codex + Claude Code Ralph Wiggum + River Pilot). Активируется по /persist (и /persist 30m, /persist status, /persist stop). Ведёт Global goal / Verify / Open loops / Backlog через .agent/scratchpad.md, не верит слову «готово» без проверки, сам генерирует следующие задачи и вшивает Stop hook в любой харнесс.
tags: [persist, persistent-loop, ralph, codex, river, autonomous, scratchpad, chief-of-staff, workflow]
---

# /persist v2.0 (Codex + Ralph Wiggum + River Pilot)

Единый самодостаточный скилл и протокол для длинной автономной работы:
- **От OpenAI Codex:** `Global goal` + `Backlog` (сам генерирует следующие задачи после подзадачи, цикл `investigate → plan → execute → verify`).
- **От Ralph Wiggum / Claude Code:** `Stop` hook не верит словам модели «я закончил» — проверяет `Open loops`, `Backlog` и опционально реальную команду **`## Verify`**, плюс поддержка fresh-context внешнего цикла (`loop.sh`).
- **От River Pilot:** компактный durable-файл `.agent/scratchpad.md` (до 16 КБ), 3-уровневая политика решений без ступора, `PAUSED`, тихие тики и backoff.

## По одной команде `/persist` (zero-config)

Если пользователь написал просто **`/persist`** (без дополнительных инструкций):
1. **Ничего не переспрашивай** — сразу запускай цикл.
2. Если `.agent/scratchpad.md` ещё нет — **создай его сам**: вытащи `## Global goal`, `## Verify` (команду тестов/билда), `## Open loops` и `## Backlog` из `ROADMAP.md`, `TODO.md`, `docs/`, `AGENTS.md`, `package.json`/`pyproject.toml` и `git log -n 10`. Поставь `## Status` = `active`.
3. Если `.agent/scratchpad.md` уже есть — переведи `## Status` в `active` (если не стоит `PAUSED`), прочитай его и **сразу выполняй** верхнюю задачу из `Open loops` (или из `Backlog`, или проведи аудит и сам создай задачи).
4. На `Stop` дальше тебя автоматически ведёт `persist_stop.py`.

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
4. **Когда и `## Backlog` опустел — проведи проактивный аудит по `## Global goal`:**
   - Проверь `ROADMAP.md`, `TODO.md`, `docs/`, `AGENTS.md`, последние коммиты и ревью.
   - Ищи: недоделанные глобальные фичи/режимы/пресеты (типа типов монтажа, пайплайнов, экспорта), слабые метрики, флаки-тесты, ошибки окружения, непокрытые негативные тесты, узкие места.
   - **Сам сформулируй 1–3 самых полезных задачи**, добавь в `Open loops`, оставь `Status: active` и начинай первую.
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
PERSIST_CLI='my-agent -p "{prompt}"' ./loop.sh --max 10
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
import json, os, re, subprocess, sys
from pathlib import Path

MAX_CONTINUES = int(os.environ.get("PERSIST_MAX_CONTINUES", "6"))
RUN_VERIFY = os.environ.get("PERSIST_RUN_VERIFY", "0") == "1"
VERIFY_TIMEOUT = int(os.environ.get("PERSIST_VERIFY_TIMEOUT", "60"))
STOP_STATUSES = {"paused", "waiting-user", "stopped"}

def find_scratchpad(p):
    cands = []
    if p.get("cwd"):
        c = Path(p["cwd"])
        cands.append(c / ".agent" / "scratchpad.md")
        for par in c.parents:
            if (par / ".git").exists() or (par / ".agent" / "scratchpad.md").exists():
                cands.append(par / ".agent" / "scratchpad.md"); break
    for wp in p.get("workspacePaths") or []:
        cands.append(Path(wp) / ".agent" / "scratchpad.md")
    for c in cands:
        if c.is_file(): return c
    return None

def section_body(text, heading):
    m = re.search(rf"(?is)^##\s*{re.escape(heading)}\s*\n(.*?)(?=^##\s|\Z)", text, re.MULTILINE)
    return m.group(1).strip() if m else ""

def parse_status(text):
    head = "\n".join(text.splitlines()[:8]).upper()
    if "PAUSED" in head and "## STATUS" not in head: return "paused"
    b = section_body(text, "Status")
    return re.split(r"[\s|—:]+", b.splitlines()[0].strip().lower(), 1)[0] if b else ""

def unchecked(text, heading):
    b = section_body(text, heading)
    return [l.strip() for l in b.splitlines() if re.match(r"^\s*-\s*\[\s\]\s+", l)] if b else []

def parse_verify(text):
    b = section_body(text, "Verify")
    if not b: return ""
    f = re.search(r"```(?:sh|bash|shell)?\s*\n(.*?)\n```", b, re.DOTALL | re.IGNORECASE)
    if f: return f.group(1).strip()
    for l in b.splitlines():
        s = l.strip()
        if s and not s.startswith("#") and s.lower() not in {"none", "n/a", "-"}: return s
    return ""

def run_verify(cmd, cwd):
    try:
        r = subprocess.run(cmd, shell=True, cwd=str(cwd), capture_output=True, text=True, timeout=VERIFY_TIMEOUT)
        return (True, "") if r.returncode == 0 else (False, f"exit {r.returncode}: {(r.stderr or r.stdout)[-300:]}")
    except Exception as e:
        return False, str(e)

def main():
    fmt = sys.argv[sys.argv.index("--format") + 1] if "--format" in sys.argv and sys.argv.index("--format") + 1 < len(sys.argv) else "agy"
    try: p = json.load(sys.stdin)
    except Exception: return print("{}")
    if fmt in ("zcode", "claude"):
        cid, active, dec = str(p.get("session_id") or "default"), bool(p.get("stop_hook_active")), "block"
    else:
        if p.get("terminationReason") != "NO_TOOL_CALL": return print("{}")
        cid, active, dec = str(p.get("conversationId") or "default"), bool(p.get("continuationActive")), "continue"
    sp = find_scratchpad(p)
    if not sp: return print("{}")
    cp = sp.parent / f".persist-continues-{re.sub(r'[^a-zA-Z0-9._-]+', '_', cid)[:64]}.json"
    cnt = int(json.loads(cp.read_text()).get("count", 0)) if active and cp.exists() else 0
    txt = sp.read_text(encoding="utf-8", errors="replace")
    st, loops, backlog = parse_status(txt), unchecked(txt, "Open loops"), unchecked(txt, "Backlog")
    if st in STOP_STATUSES or st not in {"active", "waiting-external", "done"} or cnt >= MAX_CONTINUES:
        cp.unlink(missing_ok=True); return print("{}")
    vfail = ""
    if st == "done" and RUN_VERIFY:
        vc = parse_verify(txt)
        if vc:
            ok, msg = run_verify(vc, sp.parent.parent)
            if not ok: vfail = f"Verify failed ({vc}) -> {msg}"
    if (st == "waiting-external" and not loops) or (st == "done" and not loops and not backlog and not vfail):
        cp.unlink(missing_ok=True); return print("{}")
    nxt = cnt + 1; cp.write_text(json.dumps({"count": nxt}))
    if vfail:
        reason = f"[/persist v2 {nxt}/{MAX_CONTINUES}] {vfail}. Исправь и перепроверь."
    elif loops:
        reason = f"[/persist v2 {nxt}/{MAX_CONTINUES}] Открытых задач: {len(loops)} ({'; '.join(l[:80] for l in loops[:3])}). Делай следующий шаг в {sp}."
    elif backlog:
        reason = f"[/persist v2 {nxt}/{MAX_CONTINUES}] Open loops пуст, в Backlog: {len(backlog)} ({'; '.join(l[:80] for l in backlog[:3])}). Перенеси следующую в Open loops и делай."
    else:
        reason = f"[/persist v2 {nxt}/{MAX_CONTINUES}] Сверься с Global goal/ROADMAP/TODO/docs: добавь 1–3 реальные задачи и начни первую, либо переведи Status в done."
    print(json.dumps({"decision": dec, "reason": reason}, ensure_ascii=False))

if __name__ == "__main__":
    main()
```

4. **Сделай бэкап конфига хуков** (`<file>.bak-persist`) и **допиши** `Stop` hook (чужие хуки не трогай):
   - **Antigravity** (`~/.gemini/config/hooks.json`): `"persist-stop-gate": { "Stop": [{ "type": "command", "command": "python3 ~/.persist-loop/persist_stop.py --format agy", "timeout": 10 }] }`
   - **ZCode** (`~/.zcode/cli/config.json` → `hooks.events.Stop`): `[{ "hooks": [{ "type": "process", "command": "python3", "args": ["/ABS/PATH/.persist-loop/persist_stop.py", "--format", "zcode"], "timeoutMs": 8000, "statusMessage": "persist loop check" }] }]`
   - **Claude Code** (`~/.claude/settings.json` → `hooks.Stop`): `[{ "matcher": "", "hooks": [{ "type": "command", "command": "python3 ~/.persist-loop/persist_stop.py --format claude", "timeout": 10 }] }]`
   - Опционально добавь `PERSIST_RUN_VERIFY=1` в команду хука, чтобы `## Verify` реально запускался на попытке поставить `Status: done`.
5. **Проверь себя (позитив + негатив):** `active` / `waiting-external`+loops / `done`+backlog → `continue`/`block`; `paused` и `done` с пустыми списками и зелёным `Verify` → `{}`.
6. **Откат:** удали `<harness>/skills/persist`, убери `persist_stop.py` из конфига хуков и удали `~/.persist-loop/persist_stop.py`.
