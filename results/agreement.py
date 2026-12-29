"""Согласие независимой разметки человека с эталоном и между разметчиками.

Разметчик заполняет таблицу слепой разметки (объявления перемешаны, эталона в ней нет)
и сохраняет её как .xlsx или .csv. Колонки: «Ссылка», «Оценка», «Почему (главный признак)».

Запуск:
    python results/agreement.py razmetka_1.xlsx                  # человек против эталона
    python results/agreement.py razmetka_1.xlsx razmetka_2.xlsx  # ещё и два человека между собой
    python results/agreement.py --new results/labels/human_labels_new.csv   # 48 новых объявлений из Telegram

Каппа Коэна — согласие с поправкой на случайные совпадения:
выше 0,8 — очень хорошее, 0,6–0,8 — хорошее, ниже 0,6 — правила стоит уточнить.
"""
import csv
import re
import sys

from evaluate import OK, SUS, load_labels, norm

LABELS = "results/labels/labels.csv"
VACANCIES = "results/labels/vacancies.csv"
LABELS_NEW = "results/labels/labels_new.csv"  # здесь и ссылки, и эталон


def ad_id(url):
    if "t.me/" in (url or ""):
        return url.strip()
    m = re.search(r"(\d{4,})", url or "")
    return m.group(1) if m else (url or "").strip()


def read_table(path):
    if path.lower().endswith(".xlsx"):
        from openpyxl import load_workbook
        ws = load_workbook(path, read_only=True).worksheets[0]
        rows = list(ws.iter_rows(values_only=True))
        head = [str(h or "").strip() for h in rows[0]]
        return [dict(zip(head, ["" if v is None else str(v) for v in r])) for r in rows[1:]]
    with open(path, encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def load_human(path, vacancies=VACANCIES):
    with open(vacancies, encoding="utf-8-sig") as f:
        number = {ad_id(r["Ссылка"]): int(r["№"]) for r in csv.DictReader(f)}
    out = {}
    for r in read_table(path):
        lab = norm(r.get("Оценка"))
        n = number.get(ad_id(r.get("Ссылка")))
        if n and lab in (SUS, OK):
            out[n] = (lab, (r.get("Почему (главный признак)") or "").strip())
    return out


def kappa(a, b, keys):
    n = len(keys)
    if not n:
        return float("nan")
    po = sum(a[k] == b[k] for k in keys) / n
    pe = sum((sum(a[k] == c for k in keys) / n) * (sum(b[k] == c for k in keys) / n) for c in (SUS, OK))
    return (po - pe) / (1 - pe) if pe < 1 else 1.0


def compare(name_a, a, name_b, b, reasons=None):
    keys = sorted(set(a) & set(b))
    same = sum(a[k] == b[k] for k in keys)
    print(f"{name_a} и {name_b}: совпало {same} из {len(keys)} ({same / len(keys):.0%}), "
          f"каппа Коэна {kappa(a, b, keys):.2f}")
    for k in keys:
        if a[k] != b[k]:
            why = f" — {reasons[k]}" if reasons and reasons.get(k) else ""
            print(f"  №{k}: {name_a} — {a[k]}, {name_b} — {b[k]}{why}")
    print()


def main(paths, new=False):
    ref = load_labels(LABELS_NEW if new else LABELS)
    humans = []
    for i, p in enumerate(paths, 1):
        h = load_human(p, LABELS_NEW if new else VACANCIES)
        print(f"Разметчик {i} ({p}): размечено {len(h)} из {len(ref)}")
        humans.append(h)
    print()
    for i, h in enumerate(humans, 1):
        compare("эталон", ref, f"разметчик {i}", {k: v[0] for k, v in h.items()},
                {k: v[1] for k, v in h.items()})
    if len(humans) == 2:
        compare("разметчик 1", {k: v[0] for k, v in humans[0].items()},
                "разметчик 2", {k: v[0] for k, v in humans[1].items()})


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--new"]
    if not 1 <= len(args) <= 2:
        sys.exit(__doc__)
    main(args, "--new" in sys.argv)
