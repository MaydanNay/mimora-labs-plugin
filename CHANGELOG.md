# Changelog

## 0.5.0 — 2026-12-24

### Добавлено
- 14 скиллов, всего 29: `launch-check`, `research-plan`, `offer-builder`, `landing-check`, `sales-script`, `quick-poll`, `price-framing`, `compare-segments`, `competitor-check`, `dig-results`, `talk-deeper`, `brand-hub`, `build-audience`, `learnings`.
- `client-report/scripts/build_report.py`: автономный HTML-отчёт из JSON. Оговорку про ИИ-панель добавляет сам, проценты для групп меньше 10 человек не показывает.
- `dig-results/scripts/panel_stats.py`: разница или шум, интервал доли, расчёт размера группы. Формулы сравнения те же, что у сервера.
- Субагент `result-analyst` для больших результатов: только инструменты чтения.
- Справочники `references/` в шести скиллах.
- `check.py`: ссылки на файлы внутри скиллов, инструменты субагентов, неиспользуемые инструменты сервера, общий объём описаний, версия Codex-манифеста. Новый `scripts/test_skill_scripts.py`.

### Исправлено
- `reaction-check`: сценарий брал `cast_id` из результата теста, но сервер его там не отдаёт. Теперь связка «реакции → панель на тех же людях» описана честно: те же люди только при известном `cast_id` из `create_cast`.
- `choose-test`: возвращена строка про MiroFish, которая была только в копии монорепозитория и пропала бы при синхронизации.

### Изменено
- `start`, `choose-test`, `my-results`, `build-funnel`, `ab-copy`, `objection-handling`, `pick-audience`, `check-offer` ведут в новые сценарии.
- README плагина сгруппирован по задачам.
- `sync_to_monorepo.py` обходится без rsync и обновляет `marketplace.json` монорепозитория.
- В `plugin.json` добавлена ссылка на политику конфиденциальности.

## 0.4.0 — 2026-12-11

### Добавлено
- Скиллы `choose-test` (выбор метода по цели), `custdev-interview`, `reaction-check` и `build-funnel` (воронка из нескольких шагов; работает, только когда воронки открыты в коннекторе).
- В `tools.txt` добавлены инструменты воронок.

### Изменено
- `mirofish`: сценарий и аргументы берутся из `get_limits`, добавлены `brand_id`, `context_warning` и разбор новых ошибок.
- ab-copy, check-offer, creative-tournament: ориентир цены досоздания человека — 3 кредита вместо 2 (точную сумму по-прежнему показывает ответ сервера).

## 0.3.2 — 2026-12-06

### Исправлено
- Флаг `model_mixed: true` в результатах панели больше не трактуется как «выборка неоднородна»: у разных людей разные модели по их профилю, это норма, предупреждать об этом не нужно и это не запасная модель. Исправлено в 8 скиллах: ab-copy, check-offer, client-report, creative-tournament, deep-panel, my-results, objection-handling, rewrite-and-retest.

## 0.3.1 — 2026-11-29

### Добавлено
- Скилл `mirofish`: долгая фоновая симуляция через MCP (`run_mirofish` / status / rounds / list / cancel); в `tools.txt` добавлены `get_mirofish_rounds`, `list_mirofish_runs`.

## 0.3.0 — 2026-11-26

Устойчивость к ошибкам модели и защита от рассинхрона правил; функциональность скиллов не менялась.

### Добавлено
- `scripts/check.py` и `.github/workflows/check.yml`: проверка версий (plugin.json = marketplace.json = CHANGELOG), frontmatter скиллов (name = имя папки, description ≤ 1024), команд README, имён инструментов по `tools.txt`, обязательных правил в скиллах, блоков «Пример» и «Ошибки» в платных скиллах.
- `tools.txt`: список инструментов MCP-сервера (сверять при каждом релизе сервера).
- Блоки «Пример» (вызовы `ask_panel` / `estimate_test_cost` / `start_express_test` и шаблон ответа) в check-offer, ab-copy, creative-tournament, deep-panel, rewrite-and-retest. Примеры составлены по схемам сервера, а не сняты с живого вызова.
- Разделы «Ошибки» в платных скиллах: таймаут, частичный раунд (`partial`), `failed` / `hold_released`, пустая подгруппа, истёкший `quote_id`, предупреждение о наводящем вопросе.
- Фразы для автозапуска в `description` всех 8 скиллов.
- В README плагина раздел «Частые проблемы»; корневой README сокращён.

- Новые скиллы `start` (вход и диагностика через get_limits) и `my-results` (list_panels, list_tests, get_panel, get_test_status): только чтение, кредиты не тратят. Вне исходного ТЗ, добавлены по запросу.

### Изменено
- check-offer и creative-tournament: убраны повторы между правилами и шагами, правила объединены без изменения смысла.
- Решение по R4: общие правила остаются копиями в скиллах (`shared/rules.md` не вводится), пока не подтверждено, что Claude Code, веб и десктоп подгружают связанные файлы. Рассинхрон ловит `scripts/check.py`.
- Мат в цитатах по-прежнему не маскируется (решение владельца продукта).

## 0.2.12

- Выравнены правила и метаданные скиллов, уточнены форматные примечания.
- Убрано правило маскировки мата в скиллах и README.
