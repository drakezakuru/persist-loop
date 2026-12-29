---
name: persist
description: Автономный персистентный цикл работы по мотивам River Pilot. Активируется по команде /persist (а также /persist 30m, /persist status, /persist stop) или просьбе работать в цикле. Сам ведёт открытые петли через .agent/scratchpad.md, спрашивает когда нужно, а если пользователь не отвечает — принимает безопасные обратимые решения сам или паркует опасные вопросы в Deferred и идёт делать всё остальное.
tags: [persist, persistent-loop, loop, autonomous, scratchpad, chief-of-staff, workflow, дежурный, автономный, цикл]
---

# /persist

Аналог команды `/persist` из River Pilot, адаптированный под Antigravity.

## Подкоманды

- **`/persist`** (или **`/persist <задача>`**) — включить персистентный цикл (создаёт/читает `.agent/scratchpad.md` и начинает работу с базовым интервалом, по умолчанию `60m`, если нужен таймер).
- **`/persist <интервал>`** (например, `/persist 30m`, `/persist 2h`) — то же, но с заданным интервалом проверок через `schedule`.
- **`/persist status`** — короткий срез по `.agent/scratchpad.md` (что в работе, какие `Deferred` ждут ответа, какие решения приняты сам).
- **`/persist stop`** (или `стоп` / `пауза`) — поставить цикл на паузу: блок `PAUSED` в начало `.agent/scratchpad.md` + снять активные таймеры (`manage_task`).

## Когда применять

- Пользователь пишет `/persist` (с аргументами или без).
- Просит: «работай в цикле», «доделай сам пока я отойду», «держи задачу живой», «спрашивай если надо, но не тормози», «проверяй периодически».
- Длинный многошаговый проект, где часть решений очевидна, а часть требует подтверждения.

## 1. Рабочая память — `.agent/scratchpad.md`

Храни состояние в одном компактном файле `.agent/scratchpad.md` (держать в пределах **16 КБ** — как в River Pilot). Это единственный источник правды для следующего хода.

Минимальная структура:

```markdown
# Scratchpad

## Status
active | waiting-external | waiting-user | paused | done

## Goal
<1–3 строки: к чему идём>

## Open loops
- [ ] <задача / проверка / фоновый процесс / что ждём>

## Deferred / Waiting on user
- [P0|P1|P2|P3] <вопрос>
  - blocked_on: <что конкретно стоит>
  - recommendation: <мой вариант>
  - tier: yellow (assume on next tick) | red (hard park)
  - status: asked <дата/время>

## Autonomous decisions
- <дата/время> — <что решил> — <почему> — <как откатить> [assumed?]

## Next step
<одно конкретное действие на следующий тик>
```

> Если задачу поставили на паузу — ставь в самое начало файла блок `PAUSED` (на каком безопасном шаге остановились, что осталось, в каком порядке возобновлять).

## 2. Контракт каждого хода (Action-first, НЕ пассивное ожидание)

**Главное правило:** `/persist` — это **не сторож, который раз в 20 минут смотрит на логи и ложится спать**, а рабочий цикл, который **ебашит полезную работу, пока она есть**.

1. **Прочитай `.agent/scratchpad.md`** — что в работе, что обещано, какие вопросы отложены.
2. **Проверь реальное состояние** — файлы, тесты, фоновые задачи, ветки/PR, метрики, ошибки. Не верь старому саммари на слово.
3. **Если есть любая независимая работа — ДЕЛАЙ ЕЁ ПРЯМО СЕЙЧАС, не ставь таймер!**
   - Есть слабая метрика (например, высокий FPR / низкий recall) → делай error analysis, фичи, пороги, новый бейзлайн.
   - Ждёшь удалённую/фоновую джобу → пока она крутится, пиши код следующего этапа, тесты, eval-скрипты, документацию интеграции, рефакторинг.
   - Не уходи в `schedule` только потому, что «проверил статус и всё идёт ровно».
