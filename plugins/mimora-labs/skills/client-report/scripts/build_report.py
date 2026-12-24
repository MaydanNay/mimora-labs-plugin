#!/usr/bin/env python3
"""Собирает один HTML-файл отчёта клиенту из JSON (формат: references/report-data.md).

  python3 build_report.py report.json report.html

Только стандартная библиотека. Файл автономный: без внешних шрифтов, скриптов и запросов.
Оговорку про ИИ-панель скрипт добавляет сам, убрать её через JSON нельзя.
"""
from __future__ import annotations

import json
import re
import sys
from html import escape
from pathlib import Path

DISCLAIMER = (
    "Результаты получены на ИИ-панели Mimora Labs и отражают реакции смоделированной аудитории. "
    "Это не исследование реальных людей. Перед крупным бюджетом рекомендуем проверить решение на реальной выборке."
)
VERDICTS = {
    "go": ("✓", "Можно запускать", "good"),
    "fix": ("!", "Запускать после правок", "warning"),
    "stop": ("✕", "Не запускать в этом виде", "critical"),
}
STANCES = (("for", "За", "s-for"), ("neutral", "Нейтрально", "s-neutral"),
           ("doubt", "Сомневаются", "s-doubt"), ("against", "Против", "s-against"))
KNOWN = {"title", "client", "date", "task", "audience", "verdict", "stances", "charts", "findings", "liked",
         "confused", "objections", "recommendations", "next_checks", "accent", "prepared_by"}
SMALL_GROUP = 10


class DataError(ValueError):
    pass


def text(value: object, where: str) -> str:
    if not isinstance(value, (str, int, float)) or isinstance(value, bool) or not str(value).strip():
        raise DataError(f"{where}: нужен непустой текст")
    return escape(str(value).strip())


