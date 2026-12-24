#!/usr/bin/env python3
"""Разница или шум: простая статистика для результатов Mimora Labs.

Только стандартная библиотека, ничего не отправляет в сеть. Примеры:
  python3 panel_stats.py interval 34/120
  python3 panel_stats.py compare 34/120 51/118
  python3 panel_stats.py votes A=12 B=7 C=3
  python3 panel_stats.py plan --base 30 --lift 10

Считает разброс внутри ИИ-панели. Ошибку «ИИ-люди отличаются от живых» не измеряет.
Формулы interval и compare те же, что у сервера (mcp_server click_sample.py).
"""
from __future__ import annotations

import argparse
import math
import sys

Z95 = 1.96
Z80 = 0.8416
SMALL_GROUP = 10
NOTE = "Это разброс внутри ИИ-панели, а не погрешность для реальных людей."


def fraction(raw: str) -> tuple[int, int]:
    try:
        k, n = (int(part) for part in raw.split("/"))
    except ValueError:
        raise argparse.ArgumentTypeError(f"«{raw}»: нужен вид 34/120 (сколько из скольких)")
    if n <= 0 or not 0 <= k <= n:
        raise argparse.ArgumentTypeError(f"«{raw}»: первое число от 0 до второго, второе больше 0")
    return k, n


def vote(raw: str) -> tuple[str, int]:
    name, sep, count = raw.rpartition("=")
    if not sep or not name or not count.isdigit():
        raise argparse.ArgumentTypeError(f"«{raw}»: нужен вид A=12")
    return name, int(count)


def wilson(k: int, n: int) -> tuple[float, float]:
    """95% интервал Уилсона в процентах."""
    p, z2 = k / n, Z95 * Z95
    denom = 1 + z2 / n
    centre = p + z2 / (2 * n)
    spread = Z95 * math.sqrt((p * (1 - p) + z2 / (4 * n)) / n)
    return round(100 * max(0.0, (centre - spread) / denom), 2), round(100 * min(1.0, (centre + spread) / denom), 2)


def compare(a: tuple[int, int], b: tuple[int, int]) -> dict:
    """Две доли на разных группах людей: разница и порог шума (п.п.)."""
    (ka, na), (kb, nb) = a, b
    pooled = (ka + kb) / (na + nb)
    noise = Z95 * math.sqrt(pooled * (1 - pooled) * (1 / na + 1 / nb))
    gap = ka / na - kb / nb
    clear = noise > 0 and abs(gap) >= noise
    return {
        "gap": round(100 * gap, 1),
        "noise": round(100 * noise, 1),
        "winner": ("A" if gap > 0 else "B") if clear else None,
    }


def votes_verdict(rows: list[tuple[str, int]]) -> dict:
    """Один выбор на человека: отрыв лидера от второго места."""
    ranked = sorted(rows, key=lambda row: -row[1])
    total = sum(count for _, count in rows)
    top, second = ranked[0][1], ranked[1][1]
    m = top + second
    # Точный биномиальный тест лидера против второго: на малых группах приближения врут.
    chance = min(1.0, 2 * sum(math.comb(m, i) for i in range(top, m + 1)) / 2**m)
    return {
        "leader": ranked[0][0], "second": ranked[1][0], "total": total,
        "gap": top - second, "chance": round(100 * chance, 1), "clear": chance < 0.05,
    }


def people_per_variant(base: float, lift: float) -> int:
    """Людей на вариант, чтобы увидеть разницу lift п.п. от base % (95% / мощность 80%)."""
    p1, p2 = base / 100, (base + lift) / 100
    mean = (p1 + p2) / 2
    top = Z95 * math.sqrt(2 * mean * (1 - mean)) + Z80 * math.sqrt(p1 * (1 - p1) + p2 * (1 - p2))
    return math.ceil((top / abs(p2 - p1)) ** 2)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Разница или шум: статистика для результатов Mimora Labs")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("interval", help="интервал для одной доли: 34/120")
    p.add_argument("share", type=fraction)
    p = sub.add_parser("compare", help="две доли на разных людях: 34/120 51/118")
    p.add_argument("a", type=fraction)
    p.add_argument("b", type=fraction)
    p = sub.add_parser("votes", help="выбор одного варианта: A=12 B=7 C=3")
    p.add_argument("rows", type=vote, nargs="+")
    p = sub.add_parser("plan", help="сколько людей нужно на вариант")
    p.add_argument("--base", type=float, required=True, help="ожидаемая доля, %%")
    p.add_argument("--lift", type=float, required=True, help="какую разницу хотим заметить, п.п.")
    args = parser.parse_args(argv)

    if args.cmd == "interval":
        k, n = args.share
        low, high = wilson(k, n)
        print(f"{k} из {n} = {100 * k / n:.1f}% (95% интервал: {low}–{high}%)")
        if n < SMALL_GROUP:
            print(f"Меньше {SMALL_GROUP} человек: называйте людей числом, а не процентом.")
    elif args.cmd == "compare":
        res = compare(args.a, args.b)
        for label, (k, n) in (("A", args.a), ("B", args.b)):
            low, high = wilson(k, n)
            print(f"{label}: {k} из {n} = {100 * k / n:.1f}% ({low}–{high}%)")
        print(f"Разница {abs(res['gap'])} п.п., порог шума ±{res['noise']} п.п.")
        print(f"Лидер: {res['winner']}." if res["winner"] else "Различие в пределах шума, победителя нет.")
        if min(args.a[1], args.b[1]) < 30:
            print("В группе меньше 30 человек: даже явный отрыв считайте гипотезой.")
    elif args.cmd == "votes":
        if len(args.rows) < 2 or sum(count for _, count in args.rows) == 0:
            parser.error("нужно хотя бы два варианта и один голос")
        res = votes_verdict(args.rows)
        for name, count in sorted(args.rows, key=lambda row: -row[1]):
            print(f"{name}: {count} из {res['total']} ({100 * count / res['total']:.0f}%)")
        print(f"Отрыв «{res['leader']}» от «{res['second']}»: {res['gap']} чел.; если варианты равны, такой отрыв случайно выпадает в {res['chance']}% случаев.")
        print(f"Лидер: {res['leader']}." if res["clear"] else "Отрыв в пределах шума: явного победителя нет.")
    else:
        if args.lift == 0 or not 0 < args.base < 100 or not 0 < args.base + args.lift < 100:
            parser.error("base и base+lift должны быть между 0 и 100, lift не равен 0")
        n = people_per_variant(args.base, args.lift)
        print(f"Чтобы заметить разницу {abs(args.lift):g} п.п. от {args.base:g}%, нужно около {n} человек на вариант.")
        print("Сверьте с потолком тарифа в get_limits; если он ниже, ищите причины, а не победителя.")
    print(NOTE)
    return 0


if __name__ == "__main__":
    sys.exit(main())
