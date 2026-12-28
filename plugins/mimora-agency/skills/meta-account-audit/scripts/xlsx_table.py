"""Чтение таблиц из XLSX без сторонних пакетов. Используется в meta_csv.py, отдельно не запускается.

Берутся только сохранённые значения ячеек: формулы не вычисляются, макросы и внешние ссылки игнорируются.
"""
from __future__ import annotations

import io
import posixpath
import re
import zipfile
import zlib
from xml.etree import ElementTree

MAX_PART = 100_000_000  # распакованный размер одной части: защита от архивной бомбы
MAX_COLUMN = 1000
NUMBER = re.compile(r"-?(\d+\.?\d*|\.\d+)([Ee][+-]?\d+)?")


class XlsxError(ValueError):
    pass


class Num(str):
    """Число, записанное в ячейке как число: точка в нём всегда дробная, гадать не нужно."""


def local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def children(node, name: str) -> list:
    return [c for c in node if local(c.tag) == name]


def text_of(node) -> str:
    """Текст строки без фонетических подсказок (rPh)."""
    parts = [t.text or "" for t in children(node, "t")]
    for run in children(node, "r"):
        parts += [t.text or "" for t in children(run, "t")]
    return "".join(parts)


def read_xml(archive: zipfile.ZipFile, name: str):
    try:
        with archive.open(name) as part:
            raw = part.read(MAX_PART + 1)
    except KeyError:
        return None
    if len(raw) > MAX_PART:
        raise XlsxError("файл XLSX слишком большой: выгрузите меньший период")
    if b"<!DOCTYPE" in raw[:2000] or b"<!ENTITY" in raw[:2000]:
        raise XlsxError("файл XLSX содержит недопустимую разметку")
    return ElementTree.fromstring(raw)


def column(ref: str) -> int:
    n = 0
    for ch in re.match(r"[A-Z]*", ref)[0]:
        n = n * 26 + ord(ch) - 64
    return n - 1


def cell_value(cell, shared: list[str]) -> str:
    kind = cell.get("t", "n")
    if kind == "inlineStr":
        return "".join(text_of(node) for node in children(cell, "is"))
    raw = next((v.text or "" for v in children(cell, "v")), "")
    if kind == "s":
        return shared[int(raw)] if raw else ""
    if kind == "d":  # дата в виде 2026-12-01T00:00:00
        return raw.split("T")[0]
    return Num(raw) if kind == "n" and NUMBER.fullmatch(raw) else raw


def read_xlsx(raw: bytes) -> tuple[list[tuple[str, list[list[str]]]], bool]:
    """[(имя листа, строки)], и считает ли книга даты от 1904 года. Скрытые листы не читаются."""
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            book = read_xml(archive, "xl/workbook.xml")
            links = read_xml(archive, "xl/_rels/workbook.xml.rels")
            if book is None or links is None:
                raise XlsxError("это не книга XLSX")
            strings = read_xml(archive, "xl/sharedStrings.xml")
            shared = [] if strings is None else [text_of(si) for si in children(strings, "si")]
            targets = {r.get("Id"): posixpath.normpath(posixpath.join("/xl", r.get("Target", ""))).lstrip("/")
                       for r in links}
            old_dates = any(p.get("date1904") in ("1", "true") for p in children(book, "workbookPr"))
            sheets = []
            for sheet in (s for group in children(book, "sheets") for s in group):
                if sheet.get("state", "visible") != "visible":
                    continue
                rel = next((v for k, v in sheet.attrib.items() if local(k) == "id"), None)
                root = read_xml(archive, targets.get(rel, ""))
                if root is None:
                    continue
                rows = []
                for row in (r for data in children(root, "sheetData") for r in data):
                    values: list[str] = []
                    for cell in children(row, "c"):
                        at = column(cell.get("r", "")) if cell.get("r") else len(values)
                        if not 0 <= at < MAX_COLUMN:
                            raise XlsxError("в таблице слишком много колонок")
                        values += [""] * (at + 1 - len(values))
                        values[at] = cell_value(cell, shared)
                    rows.append(values)
                sheets.append((sheet.get("name", ""), rows))
            return sheets, old_dates
    except XlsxError:
        raise
    except (zipfile.BadZipFile, zlib.error, ElementTree.ParseError, EOFError, IndexError, ValueError,
            NotImplementedError, RuntimeError, OSError) as e:
        raise XlsxError("файл XLSX повреждён или защищён паролем") from e
