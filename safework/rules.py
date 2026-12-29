"""Правила по странам из data/rules.json: что закон говорит о том, что написано в объявлении.

У каждого правила есть официальный источник, дата сверки и срок в днях. Когда срок вышел, правило больше не решает,
а только просит сверить источник: неверный совет хуже, чем его отсутствие. Правило может сделать оценку строже, но не мягче.
"""
import json
import re
from datetime import date, timedelta
from pathlib import Path

from . import simple

RULES = json.loads((Path(__file__).resolve().parent.parent / "data" / "rules.json").read_text(encoding="utf-8"))
for r in RULES:
    for key in ("words", "also", "unless"):
        r[key] = re.compile(r[key], re.I) if r.get(key) else None


def fresh(rule, today=None):
    return (today or date.today()) <= date.fromisoformat(rule["checked"]) + timedelta(days=rule["days"])


def find(ad, country, today=None):
    """[(правило, действует ли оно ещё)], не больше двух. Сначала те, что меняют оценку."""
    country = country or simple.country(ad)
    money = dict(simple.signs(ad)).get("деньги")
    found = []
    for r in RULES:
        if r["country"] != country or (r.get("on") == "money" and not money) or (r.get("on") == "fee" and not simple.job_fee(ad)):
            continue
        if any(r[key] and not r[key].search(ad) for key in ("words", "also")) or (r["unless"] and r["unless"].search(ad)):
            continue
        if not any(r["id"].startswith(old["id"]) or old["id"].startswith(r["id"]) for old, _ in found):  # о визе G-1 хватит одного правила
            found.append((r, fresh(r, today)))
    return sorted(found, key=lambda x: (not x[1], x[0]["effect"] != "yellow"))[:2]


def stricter(found):
    return any(ok and r["effect"] == "yellow" for r, ok in found)