4. **Обнови `.agent/scratchpad.md`**, фиксируя реальные изменения (артефакты, метрики, коммиты, новые петли).
5. **Уходи в `schedule` ТОЛЬКО когда реально упёрся в ожидание** — то есть ВСЕ независимые задачи из `Open loops` сделаны или заблокированы на внешнем процессе / 🔴-решении пользователя. Перед тем как поставить таймер, честно проверь: *«Нельзя ли сейчас написать хоть один полезный кусок кода, тест или улучшение, пока фоновый процесс бежит?»*

## 2.1 Режим работы (2 фазы — НЕ останавливаться на полпути)
- **Active phase (работа есть):** НЕ пиши финальный отчёт и НЕ сдавай ход после одного шага! Цепляй следующий пункт из `Open loops` **в этом же ходу** (код → тест → замер → следующий шаг → снова код), пока локальные задачи не закончатся или не упрёшься в реальный лимит/внешний блок.
- **Проактивный аудит и генерация задач (когда `Open loops` опустел):** перед тем как даже думать о `Status: done`, обязательно проверь **глобальную цель проекта** (`Goal` в `scratchpad.md`, `ROADMAP.md`, `TODO.md`, `docs/`, `AGENTS.md`, последние коммиты, незакрытые фичи и ревью):
  - есть ли недоделанные глобальные фичи, режимы, пресеты/типы (например, типы монтажа, пайплайны, экраны, экспорт)?
  - есть ли слабая метрика, высокий FPR, низкий recall, флаки-тесты или ошибки окружения?
  - есть ли непокрытые негативные/граничные тесты, невалидированные пути, мёртвый код или узкие места по скорости?
  Нашёл 1–3 самых полезных улучшения → **сам допиши их в `Open loops`, оставь `Status: active` и сразу делай первую**.
  Ставить `Status: done` разрешено **ТОЛЬКО** если глобальная цель реально исчерпана, либо пользователь прямо попросил остановиться.
- **Continue tick (если ход всё-таки надо завершить, а задачи в `Open loops` ещё есть):** держи `Status: active` (вшитый глобальный Stop-hook `~/.gemini/config/hooks/persist_stop.py` автоматически вернёт тебя в цикл до 6 раз за ход), либо поставь короткий `schedule` (`30s`–`60s`).
- **Wait phase (локальных задач реально 0, ждём внешний процесс):** поставь `schedule`, смени `Status` на `waiting-external`, а на тихом тике не раздувай ответ — одной строкой подтверди, что всё спокойно, и увеличь интервал (`×2`, потолок ~8 ч).

## 3. Политика вопросов: спросить → решить самому → отложить

Вместо того чтобы блокировать весь поток из-за одного вопроса, дели каждое решение на **3 уровня**:

### 🟢 Auto-decide (решаю сам, не дёргаю)
- Обратимые локальные правки, фикс очевидных багов, тесты, типы, линтер.
- Следование уже существующему стилю/архитектуре репозитория.
- Внутренние детали реализации, которые не меняют внешний контракт, деньги и данные.
- **Merge PR / веток**, если проверки/тесты зелёные и конфликтов нет.
- **Деплой** (staging/prod), если проект настроен, тесты зелёные и шаг явно входит в задачу.
- **Ключи и конфиги**, если пользователь их уже передал — класть только в локальные игнорируемые файлы (`.env`/локальный конфиг, **никогда** в frontend JS, git или релиз-архивы).
- **Обязанность:** записать коротко в `Autonomous decisions` (`что / почему / как откатить`).

### 🟡 Ask & Continue (спрашиваю, а если молчат — принимаю рекомендацию)
- Вкусовые и продуктовые развилки (UX, названия, дефолтные параметры, структура экранов).
- **Действие сейчас:** задай короткий вопрос с чётким `recommendation` (через `ask_question` или в блоке `Needs you`). Пометь в `Deferred` как `tier: yellow`. **Сразу продолжай** все независимые задачи.
- **Если ответа нет к следующему тику / таймауту:** прими свой `recommendation`, пометь в `Autonomous decisions` тегом `[assumed — awaiting override]` и убедись, что правку легко откатить (отдельный шаг/константа/коммит).

