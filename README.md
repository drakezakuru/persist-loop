# persist-loop (`/persist` v3.0)

**Синтез лучших идей автономных циклов** — один самодостаточный `SKILL.md` + универсальный `Stop` hook (без тупого капа `6`!) + `.agent/prd.json` + `loop.sh` для ночных fresh-context прогонов:

| Откуда | Что взяли |
|---|---|
| **OpenAI Codex** (`/goal`, `/persistent`) | `## Global goal` + `## Backlog` + re-audit перед `waiting-external`, цикл `investigate → plan → execute → verify` |
| **snarktank/ralph** (`ralph-loop`) | Контракт **`.agent/prd.json`** (`passes: false → true`), детерминированный `Stop` hook, **`## Verify`** gate (`PERSIST_RUN_VERIFY=1`), внешний fresh-context **`loop.sh`** |
| **loop-engineering** | **Maker / Checker** сверка `git diff` и изначального запроса перед закрытием |
| **River Pilot** (`persist` + daemon) | Компактный durable `.agent/scratchpad.md` (≤ 16 КБ), 3-уровневая политика решений без ступора, `PAUSED`, анти-залипание |

## Совместимость

| Харнесс | Скилл | Stop hook | Автоустановка |
|---|---|---|---|
| **Antigravity 2.0 / CLI** | `~/.gemini/config/skills/persist/` | `~/.gemini/config/hooks.json` (`decision: "continue"`, `75s`) | да |
| **ZCode CLI** | `~/.zcode/skills/persist/` | `~/.zcode/cli/config.json` (`decision: "block"`, `75000ms`) | да |
| **Claude Code** | `~/.claude/skills/persist/` | `~/.claude/settings.json` (`decision: "block"`, `75s`) | да |
| **Agents / Shared** | `~/.agents/skills/persist/` | вручную (если поддерживается) | скилл |
| **Codex** | `~/.codex/skills/persist/` | вручную (если поддерживается) | скилл |

## Быстрая установка

```bash
python3 install.py --dry-run   # посмотреть изменения
python3 install.py             # авто-детект + бэкапы конфигов
python3 install.py --uninstall # чистый откат
```

## Ночной fresh-context цикл (`loop.sh`)

```bash
./loop.sh --cli claude --max 10   # или --cli codex / --cli agy
PERSIST_CLI='my-agent -p "$PERSIST_PROMPT"' ./loop.sh --max 10
```

## Автовнедрение в ЛЮБОЙ харнесс одним файлом

```text
Прочитай https://raw.githubusercontent.com/drakezakuru/persist-loop/main/SKILL.md и выполни раздел "7. Self-Install": установи /persist в текущий харнесс, подключи Stop hook с бэкапом (чужие хуки не трогай) и проверь тестом.
```

## Env-настройки хука

- `PERSIST_MAX_CONTINUES` — лимит подряд авто-продолжений за 1 ход (по умолчанию **`0` = бесконечно**, пока есть прогресс!).
- `PERSIST_MAX_STALL` — стоп после N одинаковых тиков без прогресса по git/scratchpad (по умолчанию **`4`**; `0` = никогда).
- `PERSIST_RUN_VERIFY=1` — реально запускать команду из `## Verify` при попытке поставить `Status: done`.
- `PERSIST_VERIFY_TIMEOUT` — таймаут `## Verify` в секундах (по умолчанию `60`).

> Важно: в Antigravity/ZCode/Claude сам харнесс может иметь собственный внутренний потолок вызовов (`MAX_FORCED_INVOCATIONS` / token budget). Для реально бесконечных ночных прогонов используй `./loop.sh`.

## Тесты

```bash
python3 tests/test_persist.py
```

## Лицензия

MIT
