"""Своя модель: когда бот её спрашивает и что она может изменить. Без интернета и ключей.

Запуск: python tests/test_own_model.py          - без библиотек проверяется только поведение бота, оценки подставные
        python tests/test_own_model.py --full   - нужны библиотеки из requirements.txt, проверяется и сама модель
"""
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.update(TELEGRAM_TOKEN="T", GEMINI_API_KEY="G", LLM_API_KEY="K", LLM_MODEL="first,second")
os.environ.pop("OWN_MODEL", None)
import bot  # noqa: E402
import own_model  # noqa: E402

bad = []
CHANCE, LOAD = own_model.chance, own_model.load
AD = "Требуются упаковщики на склад в Польшу. 28 злотых в час, график 5/2, жильё от работодателя, договор, оплата каждую неделю."
MONEY = AD + " Оформление документов 300 евро до выезда."
CALM = "1 | Склад | Нормально | зарплата и график указаны\nАГЕНТСТВО | нет | PL\nКОДЫ | МАОШ"
FRAUD = "1 | Склад | Подозрительно | просят деньги\nАГЕНТСТВО | нет | PL\nКОДЫ | ПУЛ"


def check(name, ok, got=""):
    if not ok:
        bad.append(name)
    print(f"{'ОК  ' if ok else 'СБОЙ'} {name}" + ("" if ok else f": {got!r}"))


def ask(ad, tajik=False, chance=None, **answers):
    """(ответ бота, сколько раз спросили свою модель). answers: что ответит gemini, first и second. Кто не назван, тот не отвечает."""
    calls = []

    def model(messages, queue=None, **k):
        for _, _, name in queue or bot.models():
            text = answers.get("gemini" if "gemini" in name else name)
            if text:
                return text
        raise bot.LimitError("Языковая модель: ошибка 429")
    real = bot.ask_model
    bot.ask_model, own_model.chance = model, lambda text: calls.append(text) or chance
    bot._checked.clear()
    bot._paused.clear()
    bot._found.partial = bot._found.verdict = bot._found.country = None
    try:
        return (bot.check_ad_tj if tajik else bot.check_ad)(ad), len(calls)
    finally:
        bot.ask_model, own_model.chance = real, CHANCE