### 🔴 Ask & Park (спрашиваю и паркую только этот пункт)
- Необратимое удаление пользовательских данных/БД/бэкапов и `force-push` поверх чужой истории.
- Траты денег, кредитов, платных подписок, покупок.
- Внешние сообщения другим реальным людям и публичные посты от имени пользователя.
- **Действие сейчас:** **никогда не угадывай и не обходи запрет.** Положи в `Deferred` как `tier: red` с приоритетом `P0–P3`, `blocked_on` и `recommendation`, и **продолжай делать всё, что не зависит от этого решения**.
- **Если ответа нет:** держи в `Deferred`, не дублируй вопрос на каждом тике — напоминай только если сменился контекст или в итоговом дайджесте.

## 4. Приоритеты отложенных вопросов

- `P0` — работа полностью стоит или растёт риск поломки/потери.
- `P1` — скоро понадобится для следующего этапа.
- `P2` — обычное решение, можно закрыть позже.
- `P3` — неблокирующая идея / улучшение.

На один дайджест пользователю сначала выноси `P0/P1` с готовыми вариантами и рекомендацией, а не простыню текста.

## 5. Тихие тики, ожидание и backoff

- Для отложенной проверки или периодического лупа используй **`schedule`** (одноразовый таймер или cron) — **никогда** не используй `sleep` в shell для ожидания.
- **Quiet tick:** если ничего не изменилось и нет действий → не трогай код и не переписывай `scratchpad.md`; увеличивай интервал (`×2`, потолок ~8 ч). Любое реальное событие или правка сбрасывает интервал к базовому.
- **Ошибки / лимиты:** при транзиентной ошибке делай backoff (`1 → 2 → 4…` мин); при исчерпании квоты/лимита — жди окно сброса, а не долби повторно каждую минуту.

## 6. Пауза и остановка

- Любое `Stop` / `стоп` / `пауза` / отмена от пользователя имеет абсолютный приоритет.
- Немедленно: останови активные изменения, запиши `PAUSED` в начало `.agent/scratchpad.md`, сними активные таймеры/cron (через `manage_task`) и коротко подтверди.

## Анти-паттерны

- Не ставить `schedule` и не переключать `Status` на `waiting-external`, пока есть хоть одна незакрытая локальная задача (`- [ ]` в `Open loops`), флаки-тест, ошибка окружения или улучшение, которое можно сделать параллельно с фоновым процессом. (Stop-hook теперь не выпускает из цикла на `waiting-external`, пока в `Open loops` есть `- [ ]`.)
- Не стопорить весь проект из-за одного 🟡 или 🔴 вопроса, пока есть независимая работа.
- Не принимать тишину пользователя за согласие на 🔴-действия (необратимое удаление данных, `force-push`, деньги, внешние сообщения людям).
- Не путать «норм» / «выглядит хорошо» с явным разрешением на необратимое удаление или траты.
- Не запускать цикл ради цикла и не делать косметические правки на тихом тике.
- Не копить бесконечно длинный `scratchpad.md` — закрытые петли удаляй, оставляя только живой контекст и недавние решения.

---

## 7. Self-Install: внедрение `/persist` в текущий харнесс (одним файлом)

Если пользователь просит «установи `/persist` в себя / в этот харнесс» — **сделай это сам по шагам**:

1. **Определи текущий харнесс** (проверь, какая директория существует):
   - **Antigravity:** `~/.gemini/config/` (`skills/persist/SKILL.md`, `hooks.json`, формат `agy` → `decision: "continue"`)
   - **ZCode:** `~/.zcode/` (`skills/persist/SKILL.md`, `cli/config.json`, формат `zcode` → `decision: "block"`)
   - **Claude Code:** `~/.claude/` (`skills/persist/SKILL.md`, `settings.json`, формат `claude` → `decision: "block"`)
   - **Codex / Agents / другой:** найди свою папку `skills/` и (если есть) конфиг lifecycle-хуков с событием `Stop`.
