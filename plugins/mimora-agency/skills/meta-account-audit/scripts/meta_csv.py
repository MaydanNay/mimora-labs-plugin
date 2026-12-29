#!/usr/bin/env python3
"""Разбор выгрузки Meta Ads Manager, CSV или XLSX (русские и английские заголовки). Только стандартная библиотека, без сети.

  python3 meta_csv.py summary выгрузка.xlsx
  python3 meta_csv.py fatigue выгрузка_по_дням.csv
  python3 meta_csv.py compare эта_неделя.csv прошлая_неделя.csv

Общие параметры:
  --currency KZT                       если валюты нет в файле
  --map "Заголовок в файле=spend"      если колонка не распозналась (можно несколько раз)

Правило: нет колонки или значения — «нет данных», а не ноль. Файл только читается.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

sys.dont_write_bytecode = True  # не оставлять __pycache__ в папке плагина
sys.path.insert(0, str(Path(__file__).resolve().parent))
from xlsx_table import Num, XlsxError, read_xlsx  # noqa: E402

NO_DATA = "нет данных"
SYMBOLS = {"KZT": "₸", "RUB": "₽", "USD": "$", "EUR": "€", "UZS": "сум", "KGS": "сом"}
SYMBOL_TO_CODE = {"₸": "KZT", "₽": "RUB", "$": "USD", "€": "EUR"}

# Поле -> варианты заголовков после normalize_header(). Ads Manager меняет формулировки между версиями,
# поэтому нераспознанные колонки всегда показываются, а недостающие можно задать через --map.
ALIASES = {
    "campaign": ["название кампании", "кампания", "campaign name", "campaign"],
    "adset": ["название группы объявлений", "группа объявлений", "ad set name", "ad set"],
    "ad": ["название объявления", "объявление", "объявления", "ad name", "ad"],
    "ad_id": ["идентификатор объявления", "id объявления", "ad id"],
    "day": ["день", "дата", "day", "date"],
    "date_from": ["дата начала отчетности", "начало отчетности", "начало отчетного периода", "reporting starts"],
    "date_to": ["дата окончания отчетности", "окончание отчетности", "конец отчетного периода", "reporting ends"],
    "currency": ["валюта", "currency"],
    "spend": ["потраченная сумма", "сумма затрат", "затраты", "расход", "amount spent", "spend"],
    "impressions": ["показы", "impressions"],
    "reach": ["охват", "reach"],
    "frequency": ["частота", "frequency"],
    "clicks_link": ["клики по ссылке", "клики по ссылкам", "link clicks"],
    "clicks_all": ["клики (все)", "клики", "clicks (all)", "clicks"],
    "results": ["результаты", "результат", "results"],
    "result_type": ["индикатор результатов", "индикатор результата", "показатель результата", "тип результата",
                    "result indicator", "result type"],
    "leads": ["лиды", "leads"],
    "video_3s": ["воспроизведения видео в течение 3 секунд", "3-секундные воспроизведения видео",
                 "просмотры видео в течение 3 секунд", "3-секундные просмотры видео", "3-second video plays"],
    "thruplays": ["thruplay", "thruplays"],
}
LOOKUP = {alias: field for field, names in ALIASES.items() for alias in names}
NUMERIC = ("spend", "impressions", "reach", "frequency", "clicks_link", "clicks_all", "results", "leads",
           "video_3s", "thruplays")
SUMMED = ("spend", "impressions", "clicks_link", "clicks_all", "results", "leads", "video_3s", "thruplays")
NAMES = ("ad_id", "ad", "adset", "campaign")
# Итоговая строка: пустые названия, одно слово «Итого» или «Результаты по 5 кампаниям» / «Results from 5 campaigns».
# Кампания «Total Body» или «Всего за 5000» — обычная строка, её терять нельзя.
TOTAL_RE = re.compile(r"(итого|всего|total|(результаты (по|из|для)|results from) \d+ .+)[.:]?", re.I)
BLANK = {"", "-", "–", "—", "n/a", "н/д"}

# Рабочие пороги для «присмотреться», а не нормы Meta.
WINDOW_DAYS, BASE_DAYS = 7, 21
MIN_IMPRESSIONS, MIN_RESULTS = 1000, 10
VANISHED_FROM = 5  # ноль при пяти ожидаемых случаен реже чем в 1% случаев
CTR_DROP, COST_RISE, HOOK_DROP = 20.0, 25.0, 20.0


class CsvError(ValueError):
    pass


def decode(raw: bytes) -> str:
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")
    for enc in ("utf-8-sig", "cp1251"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    raise CsvError("не удалось определить кодировку: сохраните файл как XLSX или CSV UTF-8")


def normalize_header(text: str) -> tuple[str, str | None]:
    """«Потраченная сумма (KZT)» -> («потраченная сумма», «KZT»)."""
    t = re.sub(r"\s+", " ", text.replace("\u00a0", " ").replace("\u202f", " ")).strip().strip('"')
    currency = None
    m = re.search(r"\s*[(,]?\s*(?:\b([A-Z]{3})\b|([₸₽$€]))\)?$", t)
    if m and (m[2] or m[0].strip().startswith(("(", ","))):
        currency = m[1] or SYMBOL_TO_CODE[m[2]]
        t = t[: m.start()].strip()
    return t.lower().replace("ё", "е"), currency


def clean_number(value: str) -> str:
    return re.sub(r"(?<=\d)[A-Z]{3}$", "", re.sub(r"[\s\u00a0\u202f₸₽$€%']", "", value))


def decimal_comma(values: list[str], delimiter: str) -> bool:
    """Запятая в файле — десятичная? «1,234» неоднозначно, поэтому решает весь файл целиком."""
    nums = [clean_number(v) for v in values]
    if any(re.fullmatch(r"-?\d+,\d+", n) and not re.fullmatch(r"-?[1-9]\d{0,2},\d{3}", n) for n in nums):
        return True
    if any(re.fullmatch(r"-?\d+\.\d+", n) or re.search(r",\d{3}\.\d", n) for n in nums):
        return False
    return delimiter == ";"


def ambiguous(values: list[str]) -> bool:
    """«1,234» есть, а дробных чисел, по которым понятен разделитель, в файле нет."""
    nums = [clean_number(v) for v in values]
    return any(re.fullmatch(r"-?[1-9]\d{0,2}[.,]\d{3}", n) for n in nums) and not any(
        re.search(r"[.,](\d{1,2}|\d{4,})$", n) or re.fullmatch(r"-?0[.,]\d+", n) or ("," in n and "." in n) for n in nums)


def parse_number(value: str, comma: bool) -> float | None:
    """None — пусто; ValueError — не число."""
    if isinstance(value, Num):
        return float(value)
    if value.strip().lower() in BLANK:
        return None
    t = clean_number(value)
    if "," in t and "." in t:
        t = t.replace(".", "").replace(",", ".") if t.rfind(",") > t.rfind(".") else t.replace(",", "")
    elif t.count(",") > 1:
        t = t.replace(",", "")
    elif t.count(".") > 1 or comma and re.fullmatch(r"-?[1-9]\d{0,2}\.\d{3}", t):
        t = t.replace(".", "")
    elif "," in t:
        t = t.replace(",", "." if comma else "")
    if not re.fullmatch(r"-?\d+(\.\d+)?", t):
        raise ValueError(value)
    return float(t)


def parse_day(value: str, old_dates: bool = False) -> date | None:
    if isinstance(value, Num):  # Excel хранит дату числом дней
        days = int(float(value)) + (1462 if old_dates else 0)
        return date(1899, 12, 30) + timedelta(days=days) if 36526 <= days < 73051 else None  # 2000–2099 годы
    for fmt in ("%Y-%m-%d", "%d.%m.%Y"):
        try:
            return datetime.strptime(value.strip()[:10], fmt).date()
        except ValueError:
            continue
    return None


def parse_overrides(pairs: list[str]) -> dict[str, str]:
    out = {}
    for pair in pairs:
        header, sep, field = pair.rpartition("=")
        if not sep or field not in ALIASES:
            raise CsvError(f"--map «{pair}»: нужно «Заголовок=поле», поля: {', '.join(ALIASES)}")
        out[normalize_header(header)[0]] = field
    return out


def read_tables(raw: bytes) -> tuple[list[tuple[str, list[list[str]], str]], bool]:
    """Варианты прочтения файла: [(лист, строки, разделитель)] и признак дат от 1904 года."""
    if raw.startswith(b"PK"):
        sheets, old_dates = read_xlsx(raw)
        return [(name, rows, "") for name, rows in sheets], old_dates
    if raw.startswith(b"\xd0\xcf\x11\xe0"):
        raise CsvError("это старый XLS или файл с паролем: сохраните как XLSX или CSV без пароля")
    text = decode(raw)
    text = re.sub(r"\A\s*sep=.\r?\n", "", text, flags=re.I)
    tables = []
    for d in ",;\t":
        try:
            tables.append(("", list(csv.reader(io.StringIO(text), delimiter=d)), d))
        except csv.Error:  # с чужим разделителем файл может не разобраться
            continue
    if not tables:
        raise CsvError("файл не похож на таблицу CSV")
    return tables, False


def find_header(rows: list[list[str]], custom: dict[str, str]) -> tuple[int, int]:
    """(сколько колонок узнали, номер строки заголовка): перед таблицей бывают строки с названием отчёта."""
    best = (0, 0)
    for i, row in enumerate(rows[:20]):
        fields = {custom.get(n) or LOOKUP.get(n) for n in (normalize_header(c)[0] for c in row)} - {None}
        if len(fields) > max(best[0], 1 if i else 0):
            best = (len(fields), i)
    return best


def load(path: str | Path, currency: str | None = None, overrides: list[str] | None = None) -> dict:
    custom = parse_overrides(overrides or [])
    tables, old_dates = read_tables(Path(path).read_bytes())
    options = []
    for name, rows, delimiter in tables:
        rows = [r for r in rows if any(c.strip() for c in r)]
        options.append((find_header(rows, custom), max(map(len, rows), default=0), name, rows, delimiter))
    if not options:
        raise CsvError("в книге нет видимых листов")
    (score, start), _, sheet, table, delimiter = max(options, key=lambda o: (o[0][0], o[1]))
    table = table[start:]
    if len(table) < 2:
        raise CsvError("в файле нет строк с данными")
    if not score:
        raise CsvError("не нашёл ни одной знакомой колонки. Первая строка: " + "; ".join(table[0])[:300])

    mapping: dict[str, str] = {}
    index: dict[str, int] = {}
    unknown, warnings, currencies = [], [], set()
    same = [name for (n, _), _, name, _, _ in options if n == score]
    if sheet and len(same) > 1:
        warnings.append(f"таблица есть на листах: {', '.join(same)}; взят «{sheet}»")
    for i, raw in enumerate(table[0]):
        name, cur = normalize_header(raw)
        field = custom.get(name) or LOOKUP.get(name)
        if field is None:
            unknown.append(raw.strip())
            continue
        if field in index:
            if name in custom:  # явное указание важнее автоматического
                mapping = {h: f for h, f in mapping.items() if f != field}
            else:
                warnings.append(f"колонка «{raw.strip()}» повторяет поле {field}, взята первая")
                continue
        mapping[raw.strip()] = field
        index[field] = i
        if field == "spend" and cur:
            currencies.add(cur)

    body = table[1:]

    def cell(r: list[str], f: str) -> str:
        value = r[index[f]] if f in index and index[f] < len(r) else ""
        return value if isinstance(value, Num) else value.strip()

    numbers = [v for r in body for f in NUMERIC for v in (cell(r, f),) if not isinstance(v, Num)]
    comma = decimal_comma(numbers, delimiter)
    if ambiguous(numbers):
        warnings.append("числа вида «1,234» или «1.234» двусмысленны (тысяча или дробь): сверьте расход с кабинетом")
    has_names = any(f in index for f in NAMES)
    rows, totals, bad = [], [], 0
    for r in body:
        filled = [cell(r, f) for f in NAMES if cell(r, f)]
        if has_names and (not filled or len(filled) == 1 and TOTAL_RE.fullmatch(filled[0])):
            totals.append(cell(r, "spend"))
            continue
        row: dict = {f: cell(r, f) or None for f in (*NAMES, "result_type")}
        for f in ("day", "date_from", "date_to"):
            value = cell(r, f)
            row[f] = parse_day(value, old_dates) if value else None
            bad += bool(value and row[f] is None)
        for f in NUMERIC:
            try:
                row[f] = parse_number(cell(r, f), comma)
            except ValueError:
                row[f] = None
                bad += 1
        if cell(r, "currency"):
            code = cell(r, "currency").upper()
            currencies.add(SYMBOL_TO_CODE.get(code, code))
        rows.append(row)
    if not rows:
        raise CsvError("остались только итоговые строки: выгрузите таблицу с кампаниями или объявлениями")

    if len(currencies) > 1:
        raise CsvError(f"в файле несколько валют ({', '.join(sorted(currencies))}): суммы складывать нельзя, "
                       "разделите выгрузку")
    found = next(iter(currencies), None)
    if currency and found and currency.upper() != found:
        raise CsvError(f"в файле валюта {found}, а указана {currency.upper()}")
    code = found or (currency.upper() if currency else None)
    if code is None:
        warnings.append("валюта не указана: спросите человека, не подставляйте сами")
    if totals:
        warnings.append(f"пропущено итоговых строк: {len(totals)}")
        try:
            declared = parse_number(totals[0], comma) if len(totals) == 1 else None
        except ValueError:
            declared = None
        counted = sum(r["spend"] or 0 for r in rows)
        if declared is not None and abs(declared - counted) > max(1, declared * 0.01):
            warnings.append(f"расход по строкам ({counted:.2f}) не сходится с итогом файла ({declared:.2f}): "
                            "часть строк не выгружена или прочитана неверно, выводы не делать")
    if bad:
        warnings.append(f"не удалось прочитать значений: {bad}, они считаются как «{NO_DATA}»")
    missing = [f for f in ("spend", "impressions", "clicks_link", "results", "result_type", "frequency", "video_3s")
               if f not in index]
    # Основа CTR одна на весь файл, иначе объявления сравнивались бы по разным кликам.
    basis = "clicks_link" if any(r["clicks_link"] is not None for r in rows) else "clicks_all"
    for r in rows:
        r["ctr_field"] = basis
    return {"rows": rows, "currency": code, "sheet": sheet or None, "columns": mapping, "missing": missing, "unknown": unknown,
            "warnings": warnings}


def ratio(a, b, k=1.0):
    return None if a is None or not b else a / b * k


def metrics(rows: list[dict]) -> dict:
    out: dict = {}
    for f in SUMMED:
        values = [r[f] for r in rows if r[f] is not None]
        out[f] = sum(values) if values else None
    # Разные типы результата (лиды и охват) нельзя складывать.
    kinds = {r["result_type"] for r in rows if r["results"] is not None and r["result_type"]}
    if len(kinds) > 1:
        out["results"] = None
    # Охват и частоту нельзя складывать и усреднять: люди в строках пересекаются.
    single = rows[0] if len(rows) == 1 else {}
    out["reach"], out["frequency"] = single.get("reach"), single.get("frequency")
    link = bool(rows) and rows[0]["ctr_field"] == "clicks_link"
    clicks = out["clicks_link"] if link else out["clicks_all"]
    out["ctr"] = ratio(clicks, out["impressions"], 100)
    out["ctr_basis"] = None if clicks is None else ("клики по ссылке" if link else "все клики")
    out["cpc"] = ratio(out["spend"], clicks)
    out["cpm"] = ratio(out["spend"], out["impressions"], 1000)
    out["cost_per_result"] = ratio(out["spend"], out["results"])
    out["cost_per_lead"] = ratio(out["spend"], out["leads"])
    out["hook_rate"] = ratio(out["video_3s"], out["impressions"], 100)
    return out


def level(rows: list[dict]) -> str | None:
    return next((f for f in ("ad", "adset", "campaign") if any(r[f] for r in rows)), None)


def group(rows: list[dict], by: str | None) -> list[tuple[dict, list[dict]]]:
    if by is None:
        return []
    depth = ("campaign", "adset", "ad")[: ("campaign", "adset", "ad").index(by) + 1]
    groups: dict = {}
    for r in rows:
        # Не только ID: Excel округляет длинные ID, и разные объявления получили бы один и тот же.
        key = (r["ad_id"] if by == "ad" else None, *(r[f] for f in depth))
        groups.setdefault(key, []).append(r)
    return [({f: rs[0][f] for f in depth if rs[0][f]}, rs) for rs in groups.values()]


def period(rows: list[dict]) -> tuple[date, date] | None:
    starts = [r["day"] or r["date_from"] for r in rows if r["day"] or r["date_from"]]
    ends = [r["day"] or r["date_to"] for r in rows if r["day"] or r["date_to"]]
    return (min(starts), max(ends)) if starts and ends else None


def head(data: dict) -> dict:
    span = period(data["rows"])
    kinds = sorted({r["result_type"] for r in data["rows"] if r["result_type"]})
    warnings = list(data["warnings"])
    if len(kinds) > 1:
        warnings.append("в файле разные типы результата: общий итог по результатам не считается, смотрите по строкам")
    elif not kinds and any(r["results"] is not None for r in data["rows"]):
        warnings.append("тип результата не указан: уточните, что считается результатом, у всех ли кампаний одна цель")
    return {
        "валюта": data["currency"], "символ": SYMBOLS.get(data["currency"] or "", data["currency"]),
        "период": [d.isoformat() for d in span] if span else None, "строк": len(data["rows"]),
        "типы_результата": kinds or None, "распознанные_колонки": data["columns"],
        "лист": data["sheet"], "нет_колонок": data["missing"], "нераспознанные_колонки": data["unknown"], "предупреждения": warnings,
    }


def summary(data: dict) -> dict:
    by = level(data["rows"])
    items = [{**names, **metrics(rs)} for names, rs in group(data["rows"], by)]
    items.sort(key=lambda x: -(x["spend"] or 0))
    return {**head(data), "уровень": by, "итого": metrics(data["rows"]), "строки": items}


def change(now, before) -> float | None:
    return None if now is None or not before else (now - before) / before * 100


def compare(now: dict, before: dict) -> dict:
    if now["currency"] != before["currency"]:
        raise CsvError(f"разные валюты: {now['currency'] or NO_DATA} и {before['currency'] or NO_DATA}; "
                       "укажите --currency, если она одна")
    a, b = metrics(now["rows"]), metrics(before["rows"])
    warnings, uneven = [], False
    pa, pb = period(now["rows"]), period(before["rows"])
    if not pa or not pb:
        warnings.append("период не виден в файле: сверьте даты с человеком")
    else:
        if (pa[1] - pa[0]) != (pb[1] - pb[0]):
            warnings.append("периоды разной длины: изменение сумм не считается, только относительные показатели")
            uneven = True
        if pa[0] <= pb[1] and pb[0] <= pa[1]:
            warnings.append("периоды пересекаются")
    kinds = [{r["result_type"] for r in d["rows"] if r["result_type"]} for d in (now, before)]
    if kinds[0] != kinds[1]:
        warnings.append("типы результата в файлах отличаются: результаты и их цену не сравнивать")
        for m in (a, b):
            m["results"] = m["cost_per_result"] = None
    if a["ctr_basis"] != b["ctr_basis"]:
        warnings.append("CTR посчитан по разным кликам: CTR и CPC не сравнивать")
        for m in (a, b):
            m["ctr"] = m["cpc"] = None
    return {"сейчас": {**head(now), "итого": a}, "раньше": {**head(before), "итого": b},
            "изменение_%": {k: None if uneven and k in (*SUMMED, "reach", "frequency") else change(a[k], b[k])
                            for k in a if k != "ctr_basis"}, "предупреждения": warnings}


def fatigue(data: dict) -> dict:
    rows = [r for r in data["rows"] if r["day"]]
    if not rows:
        # Разбивка по дням бывает без колонки «День»: дата стоит в начале и окончании отчётности
        dated = [r for r in data["rows"] if r["date_from"] and r["date_to"]]
        if len({r["date_from"] for r in dated}) > 1 and all(r["date_from"] == r["date_to"] for r in dated):
            rows = [{**r, "day": r["date_from"]} for r in dated]
    if not rows:
        raise CsvError("нужна разбивка по дням: в Ads Manager выберите «Разбивка → По времени → День» "
                       "и выгрузите уровень объявлений")
    if level(rows) != "ad":
        raise CsvError("нужен уровень объявлений: в файле нет названий объявлений")
    end = max(r["day"] for r in rows)
    split = end - timedelta(days=WINDOW_DAYS - 1)
    start = split - timedelta(days=BASE_DAYS)
    recent = lambda rs: [r for r in rs if r["day"] >= split]
    base = lambda rs: [r for r in rs if start <= r["day"] < split]

    def signals(rs: list[dict]) -> tuple[dict, list[str], dict, dict]:
        a, b = metrics(recent(rs)), metrics(base(rs))
        # Сколько результатов дал бы этот расход по прежней цене. Без этого обвал до нуля выглядел бы как «мало данных».
        expected = ratio(a["spend"], b["cost_per_result"]) or 0
        got = a["results"] or 0
        enough = (b["results"] or 0) >= MIN_RESULTS and got > 0 and max(got, expected) >= MIN_RESULTS
        vanished = (b["results"] or 0) >= MIN_RESULTS and expected >= VANISHED_FROM and got == 0
        delta = {"ctr": change(a["ctr"], b["ctr"]) if a["ctr_basis"] == b["ctr_basis"] else None,
                 "cost_per_result": change(a["cost_per_result"], b["cost_per_result"]) if enough else None,
                 "hook_rate": change(a["hook_rate"], b["hook_rate"])}
        found = []
        if delta["ctr"] is not None and delta["ctr"] <= -CTR_DROP:
            found.append("CTR упал")
        if delta["cost_per_result"] is not None and delta["cost_per_result"] >= COST_RISE:
            found.append("результат подорожал")
        if vanished:
            found.append("результаты пропали")
        if delta["hook_rate"] is not None and delta["hook_rate"] <= -HOOK_DROP:
            found.append("первые 3 секунды держат хуже")
        return delta, found, a, b

    account, _, _, _ = signals(rows)
    items = []
    for names, rs in group(rows, "ad"):
        delta, found, a, b = signals(rs)
        if min(a["impressions"] or 0, b["impressions"] or 0) < MIN_IMPRESSIONS or \
                all(v is None for v in delta.values()) and not found:
            status, found = "мало данных", []
        elif "результаты пропали" in found:
            status = "проверить срочно"
        else:
            status = "выгорает" if len(found) >= 2 else "под наблюдением" if found else \
                "держится" if delta["cost_per_result"] is not None else "держится только CTR"
        keys = ("spend", "impressions", "ctr", "results", "cost_per_result", "hook_rate")
        items.append({**names, "статус": status, "признаки": found, "изменение_%": delta,
                      "последние": {k: a[k] for k in keys}, "база": {k: b[k] for k in keys}})
    items.sort(key=lambda x: -(x["последние"]["spend"] or 0))
    iso = lambda d: d.isoformat()
    return {**head(data), "окно": [iso(split), iso(end)], "база": [iso(start), iso(split - timedelta(days=1))],
            "пороги": f"CTR −{CTR_DROP:g}%, цена результата +{COST_RISE:g}%, удержание 3 с −{HOOK_DROP:g}%; "
                      f"от {MIN_IMPRESSIONS} показов в каждом окне, для цены от {MIN_RESULTS} результатов в базе и столько же ожидаемых в окне, "
                      f"для пропажи результатов от {VANISHED_FROM} ожидаемых. "
                      "Это рабочие пороги, а не нормы Meta",
            "кабинет_целиком_изменение_%": account, "объявления": items}


def present(value):
    """None -> «нет данных», числа округлить."""
    if value is None:
        return NO_DATA
    if isinstance(value, float):
        return int(value) if value.is_integer() else round(value, 2)
    if isinstance(value, dict):
        return {k: present(v) for k, v in value.items()}
    if isinstance(value, list):
        return [present(v) for v in value]
    return value


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Разбор CSV и XLSX из Meta Ads Manager")
    p.add_argument("command", choices=("summary", "fatigue", "compare"))
    p.add_argument("files", nargs="+")
    p.add_argument("--currency")
    p.add_argument("--map", action="append", default=[], metavar="ЗАГОЛОВОК=ПОЛЕ")
    args = p.parse_args(argv)
    need = 2 if args.command == "compare" else 1
    if len(args.files) != need:
        p.error(f"для {args.command} нужно файлов: {need}")
    try:
        data = [load(f, args.currency, args.map) for f in args.files]
        result = {"summary": summary, "fatigue": fatigue, "compare": compare}[args.command](*data)
    except (CsvError, XlsxError, OSError, csv.Error, UnicodeError) as e:
        print(f"ОШИБКА: {e}", file=sys.stderr)
        return 1
    print(json.dumps(present(result), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
