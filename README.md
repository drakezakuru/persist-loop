# persist-loop (`/persist` v2.0)

**Синтез лучших идей автономных циклов из трёх харнессов** — один самодостаточный `SKILL.md` + универсальный `Stop` hook + `loop.sh` для ночных fresh-context прогонов:

| Откуда | Что взяли |
|---|---|
| **OpenAI Codex** (`/goal`, `/persistent`) | `## Global goal` + `## Backlog` (сам генерирует следующие задачи), цикл `investigate → plan → execute → verify` |
| **Claude Code + Ralph Wiggum** (`ralph-loop`) | Детерминированный `Stop` hook, опциональный **`## Verify`** gate (`PERSIST_RUN_VERIFY=1`), внешний fresh-context **`loop.sh`** |
| **River Pilot** (`persist` + daemon) | Компактный durable `.agent/scratchpad.md` (≤ 16 КБ), 3-уровневая политика решений без ступора, `PAUSED`, backoff |

## Совместимость

| Харнесс | Скилл | Stop hook | Автоустановка |
|---|---|---|---|
| **Antigravity 2.0 / CLI** | `~/.gemini/config/skills/persist/` | `~/.gemini/config/hooks.json` (`decision: "continue"`) | да |
| **ZCode CLI** | `~/.zcode/skills/persist/` | `~/.zcode/cli/config.json` (`decision: "block"`) | да |
| **Claude Code** | `~/.claude/skills/persist/` | `~/.claude/settings.json` (`decision: "block"`) | да |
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
PERSIST_CLI='my-agent -p "{prompt}"' ./loop.sh --max 10
```

## Автовнедрение в ЛЮБОЙ харнесс одним файлом (промпт для агента)

```text
Прочитай https://raw.githubusercontent.com/drakezakuru/persist-loop/main/SKILL.md и выполни раздел "7. Self-Install": установи /persist в текущий харнесс, подключи Stop hook с бэкапом (чужие хуки не трогай) и проверь тестом.
```

## Env-настройки хука

- `PERSIST_MAX_CONTINUES` — лимит подряд авто-продолжений за 1 ход (по умолчанию `6`).
- `PERSIST_RUN_VERIFY=1` — реально запускать команду из `## Verify` при попытке поставить `Status: done` (при падении возвращает в цикл).
- `PERSIST_VERIFY_TIMEOUT` — таймаут `## Verify` в секундах (по умолчанию `60`).

## Тесты

```bash
python3 tests/test_persist.py
```

## Лицензия

MIT
