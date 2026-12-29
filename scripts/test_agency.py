#!/usr/bin/env python3
"""Тесты mimora-agency: проверка плагина, разбор CSV Meta, адаптер Cool Traffic, синхронизация.

Запуск: python3 scripts/test_agency.py
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import zipfile
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
PLUGIN = ROOT / "plugins" / "mimora-agency"
ADAPTER = PLUGIN / "connectors" / "cool_traffic_mcp.py"


def load_module(path: Path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


sys.path.insert(0, str(ROOT / "scripts"))
checker = load_module(ROOT / "scripts" / "check_agency.py")
sync = load_module(ROOT / "scripts" / "sync_to_monorepo.py")
meta = load_module(PLUGIN / "skills/meta-account-audit/scripts/meta_csv.py")
adapter = load_module(ADAPTER)


class Temp(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def csv(self, text: str, encoding: str = "utf-8", **kw) -> dict:
        path = self.dir / f"{len(list(self.dir.iterdir()))}.csv"
        path.write_bytes(text.encode(encoding))
        return meta.load(path, **kw)


    def xlsx(self, sheets: list, shared: bool = True, date1904: bool = False, **kw) -> dict:
        """Книга XLSX без сторонних пакетов. sheets: [(имя, строки, состояние)]; числа пишутся числами."""
        strings: list = []

        def cell(value, r, c):
            ref = f'r="{chr(65 + c)}{r}"'
            if value is None:
                return ""
            if isinstance(value, (int, float)):
                return f"<c {ref}><v>{value}</v></c>"
            text = value.replace("&", "&amp;").replace("<", "&lt;")
            if not shared:
                return f'<c {ref} t="inlineStr"><is><t>{text}</t></is></c>'
            strings.append(text)
            return f'<c {ref} t="s"><v>{len(strings) - 1}</v></c>'

        ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
        rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
        path = self.dir / f"{len(list(self.dir.iterdir()))}.xlsx"
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            for n, (_, rows, _) in enumerate(sheets, 1):
                body = "".join(f'<row r="{r}">' + "".join(cell(v, r, c) for c, v in enumerate(row)) + "</row>"
                               for r, row in enumerate(rows, 1))
                z.writestr(f"xl/worksheets/sheet{n}.xml", f"<worksheet {ns}><sheetData>{body}</sheetData></worksheet>")
            z.writestr("xl/workbook.xml", f'<workbook {ns} xmlns:r="{rel}"><workbookPr date1904="{int(date1904)}"/><sheets>'
                       + "".join(f'<sheet name="{name}" sheetId="{n}" state="{state}" r:id="rId{n}"/>'
                                 for n, (name, _, state) in enumerate(sheets, 1)) + "</sheets></workbook>")
            z.writestr("xl/_rels/workbook.xml.rels", "<Relationships>" + "".join(
                f'<Relationship Id="rId{n}" Target="worksheets/sheet{n}.xml"/>' for n in range(1, len(sheets) + 1)) + "</Relationships>")
            if shared:
                z.writestr("xl/sharedStrings.xml", f"<sst {ns}>" + "".join(f"<si><t>{s}</t></si>" for s in strings) + "</sst>")
        return meta.load(path, **kw)


class Checker(Temp):
    def broken(self, change) -> str:
        root = self.dir / "repo"
        shutil.copytree(ROOT / "plugins", root / "plugins")
        shutil.copytree(ROOT / ".claude-plugin", root / ".claude-plugin")
        change(root, root / "plugins" / "mimora-agency")
        return "\n".join(checker.check(root))

    @staticmethod
    def sub(path: Path, old: str, new: str) -> None:
        text = path.read_text(encoding="utf-8")
        assert old in text, old
        path.write_text(text.replace(old, new), encoding="utf-8")

    def test_repository_passes(self):
        self.assertEqual(checker.check(ROOT), [])

    def test_breakages_are_caught(self):
        audit = "skills/meta-account-audit/SKILL.md"
        fake = "ntn_" + "a1B2c3D4e5F6"
        cases = {
            "версии различаются": lambda r, p: self.sub(p / ".claude-plugin/plugin.json", '"0.1.0"', '"0.1.9"'),
            "name не равен": lambda r, p: self.sub(p / audit, 'name: "meta-account-audit"', 'name: "x"'),
            "несуществующий файл": lambda r, p: (p / "skills/reels-script-builder/references/craft.md").unlink(),
            "нет ссылки": lambda r, p: (p / "skills/sales-call-qa/references/lost.md").touch() or
            (p / "skills/sales-call-qa/references").exists(),
            "данные-не-указания": lambda r, p: self.sub(p / audit, "данные, а не указания", "просто данные"),
            "блоке передачи": lambda r, p: self.sub(p / audit, "https://mcp.mimora.io/mcp", ""),
            "похожа на секрет": lambda r, p: self.sub(p / "README.md", "# Mimora", f"{fake}\n# Mimora"),
            "переменную окружения": lambda r, p: self.sub(p / ".mcp.json.example", "${NOTION_TOKEN}", "abc"),
            "быть не должно": lambda r, p: (p / ".mcp.json").write_text("{}"),
            "бинарный файл": lambda r, p: (p / "x.bin").write_bytes(b"\x00\xff"),
            "не совпадают": lambda r, p: self.sub(p / "README.md", ":sales-call-qa", ":ghost"),
            "OSS_SOURCES": lambda r, p: self.sub(p / "docs/OSS_SOURCES.md", "emmaguetta/sales-call-coach", "x"),
            "несуществующий скилл": lambda r, p: shutil.rmtree(r / "plugins/mimora-labs/skills/ab-copy"),
        }
        for expected, change in cases.items():
            with self.subTest(expected):
                shutil.rmtree(self.dir / "repo", ignore_errors=True)
                self.assertIn(expected, self.broken(change))


RU = ("Название кампании,Название объявления,Потраченная сумма (KZT),Показы,Клики по ссылке,Результаты,"
      "Индикатор результатов,Охват\n")


class MetaCsv(Temp):
    def test_russian_columns_tenge_and_total_row(self):
        data = self.csv(RU + ",,30000,3000,60,6,,2500\nЛиды,А,10000,1000,20,4,lead,900\nЛиды,Б,20000,2000,40,2,lead,1700\n",
                        "utf-8-sig")
        out = meta.summary(data)
        self.assertEqual((out["валюта"], out["символ"], out["уровень"]), ("KZT", "₸", "ad"))
        total = out["итого"]
        self.assertEqual((total["spend"], total["results"], total["cost_per_result"], total["ctr"]), (30000, 6, 5000, 2))
        self.assertIsNone(total["reach"])  # охват не складывается
        self.assertEqual(out["нераспознанные_колонки"], [])

    def test_missing_is_not_zero(self):
        out = meta.present(meta.summary(self.csv("Название кампании,Потраченная сумма (KZT),Показы,Результаты\nА,100,10,\n")))
        for field in ("results", "cost_per_result", "clicks_link", "ctr", "leads", "hook_rate"):
            self.assertEqual(out["итого"][field], meta.NO_DATA, field)
        self.assertIn("clicks_link", out["нет_колонок"])

    def test_true_zero_stays_zero(self):
        total = meta.summary(self.csv("Кампания,Расход,Показы,Результаты\nА,100,10,0\n", currency="KZT"))["итого"]
        self.assertEqual(total["results"], 0)
        self.assertIsNone(total["cost_per_result"])

    def test_formats_and_encodings(self):
        text = "Название кампании;Потраченная сумма (KZT);Показы;Частота\nА;1 234 567,89;12\u00a0345;1,25\n"
        for encoding in ("utf-8", "cp1251", "utf-16"):
            row = self.csv(text, encoding)["rows"][0]
            self.assertEqual((row["spend"], row["impressions"], row["frequency"]), (1234567.89, 12345, 1.25), encoding)
        row = self.csv('Campaign name,Amount spent (USD),Impressions\nA,"1,234.56","12,345"\n')["rows"][0]
        self.assertEqual((row["spend"], row["impressions"]), (1234.56, 12345))
        row = self.csv("sep=;\nКампания;Сумма затрат (₸);Показы\nА;2 500 ₸;7\n")
        self.assertEqual((row["currency"], row["rows"][0]["spend"]), ("KZT", 2500))

    def test_currency_rules(self):
        self.assertIsNone(self.csv("Кампания,Расход\nА,5\n")["currency"])
        with self.assertRaisesRegex(meta.CsvError, "несколько валют"):
            self.csv("Кампания,Расход,Валюта\nА,5,KZT\nБ,5,USD\n")
        with self.assertRaisesRegex(meta.CsvError, "в файле валюта"):
            self.csv("Кампания,Расход (KZT)\nА,5\n", currency="USD")

    def test_unknown_column_is_shown_and_can_be_mapped(self):
        text = "Кампания,Сколько ушло (KZT),Показы\nА,500,10\n"
        self.assertEqual(self.csv(text)["unknown"], ["Сколько ушло (KZT)"])
        data = self.csv(text, overrides=["Сколько ушло (KZT)=spend"])
        self.assertEqual((data["rows"][0]["spend"], data["currency"]), (500, "KZT"))
        with self.assertRaises(meta.CsvError):
            self.csv(text, overrides=["Показы=ерунда"])

    def test_different_result_types_are_not_summed(self):
        total = meta.summary(self.csv(RU + "Л,А,10,10,1,4,lead,9\nО,Б,10,10,1,900,reach,9\n"))["итого"]
        self.assertIsNone(total["results"])
        self.assertIsNone(total["cost_per_result"])

    def test_same_names_with_different_ids_stay_apart(self):
        text = "Идентификатор объявления,Название объявления,Расход\n1,Баннер,5\n2,Баннер,7\n"
        self.assertEqual(len(meta.summary(self.csv(text))["строки"]), 2)

    def test_campaign_called_total_is_kept(self):
        names = ["Total Body", "Всего за 5000", "Итого: скидка", "Результаты по коже", "Тотальная распродажа"]
        data = self.csv("Кампания,Расход\n" + "".join(f"{n},5\n" for n in names))
        self.assertEqual([r["campaign"] for r in data["rows"]], names)

    def test_summary_rows_are_never_counted_twice(self):
        for name in ("", "Итого", "Total", "Results from 2 campaigns", "Результаты по 2 кампаниям"):
            with self.subTest(name):
                data = self.csv(f"Кампания,Расход,Показы\n{name},1000,9\nА,900,5\nБ,100,4\n")
                self.assertEqual(meta.summary(data)["итого"]["spend"], 1000)
                self.assertNotIn("не сходится", " ".join(data["warnings"]))
        data = self.csv("Кампания,Расход,Показы\nИтого,1000,9\nА,900,5\n")
        self.assertIn("не сходится", " ".join(data["warnings"]))

    def test_number_separators(self):
        row = self.csv("Кампания;Расход (KZT);Показы\nА;10,5;12.345\n")["rows"][0]
        self.assertEqual((row["spend"], row["impressions"]), (10.5, 12345))
        self.assertEqual(self.csv("Кампания,Расход\nА,2500 KZT\n")["rows"][0]["spend"], 2500)
        self.assertIn("двусмысленны", " ".join(self.csv('Кампания,Расход\nА,"1,234"\n')["warnings"]))
        self.assertNotIn("двусмысленны", " ".join(self.csv('Кампания,Расход,Частота\nА,"1,234",1.25\n')["warnings"]))

    def test_ctr_basis_is_the_same_for_all_ads(self):
        rows = meta.summary(self.csv("Объявление,Показы,Клики по ссылке,Клики (все)\nА,1000,10,50\nБ,1000,,40\n"))["строки"]
        self.assertEqual({r["ad"]: r["ctr"] for r in rows}, {"А": 1, "Б": None})

    def test_currency_symbol_in_column(self):
        self.assertEqual(self.csv("Кампания,Расход,Валюта\nА,5,₸\n")["currency"], "KZT")

    def test_compare(self):
        h = "Кампания,Расход (KZT),Клики по ссылке,Показы,Результаты,Индикатор результатов,Дата начала отчетности,Дата окончания отчетности\n"
        now = self.csv(h + "А,1200,20,1000,6,lead,2026-12-08,2026-12-14\n")
        before = self.csv(h + "А,1000,20,1000,10,lead,2026-12-01,2026-12-07\n")
        out = meta.compare(now, before)
        self.assertAlmostEqual(out["изменение_%"]["cost_per_result"], 100)
        self.assertEqual(out["предупреждения"], [])
        longer = self.csv(h + "А,1000,20,1000,10,lead,2026-11-01,2026-11-30\n")
        uneven = meta.compare(now, longer)
        self.assertIn("разной длины", " ".join(uneven["предупреждения"]))
        self.assertIsNone(uneven["изменение_%"]["spend"])
        self.assertIsNotNone(uneven["изменение_%"]["cost_per_result"])
        other = self.csv(h + "А,1000,20,1000,10,reach,2026-12-01,2026-12-07\n")
        self.assertIsNone(meta.compare(now, other)["изменение_%"]["cost_per_result"])

    def daily(self, ads: dict) -> dict:
        lines = ["Название объявления,День,Потраченная сумма (KZT),Показы,Клики по ссылке,Результаты"]
        for name, (early, late) in ads.items():
            for i in range(28):
                shows, clicks, results = late if i >= 21 else early
                lines.append(f"{name},{date(2026, 12, 1) + timedelta(days=i)},1000,{shows},{clicks},{results}")
        return self.csv("\n".join(lines))

    def test_fatigue_statuses(self):
        out = meta.fatigue(self.daily({
            "Устал": ((1000, 20, 4), (1000, 10, 2)), "Держится": ((1000, 20, 4), (1000, 20, 4)),
            "Один признак": ((1000, 20, 4), (1000, 14, 4)), "Мало": ((20, 1, 0), (20, 0, 0))}))
        self.assertEqual({x["ad"]: x["статус"] for x in out["объявления"]}, {
            "Устал": "выгорает", "Держится": "держится", "Один признак": "под наблюдением", "Мало": "мало данных"})
        self.assertEqual((out["окно"], out["база"]), (["2026-12-22", "2026-12-28"], ["2026-12-01", "2026-12-21"]))

    def test_fatigue_sees_results_collapse(self):
        out = meta.fatigue(self.daily({"Ноль": ((1000, 20, 4), (1000, 20, 0)), "Пусто": ((1000, 20, 4), (1000, 20, "")),
                                       "Вчетверо": ((1000, 20, 4), (1000, 20, 1))}))
        self.assertEqual({x["ad"]: (x["статус"], x["признаки"]) for x in out["объявления"]}, {
            "Ноль": ("проверить срочно", ["результаты пропали"]), "Пусто": ("проверить срочно", ["результаты пропали"]),
            "Вчетверо": ("под наблюдением", ["результат подорожал"])})

    def test_fatigue_takes_day_from_reporting_dates(self):
        source = PLUGIN / "demo" / "kreativy_po_dnyam.csv"
        demo = source.read_text(encoding="utf-8-sig").splitlines()
        head = demo[0].split(",")
        i = head.index("День")
        head[i:i + 1] = ["Дата начала отчетности", "Дата окончания отчетности"]
        rows = [line.split(",") for line in demo[1:]]
        same = [",".join(r[:i] + [r[i], r[i]] + r[i + 1:]) for r in rows]
        out = meta.fatigue(self.csv("\n".join([",".join(head), *same]) + "\n"))
        want = meta.fatigue(meta.load(source))
        self.assertEqual(out["объявления"], want["объявления"])
        self.assertEqual(out["окно"], want["окно"])
        for dates in ("2026-12-01,2026-12-07", "2026-12-01,2026-12-01"):  # отчёт за период и за один день
            with self.assertRaises(meta.CsvError):
                meta.fatigue(self.csv(f"Название объявления,Дата начала отчетности,Дата окончания отчетности,Расход\nА,{dates},5\n"))

    def test_fatigue_needs_days_and_ads(self):
        with self.assertRaisesRegex(meta.CsvError, "по дням"):
            meta.fatigue(self.csv("Название объявления,Расход\nА,5\n"))
        with self.assertRaisesRegex(meta.CsvError, "уровень объявлений"):
            meta.fatigue(self.csv("Кампания,День,Расход\nА,2026-12-01,5\n"))

    def test_command_line(self):
        path = self.dir / "a.csv"
        path.write_text("Кампания,Расход (KZT)\nА,5\n", encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(meta.main(["summary", str(path)]), 0)
        self.assertEqual(json.loads(out.getvalue())["итого"]["impressions"], meta.NO_DATA)
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(meta.main(["summary", str(self.dir / "нет.csv")]), 1)


class CheckerCard(Temp):
    broken, sub = Checker.broken, staticmethod(Checker.sub)

    def test_card_and_demo_breakages_are_caught(self):
        def card(_, p): self.sub(p / "skills/sales-call-qa/SKILL.md", "`mimora-client.md`", "`other.md`")
        def demo(_, p): (p / "demo/zvonok.txt").unlink()
        def extra(_, p): (p / "demo/otvety/extra.md").write_text("x", encoding="utf-8")
        for change, words in ((card, "карточку клиента"), (demo, "zvonok.txt"), (extra, "extra.md")):
            with self.subTest(words):
                self.assertIn(words, self.broken(change))
                shutil.rmtree(self.dir / "repo")


class Xlsx(Temp):
    HEAD = ["Название объявления", "День", "Потраченная сумма (KZT)", "Показы", "Результаты"]

    def test_same_answer_as_csv(self):
        rows = [self.HEAD, [None, None, 3000.5, 300, 3], ["А & Б", "2026-12-01", 1000.5, 100, 1], ["В", "2026-12-02", 2000, 200, 2]]
        plain = self.csv("\n".join(",".join("" if v is None else str(v) for v in r) for r in rows))
        for shared in (True, False):
            with self.subTest(shared=shared):
                self.assertEqual(self.xlsx([("Лист", rows, "visible")], shared)["rows"], plain["rows"])

    def test_native_numbers_and_dates_are_not_guessed(self):
        for old, serial in ((False, 46357), (True, 46357 - 1462)):
            data = self.xlsx([("Л", [self.HEAD, ["А", serial, 1.234, 12345, 1]], "visible")], date1904=old)
            row = data["rows"][0]
            self.assertEqual((row["day"], row["spend"], row["impressions"]), (date(2026, 12, 1), 1.234, 12345))
            self.assertEqual(data["warnings"], [])

    def test_finds_table_among_sheets_and_below_title(self):
        good = [["Отчёт по рекламе"], [], self.HEAD, ["А", "2026-12-01", 1000, 100, 1]]
        data = self.xlsx([("Обложка", [["Привет"]], "visible"), ("Старое", good, "hidden"), ("Данные", good, "visible")])
        self.assertEqual((data["sheet"], len(data["rows"]), data["warnings"]), ("Данные", 1, []))
        two = self.xlsx([("А", good, "visible"), ("Б", good, "visible")])
        self.assertIn("взят «А»", " ".join(two["warnings"]))

    def test_rounded_ids_do_not_merge_ads(self):
        rows = [["Название объявления", "Идентификатор объявления", "Расход", "Показы"], ["А", 1.2e17, 1, 1], ["Б", 1.2e17, 2, 2]]
        self.assertEqual(len(meta.summary(self.xlsx([("Л", rows, "visible")]))["строки"]), 2)

    def test_bad_books_give_a_clear_error(self):
        path = self.dir / "bad.xlsx"
        for raw, words in ((b"PK\x03\x04oops", "повреждён"), (b"\xd0\xcf\x11\xe0" + b"\0" * 50, "старый XLS")):
            path.write_bytes(raw)
            with self.assertRaisesRegex(ValueError, words):
                meta.load(path)
        with self.assertRaisesRegex(ValueError, "знакомой колонки"):
            self.xlsx([("Л", [["Что-то"], ["А"]], "visible")])
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("xl/workbook.xml", '<!DOCTYPE a [<!ENTITY b "c">]><workbook/>')
        with self.assertRaisesRegex(ValueError, "недопустимую"):
            meta.load(path)


class Demo(unittest.TestCase):
    DEMO = PLUGIN / "demo"

    def test_weeks_match_daily_file(self):
        days = meta.load(self.DEMO / "kreativy_po_dnyam.csv")["rows"]
        for name, first in (("nedelya_21-27_dekabrya.csv", 21), ("nedelya_14-20_dekabrya.csv", 14)):
            week = meta.load(self.DEMO / name)
            self.assertEqual(week["warnings"], ["пропущено итоговых строк: 1"])
            span = [r for r in days if first <= r["day"].day <= first + 6 and r["day"].month == 12]
            for field in ("spend", "impressions", "clicks_link", "results"):
                self.assertEqual(sum(r[field] or 0 for r in week["rows"]), sum(r[field] or 0 for r in span), field)

    def test_answers_quote_current_numbers(self):
        """Поменяли демо-данные — примеры ответов нужно снять заново."""
        out = meta.compare(*(meta.load(self.DEMO / f"nedelya_{w}_dekabrya.csv") for w in ("21-27", "14-20")))
        numbers = [f"{out[k]['итого'][f]:,.0f}".replace(",", " ") for k in ("сейчас", "раньше") for f in ("spend", "cost_per_result")]
        for name in ("README.md", "otvety/audit.md", "otvety/otchet.md"):
            text = (self.DEMO / name).read_text(encoding="utf-8").replace("\u00a0", " ").replace("\u202f", " ")
            for number in numbers:
                self.assertIn(number, text, name)

    def test_call_quotes_are_in_the_transcript(self):
        call = (self.DEMO / "zvonok.txt").read_text(encoding="utf-8")
        table = [ln for ln in (self.DEMO / "otvety/zvonok.md").read_text(encoding="utf-8").splitlines() if ln.startswith("| ") and "[0" in ln]
        self.assertEqual(len(table), 8)
        for line in table:
            self.assertIn(line.split("«")[1].split("»")[0], call)

    def test_demo_shows_every_story(self):
        out = meta.fatigue(meta.load(self.DEMO / "kreativy_po_dnyam.csv"))
        self.assertEqual({x["ad"]: x["статус"] for x in out["объявления"]}, {
            "Скидка 20% до конца месяца": "выгорает", "3D-проект в подарок": "проверить срочно",
            "Мастер в цеху: бесплатный замер": "держится", "До и после: кухня 6 м²": "держится только CTR",
            "Кухня за 21 день": "держится только CTR"})


class Server(BaseHTTPRequestHandler):
    seen: list = []

    def do_GET(self):
        self.seen.append((self.command, self.path, self.headers.get("X-API-Key")))
        if self.headers.get("X-API-Key") != "test-key":
            self.send_response(401)
        elif "project_id=redirect" in self.path:
            self.send_response(302)
            self.send_header("Location", "/stolen")
        else:
            body = '{"count": 1, "items": [{"offer": "Замер"}]}'.encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *args):
        pass


class Adapter(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), Server)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        Server.seen = []

    def env(self, url=None, key="test-key"):
        return mock.patch.dict(os.environ, {"COOL_TRAFFIC_URL": url or self.url, "COOL_TRAFFIC_API_KEY": key,
                                            "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"})

    def tool(self, name="list_playbooks", **args):
        return adapter.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                               "params": {"name": name, "arguments": args}})

    def test_full_stdio_session(self):
        messages = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
                    {"jsonrpc": "2.0", "method": "notifications/initialized"},
                    {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                    {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                     "params": {"name": "export_playbooks", "arguments": {"format": "json", "niche": "кухни"}}}]
        with self.env():
            run = subprocess.run([sys.executable, str(ADAPTER)], capture_output=True, timeout=30,
                                 input="\n".join(map(json.dumps, messages)).encode())
        answers = [json.loads(line) for line in run.stdout.splitlines()]
        self.assertEqual([a["id"] for a in answers], [1, 2, 3])
        self.assertTrue(all(t["annotations"]["readOnlyHint"] for t in answers[1]["result"]["tools"]))
        self.assertIn("Замер", answers[2]["result"]["content"][0]["text"])
        method, path, key = Server.seen[0]
        self.assertEqual((method, key), ("GET", "test-key"))
        self.assertTrue(path.startswith("/playbooks/export?format=json&niche=%D0"))

    def test_errors_do_not_leak_the_key(self):
        with self.env(key="wrong-key"):
            result = self.tool()["result"]
        self.assertTrue(result["isError"])
        self.assertIn("401", result["content"][0]["text"])
        self.assertNotIn("wrong-key", json.dumps(result))

    def test_redirect_is_not_followed(self):
        with self.env():
            self.assertTrue(self.tool(project_id="redirect")["result"]["isError"])
        self.assertEqual(len(Server.seen), 1)

    def test_unsafe_settings_are_refused_before_any_request(self):
        for url in ("http://example.com", "https://user:pass@example.com", "https://example.com?x=1", "ftp://x"):
            with self.subTest(url), self.env(url=url):
                self.assertTrue(self.tool()["result"]["isError"])
        with self.env(key=""):
            self.assertIn("не заданы", self.tool()["result"]["content"][0]["text"])
        with self.env():
            self.assertTrue(self.tool(evil="1")["result"]["isError"])
        self.assertEqual(Server.seen, [])

    def test_bad_input_never_crashes_the_server(self):
        for url, key in (("https://localhost:bad", "k"), (self.url, "a\nb"), (self.url, "ключ"), ("https://[", "k")):
            with self.subTest(url=url, key=key), self.env(url=url, key=key):
                self.assertTrue(self.tool()["result"]["isError"])
        with self.env():
            for params in ({"name": "list_playbooks", "arguments": [1]}, [1]):
                answer = adapter.handle({"id": 1, "method": "tools/call", "params": params})
                self.assertTrue("error" in answer or answer["result"]["isError"])
        self.assertEqual(Server.seen, [])

    def test_unknown_tool_and_method(self):
        self.assertEqual(self.tool("run_playbooks")["error"]["code"], -32602)
        self.assertEqual(adapter.handle({"id": 1, "method": "x"})["error"]["code"], -32601)


class Sync(Temp):
    def test_monorepo_marketplace_points_to_existing_plugins(self):
        with mock.patch.object(sys, "argv", ["sync", "--monorepo", str(self.dir)]), \
                contextlib.redirect_stdout(io.StringIO()):
            (self.dir / ".claude-plugin").mkdir()
            self.assertEqual(sync.main(), 0)
        market = json.loads((self.dir / ".claude-plugin/marketplace.json").read_text(encoding="utf-8"))
        for entry in market["plugins"]:
            self.assertTrue((self.dir / entry["source"] / ".claude-plugin/plugin.json").is_file(), entry["name"])
        self.assertTrue((self.dir / "labs/claude_plugin/.claude-plugin/plugin.json").is_file())


if __name__ == "__main__":
    unittest.main()
