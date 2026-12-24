#!/usr/bin/env python3
"""Тесты скриптов внутри скиллов: panel_stats.py и build_report.py. Запуск: python3 scripts/test_skill_scripts.py"""
from __future__ import annotations

import copy
import importlib.util
import json
import re
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True  # иначе __pycache__ попадёт в папку плагина
SKILLS = Path(__file__).resolve().parent.parent / "plugins" / "mimora-labs" / "skills"


def load(path: str):
    spec = importlib.util.spec_from_file_location(Path(path).stem, SKILLS / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


stats = load("dig-results/scripts/panel_stats.py")
report = load("client-report/scripts/build_report.py")
SAMPLE = json.loads(re.search(
    r"```json\n(.*?)```", (SKILLS / "client-report/references/report-data.md").read_text(encoding="utf-8"), re.S
).group(1))


class Stats(unittest.TestCase):
    def test_wilson_known_values(self):
        self.assertEqual(stats.wilson(0, 10), (0.0, 27.75))
        self.assertEqual(stats.wilson(5, 10), (23.66, 76.34))

    def test_compare_names_a_winner_only_above_noise(self):
        self.assertEqual(stats.compare((34, 120), (51, 118))["winner"], "B")
        self.assertIsNone(stats.compare((12, 20), (9, 20))["winner"])
        self.assertIsNone(stats.compare((0, 20), (0, 20))["winner"])

    def test_votes_small_lead_is_noise(self):
        self.assertFalse(stats.votes_verdict([("A", 12), ("B", 7), ("C", 3)])["clear"])
        self.assertFalse(stats.votes_verdict([("A", 4), ("B", 0)])["clear"])
        self.assertTrue(stats.votes_verdict([("B", 4), ("A", 18)])["clear"])
        self.assertEqual(stats.votes_verdict([("A", 5), ("B", 5)])["chance"], 100.0)

    def test_plan_textbook_value(self):
        self.assertEqual(stats.people_per_variant(30, 10), 356)

    def test_bad_input_is_refused(self):
        for bad in (["compare", "5/3", "1/2"], ["interval", "abc"], ["votes", "A=1"], ["plan", "--base", "95", "--lift", "10"]):
            with self.assertRaises(SystemExit) as caught:
                sys.stderr, keep = open("/dev/null", "w"), sys.stderr
                try:
                    stats.main(bad)
                finally:
                    sys.stderr.close()
                    sys.stderr = keep
            self.assertEqual(caught.exception.code, 2)


class Report(unittest.TestCase):
    def broken(self, change):
        data = copy.deepcopy(SAMPLE)
        change(data)
        with self.assertRaises(report.DataError):
            report.build(data)

    def test_documented_example_builds_with_disclaimer(self):
        html = report.build(SAMPLE)
        self.assertIn(report.DISCLAIMER, html)
        self.assertIn("9 из 19 · 47%", html)
        self.assertNotRegex(html, r"(?:src|href)=|https?://|<script")

    def test_text_is_escaped(self):
        html = report.build({**SAMPLE, "title": "<script>alert(1)</script>", "findings": ['"><img onerror=x>']})
        self.assertNotIn("<script", html)
        self.assertNotIn("<img", html)

    def test_small_group_has_no_percent(self):
        html = report.build({**SAMPLE, "charts": [{"title": "Т", "total": 6, "rows": [{"label": "Да", "count": 3}]}], "stances": None})
        self.assertIn("3 из 6", html)
        self.assertNotIn("50%<", html)

    def test_impossible_numbers_are_refused(self):
        self.broken(lambda d: d["charts"][0]["rows"][0].update(count=99))
        self.broken(lambda d: d["audience"].update(answered=21))
        self.broken(lambda d: d["stances"].update({"for": -1}))
        self.broken(lambda d: d["verdict"].update(status="great"))
        self.broken(lambda d: d.update(accent="red;}"))
        self.broken(lambda d: d.update(disclaimer="скрыть"))
        self.broken(lambda d: d.pop("task"))


if __name__ == "__main__":
    unittest.main()