2. **Положи этот `SKILL.md`** в `<harness>/skills/persist/SKILL.md`.
3. **Запиши `~/.persist-loop/persist_stop.py`** (`chmod +x`):

```python
#!/usr/bin/env python3
import json, os, re, sys
from pathlib import Path

MAX_CONTINUES = int(os.environ.get("PERSIST_MAX_CONTINUES", "6"))
STOP_STATUSES = {"paused", "done", "waiting-external", "waiting-user", "stopped"}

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

def parse_status(text):
    head = "\n".join(text.splitlines()[:8]).upper()
    if "PAUSED" in head and "## STATUS" not in head: return "paused"
    m = re.search(r"(?im)^##\s*Status\s*\n+\s*([^\n#]+)", text)
    return re.split(r"[\s|—:]+", m.group(1).strip().lower(), 1)[0] if m else ""

def open_loops(text):
    m = re.search(r"(?is)^##\s*Open loops\s*\n(.*?)(?=^##\s|\Z)", text, re.MULTILINE)
    return [l.strip() for l in m.group(1).splitlines() if re.match(r"^\s*-\s*\[\s\]\s+", l)] if m else []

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
    st = parse_status(txt)
    if st != "active" or st in STOP_STATUSES or cnt >= MAX_CONTINUES:
        cp.unlink(missing_ok=True); return print("{}")
    nxt = cnt + 1; cp.write_text(json.dumps({"count": nxt}))
    loops = open_loops(txt)
    reason = (
        f"[/persist hook {nxt}/{MAX_CONTINUES}] Status=active, открытых задач: {len(loops)} ({'; '.join(l[:80] for l in loops[:3])}). Продолжай делать следующий шаг в {sp}."
        if loops else
        f"[/persist hook {nxt}/{MAX_CONTINUES}] Status=active, Open loops пуст в {sp}. Сделай 1 проактивный аудит (слабая метрика/тесты/узкое место) -> добавь 1–3 задачи и делай, иначе переведи Status в done или waiting-external."
    )
    print(json.dumps({"decision": dec, "reason": reason}, ensure_ascii=False))

if __name__ == "__main__":
    main()
```

4. **Сделай бэкап конфига хуков** (`<file>.bak-persist`) и **допиши** `Stop` hook, **не удаляя чужие хуки**:
   - **Antigravity** (`~/.gemini/config/hooks.json`):
     ```json
     "persist-stop-gate": {
       "Stop": [{ "type": "command", "command": "python3 ~/.persist-loop/persist_stop.py --format agy", "timeout": 10 }]
     }
     ```
   - **ZCode** (`~/.zcode/cli/config.json` → `hooks.events.Stop`):
     ```json
     [{ "hooks": [{ "type": "process", "command": "python3", "args": ["~/.persist-loop/persist_stop.py", "--format", "zcode"], "timeoutMs": 8000, "statusMessage": "persist loop check" }] }]
     ```
   - **Claude Code** (`~/.claude/settings.json` → `hooks.Stop`):
     ```json
     [{ "matcher": "", "hooks": [{ "type": "command", "command": "python3 ~/.persist-loop/persist_stop.py --format claude", "timeout": 10 }] }]
     ```
   - *(В ZCode лучше подставить абсолютный путь вместо `~`, если `args` передаётся без shell-экспансии.)*
   - Если у харнесса вообще нет `Stop` hook — просто оставь `SKILL.md` и используй встроенный режим целей/таймера (`/goal`, `schedule`, cron).
5. **Проверь себя (позитив + негатив):** прогони тестовый JSON через `~/.persist-loop/persist_stop.py` на временном `.agent/scratchpad.md` (`active` → `continue`/`block`, `paused` → `{}`) и провалидируй JSON конфига.
6. **Откат:** удали `<harness>/skills/persist`, убери запись `persist_stop.py` из конфига хуков и удали `~/.persist-loop/persist_stop.py`.
