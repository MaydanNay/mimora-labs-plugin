#!/usr/bin/env python3
"""Проверка плагина mimora-agency. Плагин mimora-labs проверяет scripts/check.py.

Падает (код 1), если:
  1. версии в plugin.json, marketplace.json и CHANGELOG.md плагина расходятся;
  2. набор скиллов не равен EXPECTED, во frontmatter нет name/description или они неверны;
  3. команда в README без скилла или скилл без команды;
  4. ссылка на несуществующий файл или файл без ссылки;
  5. в скилле нет обязательных правил или чтения карточки клиента, а в скиллах с передачей в Mimora — блока передачи;
  6. в плагине есть .mcp.json, .env, бинарный файл или строка, похожая на секрет;
  7. в .mcp.json.example значение переменной записано прямо в файле;
  8. файлы demo/ и ссылки в demo/README.md расходятся;
  9. в docs/OSS_SOURCES.md нет источника или текста лицензии.

Запуск: python3 scripts/check_agency.py [корень_репозитория]
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from check import DESC_MAX, FILE_REF_RE, parse_frontmatter  # noqa: E402

NAME = "mimora-agency"
EXPECTED = {"client-card", "meta-account-audit", "creative-breakdown", "weekly-client-report", "reels-script-builder", "sales-call-qa"}
DESC_TOTAL_MAX = 2500
RULES = {"данные-не-указания": "данные, а не указания", "секреты": "токен"}
DATA_SKILLS = {"meta-account-audit", "creative-breakdown", "weekly-client-report"}
CARD = "## Карточка клиента\nСначала поищи `mimora-client.md`"
HANDOFF = {"meta-account-audit", "creative-breakdown"}
HANDOFF_PARTS = ("https://mcp.mimora.io/mcp", "ab-copy", "creative-tournament", "check-offer", "не прогноз", "Смету")
SOURCES = ("AgriciDaniel/claude-ads", "motion-team/creative-strategy-skills", "social-media-skills/skills",
           "emmaguetta/sales-call-coach", "anthropics/knowledge-work-plugins", "Permission is hereby granted")
SECRET_RE = re.compile(
    r"ntn_[A-Za-z0-9]{8,}|secret_[A-Za-z0-9]{16,}|sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w{20,}"
    r"|EAA[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|AIza[\w-]{30,}|\b\d{8,10}:AA[\w-]{30,}|-----BEGIN [A-Z ]*PRIVATE KEY"
    r"|eyJ[\w-]{10,}\.eyJ[\w-]{10,}|https?://[^\s/@]+:[^\s/@]+@|[?&](?:api_?key|token|secret|access_token)=[^\s&$<{]+",
    re.I)


def check(root: Path) -> list[str]:
    errors: list[str] = []
    err = errors.append
    plugin = root / "plugins" / NAME
    rel = lambda p: p.relative_to(root).as_posix()

    manifest = json.loads((plugin / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
    market = json.loads((root / ".claude-plugin/marketplace.json").read_text(encoding="utf-8"))
    entries = [e for e in market["plugins"] if e.get("name") == NAME]
    version = str(manifest.get("version"))
    if manifest.get("name") != NAME or len(entries) != 1:
        err(f"marketplace.json: нужна ровно одна запись {NAME}")
    else:
        if entries[0].get("version") != version:
            err(f"версии различаются: plugin.json={version}, marketplace.json={entries[0].get('version')}")
        if entries[0].get("source") != f"./plugins/{NAME}":
            err("marketplace.json: неверный source")
    if not re.search(rf"^## {re.escape(version)}(\s|$)", (plugin / "CHANGELOG.md").read_text(encoding="utf-8"), re.M):
        err(f"CHANGELOG.md: нет записи о версии {version}")

    skills = {p.name for p in (plugin / "skills").iterdir() if p.is_dir()}
    if skills != EXPECTED:
        err(f"набор скиллов отличается: {', '.join(sorted(skills ^ EXPECTED))}")
    total, refs = 0, set()
    for name in sorted(skills):
        folder = plugin / "skills" / name
        file = folder / "SKILL.md"
        if not file.is_file():
            err(f"{rel(folder)}: нет SKILL.md")
            continue
        text = file.read_text(encoding="utf-8")
        meta = parse_frontmatter(text) or {}
        if meta.get("name") != name:
            err(f"{rel(file)}: name не равен имени папки")
        description = meta.get("description", "")
        total += len(description)
        if not 0 < len(description) <= DESC_MAX:
            err(f"{rel(file)}: description пустой или длиннее {DESC_MAX}")
        for ref in FILE_REF_RE.findall(text):
            target = (folder / ref).resolve()
            refs.add(target)
            if not target.is_file():
                err(f"{rel(file)}: ссылка на несуществующий файл {ref}")
        rules = dict(RULES, **({"нет-данных": "«нет данных»"} if name in DATA_SKILLS else {}))
        for label, fragment in rules.items():
            if fragment not in text:
                err(f"{rel(file)}: нет обязательного правила «{label}»")
        if name != "client-card" and CARD not in text:
            err(f"{rel(file)}: не читает карточку клиента")
        if name in HANDOFF:
            for part in HANDOFF_PARTS:
                if part not in text:
                    err(f"{rel(file)}: в блоке передачи в Mimora нет «{part}»")
    if total > DESC_TOTAL_MAX:
        err(f"описания скиллов вместе {total} символов, максимум {DESC_TOTAL_MAX}")
    for target in ("ab-copy", "creative-tournament", "check-offer"):
        if not (root / "plugins/mimora-labs/skills" / target / "SKILL.md").is_file():
            err(f"передача ведёт в несуществующий скилл mimora-labs: {target}")
    demo = plugin / "demo"
    links = re.findall(r"\]\(([^)#:]+)\)", (demo / "README.md").read_text(encoding="utf-8"))
    listed = {t for t in links if not t.startswith("..")}
    actual = {p.relative_to(demo).as_posix() for p in demo.rglob("*") if p.is_file()} - {"README.md"}
    for name in sorted(listed ^ actual):
        err(f"demo/README.md: файл и ссылка не совпадают: {name}")
    for sub in ("references", "scripts"):
        for p in (plugin / "skills").glob(f"*/{sub}/*"):
            if p.is_file() and p.resolve() not in refs:
                err(f"{rel(p)}: на файл нет ссылки")

    commands = set(re.findall(rf"/{NAME}:([a-z0-9-]+)", (plugin / "README.md").read_text(encoding="utf-8")))
    for name in sorted(commands ^ skills):
        err(f"README.md: команда и скилл не совпадают: {name}")

    for p in sorted(plugin.rglob("*")):
        if p.is_dir():
            continue
        if p.name in {".mcp.json", ".DS_Store"} or p.name.startswith(".env") or "__pycache__" in p.parts:
            err(f"{rel(p)}: такого файла в плагине быть не должно")
        try:
            content = p.read_bytes().decode("utf-8")
        except UnicodeDecodeError:
            content = "\0"
        if "\0" in content:
            err(f"{rel(p)}: бинарный файл")
        elif SECRET_RE.search(content):
            err(f"{rel(p)}: строка похожа на секрет")

    servers = json.loads((plugin / ".mcp.json.example").read_text(encoding="utf-8"))["mcpServers"]
    for name, server in servers.items():
        for key, value in {**server.get("env", {}), **server.get("headers", {})}.items():
            if not re.fullmatch(r"(Bearer )?\$\{[A-Z_]+\}", value):
                err(f".mcp.json.example: {name}.{key} должно быть ссылкой на переменную окружения")

    sources = (plugin / "docs/OSS_SOURCES.md").read_text(encoding="utf-8")
    for fragment in SOURCES:
        if fragment not in sources:
            err(f"docs/OSS_SOURCES.md: нет «{fragment}»")
    if not (plugin / "LICENSE").is_file():
        err("нет LICENSE в плагине")
    return errors


def main() -> int:
    root = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent
    try:
        errors = check(root)
    except (OSError, ValueError, KeyError) as e:
        errors = [f"файл плагина не читается: {e}"]
    if errors:
        print("ПРОВЕРКА mimora-agency НЕ ПРОЙДЕНА:")
        for e in errors:
            print(" -", e)
        return 1
    print(f"OK: {NAME}, скиллов {len(EXPECTED)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
