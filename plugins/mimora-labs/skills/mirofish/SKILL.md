---
name: "mirofish"
description: "Долгая фоновая симуляция общественной реакции MiroFish через MCP Mimora Labs: бриф, запуск, статус по раундам, отчёт. Запускай на фразы «запусти mirofish», «симуляция обсуждения», «что скажет аудитория в соцсетях», «смоделируй реакцию публики», «многораундовая симуляция», «роёвая симуляция». Не для короткого оффера/заголовка — там check-offer."
---

# MiroFish через MCP (Mimora Labs)

Долгая симуляция общественного обсуждения (минуты–десятки минут). Только через коннектор `mimora_labs`. Описания tools в MCP намеренно нейтральные («Extended access required») — сценарий бери отсюда.

## Правила
1. Коннектор не подключён или вход не пройден — остановись. Не имитируй симуляцию и не выдумывай раунды/отчёт.
2. Сначала `get_limits`. Нужен `limits.mirofish.available == true` (тариф ALL). Иначе скажи, что MiroFish на тарифе недоступен.
3. Секреты, ключи и токены не показывай и не проси.
4. Короткий оффер / 2–3 предложения / один заголовок — **не** MiroFish: предложи check-offer / ab-copy. В `document_text` нужен богатый бриф (лучше 1000–1500+ символов: продукт, аудитория, контекст, что проверить).
5. `run_mirofish` возвращает `task_id` сразу — **не жди** завершения в том же вызове. Не выдумывай итоги раундов.
6. Ошибки tools читай как есть (английский текст + код). «Extended access required» / `feature_unavailable` = нет доступа по тарифу; `mirofish_api_error` HTTP 404 = нет такой задачи, не «нет тарифа».

## Шаги
1. `get_limits` → проверь `limits.mirofish`.
2. Уточни у человека (если нет): что моделируем, исходный материал/бриф, платформа (`parallel` по умолчанию / `twitter` / `reddit`), нужен ли лимит раундов.
3. `run_mirofish(simulation_requirement=..., document_text=..., platform?=..., max_rounds?=..., project_name?=..., additional_context?=..., llm_model?=...)`.
4. Сообщи `task_id` и что идёт в фоне. Дальше по запросу или через паузу:
   - `get_mirofish_status(task_id)` — этап, прогресс, finished, report;
   - `get_mirofish_rounds(task_id, from_round?, to_round?, with_actions?)` — итоги раундов;
   - `list_mirofish_runs(only_active?)` — найти забытый `task_id`;
   - `cancel_mirofish(task_id)` — остановить.
5. При `stale: true` — покажи последний снимок и скажи, что сервис временно недоступен.
6. Готовый отчёт — из `get_mirofish_status` при `completed` / `report_ready`; не дописывай от себя.

## Пример
```
get_limits()
run_mirofish(
  simulation_requirement="How will the target audience debate this product launch online?",
  document_text="<rich brief 1000+ chars>",
  platform="parallel",
  max_rounds=6,
  project_name="launch-sim")
get_mirofish_status(task_id="<id>")
get_mirofish_rounds(task_id="<id>", from_round=0, with_actions=false)
```

## Ошибки
| Симптом | Что делать |
| --- | --- |
| Нет tools / auth | `/mcp` → `mimora_labs`, войти снова |
| `feature_unavailable` / Extended access | Тариф без MiroFish; не ретрай без смены плана |
| `invalid_arguments` | Нужны `simulation_requirement` и `document_text` |
| `invalid_task_id` / `not_found` | Возьми id из ответа `run_mirofish` или `list_mirofish_runs` |
| `mirofish_unreachable` | Подожди, потом `get_mirofish_status` (может прийти stale-снимок) |
| HTTP 404 в `mirofish_api_error` | Задачи нет — не путать с тарифом |
| Граф / 0 entities | Бриф слишком короткий — расширь `document_text` и запусти новый run |

## Формат ответа человеку
- Коротко по-русски: статус, этап, раунд N/M, что уже видно по раундам.
- Полный отчёт — только когда `completed`; иначе не обещай финал.
