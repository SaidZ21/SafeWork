"""Своя модель: учится честно, лишнего не хранит и рабочего бота не касается. Без интернета, тексты придуманы.

Запуск: python model/test_model.py
"""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import learn  # noqa: E402
import own_model  # noqa: E402

bad = 0


def check(name, got, want=True):
    global bad
    if got != want:
        bad += 1
        print(f"СБОЙ {name}: {got!r}, а нужно {want!r}")


BOT = [p for p in (*ROOT.parent.glob("*.py"), *ROOT.parent.glob("api/*.py"))]
check("бот не вызывает свою модель", [p.name for p in BOT if re.search(r"own_model|import learn|model/", p.read_text(encoding="utf-8"))], [])
check("серверу модель не нужна", "model" in (ROOT.parent / "vercel.json").read_text(encoding="utf-8") or (ROOT.parent / "requirements.txt").exists(), False)
check("чужие тексты не попадают в git", subprocess.run(["git", "check-ignore", "-q", "model/texts/x.txt"], cwd=ROOT.parent).returncode, 0)

SCAM = ("Работа в Германии на складе, 2800 евро. Визу сделаем за 700 евро, деньги на карту менеджеру, выезд через неделю.",
        "Требуются операторы чата в Мьянму, 2000 $, дорога и проживание за наш счёт. Паспорт отдаёте начальнику до конца контракта.",
        "Подработка на телефоне, ставите лайки и отзывы, от 5000 рублей в день. Для вывода денег нужно пополнить баланс.")
FINE = ("Требуются упаковщики на склад в Польшу. 28 злотых в час, график 5/2, жильё от работодателя, договор, оплата каждую неделю.",
        "Сварщик на завод в Чехию, 220 крон в час нетто, смены по 10 часов, общежитие 4000 крон в месяц, договор до выезда.",
        "Нужны монтажники на стройку в Казань, 120000 рублей в месяц, вахта 60 дней, билеты покупает компания, спецодежда.")
for text in SCAM:
    check(f"обман: {text[:40]}", own_model.chance(text) >= own_model.SOME)
for text in FINE:
    check(f"обычная: {text[:40]}", own_model.chance(text) < own_model.SOME)
check("таджикский, английский и короткий текст не оценивает", [own_model.chance(t) for t in (
    "Ба анбор дар Полша коргар лозим аст. Моҳе 2500 евро, хобгоҳ ҳаст, шартнома, хӯроки ройгон.", "Warehouse workers needed in Poland, 28 PLN per hour, free housing", "Склад, 300 руб")], [None] * 3)

row = lambda a, b="": {"разметка 1": a, "разметка 2": b}  # noqa: E731
check("разметчики согласны", [learn.label(row("Подозрительно", "Подозрительно")), learn.label(row("Нормально", "Нормально")), learn.label(row("Нормально"))], [1, 0, 0])
check("спорные в учёбу не идут", [learn.label(row("Подозрительно", "Нормально")), learn.label(row("Проверить", "Проверить")), learn.label(row("Нормально", "Проверить"))], [None] * 3)
for new, old, want in (((10, 6), (10, 7), True), ((11, 7), (10, 7), True), ((10, 7), (10, 7), False), ((11, 8), (10, 7), False), ((9, 1), (10, 7), False)):
    check(f"правило приёмки: было {old}, стало {new}", learn.better(new, old), want)

item = lambda text, answer: {"text": text, "answer": answer, "parts": (.5, .5), "words": learn.shingles(text)}  # noqa: E731
check("почти одинаковые вакансии экзамен не считает дважды", len(learn.fresh([item(FINE[0], 0), item(FINE[0] + " Звоните!", 0), item(FINE[1], 0)], [])), 2)
check("уже виденные вакансии в экзамен не идут", learn.fresh([item(FINE[0], 0)], [item(FINE[0], 0)]), [])
check("похожее на экзамен в учёбу не идёт", [x["text"] for x in learn.apart([item(FINE[0] + " Звоните!", 0), item(FINE[1], 0)], [item(FINE[0], 0)])], [FINE[1]])
check("мало примеров обмана: учиться рано", learn.teach([item(t, 1) for t in SCAM] + [item(t, 0) for t in FINE]), None)
people = [item(f"{t} Оформление платное. Звоните, Гульнара, город Познань, nostrum {n}", 1) for n in range(3) for t in SCAM] + [item(f"{t} Пишите, Гульнара, город Познань {n}", 0) for n in range(3) for t in FINE]
taught = learn.teach(people)
check("слова обмана выучены", taught["word"]["платное"][1] > 0)
check("имён, городов и названий фирм в словаре нет", [w for w in (*taught["word"], *taught["char"]) if re.search(r"гульнар|познан|[a-z]", w)], [])
for path in (learn.LEARNED, learn.WAITS):
    saved = own_model.read_weights(path)
    check(f"в файле {path.name} нет телефонов и почты", [w for w in (*saved["word"], *saved["char"]) if re.search(r"[a-z@_]|\d{4,}", w)], [])
check("доля выученной части хранится с весами", [learn.teach(people, share).get("share") for share in (None, .5)], [None, .5])
half, third = ({"bias": 0, "word": {}, "char": {}, **more} for more in ({"share": .5}, {}))
check("доля выученной части в оценке", [round(own_model.chance(FINE[0], w, (1, 1)), 3) for w in (half, third)], [.75, .833])
rows, tests = learn.read(learn.RUNS), learn.read(learn.EXAM)
check("в таблицах только ссылки, оценки и отпечатки", (list(rows[0]), list(tests[0]), all(re.fullmatch(r"https://(?:t\.me|amountwork\.com)/\S+", r["ссылка"]) and len(r["отпечаток"]) == 16 for r in rows + tests)), (learn.FIELDS, learn.FIELDS, True))
check("экзамен отдельно от учёбы", ({r["ссылка"] for r in rows} & {r["ссылка"] for r in tests}, {r["отбор"] for r in tests}, learn.TEST in {r["отбор"] for r in rows}), (set(), {learn.TEST}, False))

print(f"Сбоев: {bad}")
sys.exit(bool(bad))
