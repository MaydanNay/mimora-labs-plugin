# Mimora Labs Plugin

Плагин и маркетплейс **Mimora Labs** для Claude и других ИИ-ассистентов с поддержкой MCP и `SKILL.md`: 29 сценариев: придумать и проверить оффер, рекламу, лендинг, цену и скрипт продаж, сравнить варианты и аудитории, провести кастдев, разобрать результат и собрать отчёт клиенту на ИИ-панелях (MCP-сервер `https://mcp.mimora.io/mcp`).

## Установка (Claude Code)

```bash
claude plugin marketplace add MaydanNay/mimora-labs-plugin
claude plugin install mimora-labs@mimora-labs
```

Затем в сессии откройте `/mcp`, выберите `mimora_labs` и авторизуйтесь.

## Подробнее

Список команд, установка в Claude Web / Desktop, кредиты и «Частые проблемы» — в [plugins/mimora-labs/README.md](plugins/mimora-labs/README.md). История версий — [CHANGELOG.md](CHANGELOG.md).

## Второй плагин: Mimora Agency

Для маркетинговых агентств: карточка клиента, аудит Meta Ads по CSV и XLSX, разбор креативов, недельный отчёт клиенту, сценарии Reels и контроль качества звонков. Работает без коннекторов и ставится отдельно:

```bash
claude plugin install mimora-agency@mimora-labs
```

Подробнее — [plugins/mimora-agency/README.md](plugins/mimora-agency/README.md).

## Для разработки

```bash
python3 scripts/check.py          # целостность: версии, скиллы, ссылки, инструменты, правила
python3 scripts/test_check.py     # проверка самой проверки
python3 scripts/test_skill_scripts.py  # скрипты внутри скиллов
python3 scripts/check_agency.py   # целостность плагина mimora-agency
python3 scripts/test_agency.py    # тесты плагина mimora-agency
python3 scripts/sync_to_monorepo.py --monorepo ../mimora_labs
```

- Личный кабинет и кредиты: [labs.mimora.io](https://labs.mimora.io)
- Платные запуски только после вашего явного «запускай» и сметы. Результаты — мнение ИИ-панели, а не исследование реальных людей.