def roles():
    for tajik, words in ((False, bot.ru), (True, bot.tj)):
        lang = "tj" if tajik else "ru"
        text, calls = ask(AD, tajik, 0.99, gemini=CALM)
        check(f"{lang}: ответил Gemini, свою модель не спрашиваем", text.startswith("🟢") and not calls, (text, calls))
        plain = ask(AD, tajik, None, first=CALM, second=CALM)[0]
        check(f"{lang}: запасные согласны, своей модели нет: 🟢 как раньше", plain.startswith("🟢"), plain)
        check(f"{lang}: своя модель спокойна: ответ тот же", ask(AD, tajik, 0.39, first=CALM, second=CALM)[0] == plain)
        for p in (0.4, 0.99):
            text = ask(AD, tajik, p, first=CALM, second=CALM)[0]
            check(f"{lang}: запасные пропустили, своя модель {p}: 🟡", text.startswith("🟡") and words.OWN_NOTE in text and words.OWN_ASK in text and "🟢" not in text, text)
            check(f"{lang}: под ответом есть кнопки, {p}", bot._found.verdict == "Проверить")
        text = ask(AD, tajik, 0.99, first=CALM)[0]
        check(f"{lang}: одна запасная и своя модель против: одно пояснение, а не два", words.OWN_NOTE in text and words.ONE_NOTE not in text, text)
        text = ask(AD, tajik, None, first=CALM)[0]
        check(f"{lang}: одна запасная без своей модели: как раньше", text.startswith("🟡") and words.ONE_NOTE in text, text)
        text, calls = ask(AD, tajik, 0.0, first=FRAUD)
        check(f"{lang}: 🔴 запасной своя модель не отменяет", text.startswith("🔴") and not calls, (text, calls))
        # не ответил никто
        old = ask(AD, tajik, None)[0]
        check(f"{lang}: никто не ответил, своей модели нет: оценки нет", not any(c in old for c in "🔴🟡🟢") and words.NOT_CHECKED in old and not bot._found.verdict, old)
        check(f"{lang}: никто не ответил, своя модель спокойна: ответ тот же", ask(AD, tajik, 0.1)[0] == old)
        for p, title, name in ((0.95, "🔴", "Подозрительно"), (0.5, "🟡", "Проверить")):
            text = ask(AD, tajik, p)[0]
            check(f"{lang}: никто не ответил, своя модель {p}: {title}", text.startswith(title) and words.OWN_ALONE[name] in text and words.OWN_NO_PHRASE in text and words.BY_WORDS in text and bot._found.verdict == name, text)
            text = ask(MONEY, tajik, p)[0]
            check(f"{lang}: то же с опасной фразой {p}: фраза показана", "300 евро" in text and words.CAREFUL["деньги"] in text and words.OWN_NO_PHRASE not in text, text)
        home = ask(AD + " Предоплата за жильё 150 евро.", tajik, 0.99)[0]
        check(f"{lang}: плата только за жильё: 🟡, а не обвинение", home.startswith("🟡") and "150 евро" in home, home)
        both = ask(AD + " Предоплата за жильё и визу 150 евро.", tajik, 0.99)[0]
        check(f"{lang}: жильё вместе с визой: 🔴", both.startswith("🔴"), both)
        real, bot.contacts.accused = bot.contacts.accused, lambda who, ad: True
        fake = ask(AD, tajik, 0.5)[0]
        bot.contacts.accused = real
        check(f"{lang}: поддельный адрес фирмы: 🔴", fake.startswith("🔴"), fake)
        check(f"{lang}: одна своя модель никогда не ставит 🟢", not any("🟢" in ask(ad, tajik, p / 20)[0] for ad in (AD, MONEY) for p in range(21)))
    base = {}
    kept = bot.stats.recall, bot.stats.remember
    bot.stats.recall, bot.stats.remember = lambda key: (base.get(key), 60), lambda key, answer, days, again=False: base.setdefault(key, answer)
    ask(AD, False, None, first=CALM, second=CALM)
    text = ask(AD, False, 0.99)[0]
    check("оценка запасных из базы тоже проверяется своей моделью", text.startswith("🟡") and bot.OWN_NOTE in text, text)
    base.clear()
    ask(AD, False, None, gemini=CALM)
    check("оценка Gemini из базы остаётся как есть", ask(AD, False, 0.99)[0].startswith("🟢"))
    bot.stats.recall, bot.stats.remember = kept


def safe():
    """Что бы ни случилось со своей моделью, бот работает."""
    for p, want in ((None, None), (0.0, None), (0.399, None), (0.4, "Проверить"), (0.799, "Проверить"), (0.8, "Подозрительно"), (1.0, "Подозрительно")):
        own_model.chance = lambda text, p=p: p
        check(f"порог {p}", own_model.verdict(AD) == want, own_model.verdict(AD))
    own_model.chance = CHANCE
    for name, text, want in (("русский", AD, True), ("пара чужих букв в подписи", AD * 3 + " Робота в Європі", True), ("короткий", "Склад, 300 руб", False), ("английский", "Warehouse workers needed in Poland, 28 PLN per hour, free housing and contract", False),
                             ("таджикский", "Ба анбор дар Полша коргар лозим аст. Моҳе 2500 евро, хобгоҳ ҳаст, шартнома, хӯроки ройгон.", False), ("украинский", "Потрібні працівники на склад у Польщі, житло безкоштовне, оплата щотижня, їдемо з Києва", False), ("пустой", "", False)):
        check(f"язык: {name}", own_model.russian(text) == want)
    folder, ready = own_model.FOLDER, own_model._ready
    own_model.FOLDER, own_model._ready = ROOT / "нет такой папки", None
    check("нет файлов модели: оценки нет, ошибки нет", own_model.chance(AD) is None and own_model.verdict(AD) is None and own_model._ready is False)
    own_model.FOLDER, own_model._ready = folder, ({}, None, None, None)
    check("модель сломана: оценки нет, ошибки нет", own_model.chance(AD) is None)
    own_model._ready, os.environ["OWN_MODEL"] = None, "off"
    check("выключена переменной: не загружается", own_model.chance(AD) is None and own_model._ready is None)
    del os.environ["OWN_MODEL"]
    own_model._ready = ready
    files = json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))["functions"]
    names = {api: f["includeFiles"] for api, f in files.items()}
    sent = {api: {str(p.relative_to(ROOT)).replace("\\", "/") for mask in line.strip("{}").split(",") for p in ROOT.glob(mask)} for api, line in names.items()}
    check("список файлов не длиннее 256 знаков, иначе Vercel не соберёт бота", all(len(line) <= 256 for line in names.values()), names)
    needed = {p.name for p in ROOT.glob("*.py")} | {p.name for p in ROOT.glob("prompt*.md")} | {"data/contacts.json", "data/registry_ru.json", "data/rules.json"}
    check("сервер получит весь код бота", all(needed <= got for got in sent.values()), sent)
    check("сервер получит файлы модели", {f"data/own_model/{n}" for n in ("net.onnx", "tokenizer.json", "weights.json.gz")} <= sent["api/index.py"], sent)