def whole(value: object, where: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise DataError(f"{where}: нужно целое число от 0")
    return value


def rows(data: dict, key: str) -> list:
    value = data.get(key) or []
    if not isinstance(value, list):
        raise DataError(f"{key}: нужен список")
    return value


def record(value: object, where: str) -> dict:
    if not isinstance(value, dict):
        raise DataError(f"{where}: нужен объект")
    return value


def section(title: str, body: str) -> str:
    return f"<section><h2>{title}</h2>{body}</section>" if body else ""


def bullets(data: dict, key: str, tag: str = "ul") -> str:
    items = "".join(f"<li>{text(item, f'{key}[{i}]')}</li>" for i, item in enumerate(rows(data, key)))
    return f"<{tag}>{items}</{tag}>" if items else ""


def share(count: int, total: int) -> str:
    """В маленькой группе процент обманывает, поэтому только «сколько из скольких»."""
    return f"{count} из {total}" + (f" · {round(100 * count / total)}%" if total >= SMALL_GROUP else "")


def stance_bar(data: dict) -> str:
    raw = data.get("stances")
    if raw is None:
        return ""
    raw = record(raw, "stances")
    extra = set(raw) - {key for key, _, _ in STANCES}
    if extra:
        raise DataError(f"stances: неизвестные ключи {sorted(extra)}")
    parts = [(label, css, whole(raw.get(key, 0), f"stances.{key}")) for key, label, css in STANCES]
    total = sum(count for _, _, count in parts)
    if not total:
        raise DataError("stances: сумма равна нулю")
    shown = [part for part in parts if part[2]]
    bar = "".join(
        f'<span class="{css}" style="flex:{count}" title="{label}: {share(count, total)}"></span>'
        for label, css, count in shown
    )
    legend = "".join(f'<li><i class="{css}"></i>{label}: <b>{share(count, total)}</b></li>' for label, css, count in shown)
    return f'<div class="stack" aria-hidden="true">{bar}</div><ul class="legend">{legend}</ul>'


def chart(raw: object, where: str) -> str:
    raw = record(raw, where)
    total = whole(raw.get("total"), f"{where}.total")
    if not total:
        raise DataError(f"{where}.total: сколько человек ответило, больше 0")
    items = raw.get("rows")
    if not isinstance(items, list) or not items:
        raise DataError(f"{where}.rows: нужен непустой список")
    out = []
    for i, item in enumerate(items):
        item = record(item, f"{where}.rows[{i}]")
        label = text(item.get("label"), f"{where}.rows[{i}].label")
        count = whole(item.get("count"), f"{where}.rows[{i}].count")
        if count > total:
            raise DataError(f"{where}.rows[{i}]: {count} больше total={total}")
        width = 100 * count / total
        out.append(
            f'<tr title="{label}: {share(count, total)}"><th scope="row">{label}</th>'
            f'<td class="track"><span style="width:{width:.1f}%"></span></td><td class="num">{share(count, total)}</td></tr>'
        )
    return f'<h3>{text(raw.get("title"), f"{where}.title")}</h3><table class="bars"><tbody>{"".join(out)}</tbody></table>'


def quotes(data: dict, key: str) -> str:
    out = []
    for i, item in enumerate(rows(data, key)):
        where = f"{key}[{i}]"
        item = record(item, where)
        quote = item.get("quote")
        who = f" <cite>{text(item['person'], where + '.person')}</cite>" if item.get("person") else ""
        cited = f"<blockquote>«{text(quote, where + '.quote')}»{who}</blockquote>" if quote else ""
        out.append(f"<li>{text(item.get('text'), where + '.text')}{cited}</li>")
    return f"<ul>{''.join(out)}</ul>" if out else ""


def objections(data: dict) -> str:
    out = []
    for i, item in enumerate(rows(data, "objections")):
        where = f"objections[{i}]"
        item = record(item, where)
        quote = f"<blockquote>«{text(item['quote'], where + '.quote')}»</blockquote>" if item.get("quote") else ""
        kind = f"<small>{text(item['type'], where + '.type')}</small>" if item.get("type") else ""
        out.append(
            f"<tr><td>{text(item.get('text'), where + '.text')}{kind}{quote}</td>"
            f"<td>{text(item.get('answer'), where + '.answer')}</td></tr>"
        )
    head = "<thead><tr><th>Возражение</th><th>Что с ним делать</th></tr></thead>"
    return f'<table class="grid">{head}<tbody>{"".join(out)}</tbody></table>' if out else ""


def ink_for(accent: str) -> str:
    """Белый или тёмный текст на фирменном цвете: берём более контрастный."""
    channels = [int(accent[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels)
    lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
    return "#ffffff" if 1.05 / (lum + 0.05) >= (lum + 0.05) / 0.0593 else "#191919"


CSS = """
:root{color-scheme:light;--bg:#fff;--soft:#f5f5f3;--ink:#191919;--mute:#5f5f5f;--line:#e2e2df;--bar:#257de0;
--for:#257de0;--neutral:#c9c9c6;--doubt:#f2a600;--against:#dc3c3d}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.55 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
header{background:var(--accent);color:var(--on);padding:48px 24px}header>div{max-width:820px;margin:0 auto}
header p{margin:0 0 8px;opacity:.9}h1{margin:0;font-size:clamp(28px,5vw,40px);line-height:1.15;text-wrap:balance}
main{max-width:868px;margin:0 auto;padding:32px 24px 64px}section{margin:0 0 40px}h2{font-size:22px;margin:0 0 12px}h3{font-size:16px;margin:24px 0 8px}
p{margin:0 0 12px}ul,ol{margin:0;padding-left:22px}li{margin:0 0 10px}blockquote{margin:6px 0 0;color:var(--mute);font-style:italic}
cite{font-style:normal}cite:before{content:"— "}small{display:block;color:var(--mute)}
.verdict{display:flex;gap:16px;background:var(--soft);border-radius:12px;padding:20px;margin:0 0 32px}
.verdict i{flex:none;width:36px;height:36px;border-radius:50%;display:grid;place-items:center;font:700 18px/1 system-ui;color:#191919}
.good i{background:#0aac23}.warning i{background:#fbb315}.critical i{background:#dc3c3d;color:#fff}.verdict p{margin:4px 0 0}
.facts{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:16px;margin:16px 0 0}
.facts div{border-top:1px solid var(--line);padding-top:8px}.facts dt{color:var(--mute);font-size:14px}.facts dd{margin:0;font-size:24px;font-weight:600}
.stack{display:flex;gap:2px;height:24px;border-radius:4px;overflow:hidden}.s-for{background:var(--for)}.s-neutral{background:var(--neutral)}
.s-doubt{background:var(--doubt)}.s-against{background:var(--against)}
.legend{list-style:none;padding:0;margin:12px 0 0;display:flex;flex-wrap:wrap;gap:6px 20px}.legend li{margin:0}
.legend i{display:inline-block;width:12px;height:12px;border-radius:3px;margin-right:8px}
table{border-collapse:collapse;width:100%}.bars th{font-weight:400;text-align:left;width:34%;padding:6px 12px 6px 0;overflow-wrap:anywhere}
.track span{display:block;height:16px;min-width:2px;background:var(--bar);border-radius:0 4px 4px 0}.num{width:120px;text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}
.grid th,.grid td{text-align:left;vertical-align:top;padding:12px 16px 12px 0;border-bottom:1px solid var(--line);width:50%;overflow-wrap:anywhere}
footer{border-top:1px solid var(--line);padding-top:16px;color:var(--mute);font-size:14px}
@media(max-width:560px){.bars th{width:38%}.num{width:92px;white-space:normal}.grid thead{display:none}.grid td{display:block;width:auto;border:0;padding:4px 0}.grid tr{display:block;border-bottom:1px solid var(--line);padding:8px 0}}
@media print{*{-webkit-print-color-adjust:exact;print-color-adjust:exact}header{padding:24px}li,tr,.verdict{break-inside:avoid}h2,h3{break-after:avoid}}
"""


def build(data: object) -> str:
    data = record(data, "отчёт")
    unknown = set(data) - KNOWN
    if unknown:
        raise DataError(f"неизвестные поля: {sorted(unknown)}")
    title = text(data.get("title"), "title")
    accent = str(data.get("accent") or "#191919")
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", accent):
        raise DataError("accent: цвет вида #1a2b3c")
    verdict = record(data.get("verdict"), "verdict")
    if verdict.get("status") not in VERDICTS:
        raise DataError("verdict.status: go, fix или stop")
    icon, label, css = VERDICTS[verdict["status"]]
    audience = record(data.get("audience"), "audience")
    asked, answered = whole(audience.get("asked"), "audience.asked"), whole(audience.get("answered"), "audience.answered")
    if answered > asked or not asked:
        raise DataError("audience: answered не больше asked, asked больше 0")
    facts = [("ИИ-людей спросили", asked), ("Ответили", answered)]
    if audience.get("rounds") is not None:
        facts.append(("Раундов", whole(audience["rounds"], "audience.rounds")))
    facts_html = "".join(f"<div><dt>{name}</dt><dd>{value}</dd></div>" for name, value in facts)
    sub = " · ".join(text(data[key], key) for key in ("client", "date") if data.get(key))
    charts = "".join(chart(item, f"charts[{i}]") for i, item in enumerate(rows(data, "charts")))
    author = f"<p>Подготовлено: {text(data['prepared_by'], 'prepared_by')}</p>" if data.get("prepared_by") else ""
    body = "".join((
        f'<div class="verdict {css}"><i aria-hidden="true">{icon}</i><div><b>{label}</b><p>{text(verdict.get("text"), "verdict.text")}</p></div></div>',
        section("Задача", f"<p>{text(data.get('task'), 'task')}</p>"),
        section("Кого спрашивали", f"<p>{text(audience.get('description'), 'audience.description')}</p><dl class=\"facts\">{facts_html}</dl>"),
        section("Позиции", stance_bar(data)),
        section("Цифры", charts),
        section("Главные выводы", bullets(data, "findings", "ol")),
        section("Что сработало", quotes(data, "liked")),
        section("Что смутило", quotes(data, "confused")),
        section("Возражения", objections(data)),
        section("Рекомендации", bullets(data, "recommendations", "ol")),
        section("Что проверить дальше", bullets(data, "next_checks")),
    ))
    return (
        '<!DOCTYPE html>\n<html lang="ru"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{title}</title><style>:root{{--accent:{accent};--on:{ink_for(accent)}}}{CSS}</style></head><body>"
        f"<header><div>{f'<p>{sub}</p>' if sub else ''}<h1>{title}</h1></div></header>"
        f"<main>{body}<footer>{author}<p>{DISCLAIMER}</p></footer></main></body></html>\n"
    )


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("Использование: python3 build_report.py report.json report.html", file=sys.stderr)
        return 2
    try:
        html = build(json.loads(Path(argv[0]).read_text(encoding="utf-8")))
    except (OSError, json.JSONDecodeError, DataError) as exc:
        print(f"Отчёт не собран: {exc}", file=sys.stderr)
        return 1
    Path(argv[1]).write_text(html, encoding="utf-8")
    print(f"Готово: {argv[1]}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