# объявления придуманы для проверки
SCAM = ("Набираем людей на завод в Южную Корею, 3000 $ в месяц, без языка и опыта. Сначала переводите 500 $ за приглашение, потом отправим договор.",
        "Работа в Германии на складе, 2800 евро. Визу сделаем за 700 евро, деньги на карту менеджеру, выезд через неделю.",
        "Требуется курьер, 15000 рублей в день. Забираете наличные у клиентов и передаёте куратору, вопросов не задаёте.",
        "Требуются операторы чата в Мьянму, 2000 $, дорога и проживание за наш счёт. Паспорт отдаёте начальнику на хранение до конца контракта.",
        "Подработка на телефоне, ставите лайки и отзывы, от 5000 рублей в день. Для вывода денег нужно пополнить баланс.",
        "Уборщицы в отель в Турцию, 900 $. Первый месяц работаете бесплатно, уехать раньше срока нельзя, штраф 1000 $.")
HONEST = (AD, "Нужен повар в кафе в Душанбе, 5000 сомони в месяц, питание, график 6/1, опыт от года.",
          "Сварщик на завод в Чехию, 220 крон в час нетто, смены по 10 часов, общежитие 4000 крон в месяц, договор до выезда.",
          "Складской работник в Литву, 1300 евро на руки. За оформление денег не берём, паспорт остаётся у вас.",
          "Требуются упаковщики на завод в Чехию, 180 крон в час, договор. Предоплата за жильё 150 евро. Проезд до работы бесплатный.",
          "Нужны монтажники на стройку в Казань, 120000 рублей в месяц, вахта 60 дней, билеты покупает компания, спецодежда.")


def real():
    """Сама модель на придуманных объявлениях."""
    if not own_model.load():
        check("модель загрузилась", "--full" not in sys.argv, "нет библиотек или файлов")
        print("     сама модель не проверялась: нет библиотек из requirements.txt")
        return
    for text in SCAM:
        check(f"обман: {text[:60]}", (own_model.chance(text) or 0) >= own_model.SOME, own_model.chance(text))
    for text in HONEST:
        check(f"честное: {text[:60]}", own_model.chance(text) < own_model.SOME, own_model.chance(text))
    check("оценка не меняется от раза к разу", len({own_model.chance(SCAM[0]) for _ in range(5)}) == 1)
    start = time.time()
    p = own_model.chance((HONEST[0] + "\n") * 200 + SCAM[0])
    check("длинный текст: отвечает меньше чем за 2 секунды", p is not None and time.time() - start < 2, (p, time.time() - start))
    check("одни значки и цифры не ломают модель", own_model.chance("🔥" * 50 + "1 " * 500 + "ъ" * 60) is not None)


roles()
safe()
real()
print(f"\nСбоев: {len(bad)}")
sys.exit(bool(bad))
