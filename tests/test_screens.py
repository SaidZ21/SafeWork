"""Что видит человек: каждый экран, каждая кнопка и каждый ответ на двух языках. Без интернета и ключей.

Telegram и модели подставные. Тест проходит все сочетания и ищет то, чего человек видеть не должен:
служебные слова, пустые места в тексте, обрезанные надписи, кнопки, которые ничего не делают.
Запуск: python tests/test_screens.py
"""
import itertools
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.update(TELEGRAM_TOKEN="T", LLM_API_KEY="K", LLM_MODEL="first,second")
import bot  # noqa: E402
import links  # noqa: E402
import simple  # noqa: E402
import texts_tj as tj  # noqa: E402

bad, count = [], 0
ASK, JUDGE, LOOK, OPEN, READ = bot.ask_model, bot.judge, bot.look_up, bot.open_link, bot.read_photo
# надписи записаны здесь ещё раз словами: если сравнивать с переменными бота, подмену текста не заметить
LABELS = {"ru": ("Правила для ", "👍 Помогло", "👎 Не помогло"),
          "tj": ("Қоидаҳо барои ", "👍 Кӯмак кард", "👎 Кӯмак накард")}
INSIDE = re.compile(r"[{}]|\bNone\b|\*\*|КОДЫ|АГЕНТСТВО|ОБЪЯВЛЕНИЕ|ОБМАНУЛИ|БЕДА|\bСТРАНА\b|</?объявление|БЕЗ ВТОРОЙ| \| |\b(" + "|".join(tj.SIGNS) + r")\b")
AD = {"ru": "Склад в Польше, 2500 евро, жильё, договор", "tj": "Дар Полша анбор, моҳе 5000 злотий, хобгоҳ ҳаст, шартнома"}


def check(name, ok, got=""):
    global count
    count += 1
    if not ok:
        bad.append(name)
        print(f"СБОЙ {name}: {got!r}")


sent, pressed = [], []


def telegram(method, **p):
    if method == "sendMessage":
        sent.append(p)
    elif method != "sendChatAction":
        pressed.append((method, p))
    return []


def clean(name, p):
    """Общие правила для любого сообщения."""
    text = p["text"]
    check(f"{name}: нет служебных слов", not INSIDE.search(text), text)
    check(f"{name}: длина", 0 < len(text.encode("utf-16-le")) // 2 <= 4096, len(text))
    for e in p.get("entities") or []:
        part = text.encode("utf-16-le")[e["offset"] * 2:(e["offset"] + e["length"]) * 2].decode("utf-16-le")
        check(f"{name}: жирным выделена целая строка", part in text.split("\n"), part)
    for row in (p.get("reply_markup") or {}).get("inline_keyboard", []):
        for b in row:
            check(f"{name}: надпись помещается", len(b["text"]) <= 30 // len(row) and not INSIDE.search(b["text"]), b["text"])
            check(f"{name}: метка кнопки", 0 < len(b["callback_data"].encode()) <= 64, b)


_chat = itertools.count(1000)


def say(name, chat=None, **message):
    """Человек пишет боту. Возвращает ответ, если он ровно один."""
    sent.clear()
    chat = chat or next(_chat)
    bot._lang.setdefault(chat, "ru")
    bot.handle({"message_id": 1, "chat": {"id": chat, "type": "private"}, **message})
    check(f"{name}: один ответ", len(sent) == 1, [p["text"][:60] for p in sent])
    for p in sent:
        clean(name, p)
    return sent[-1] if sent else {"text": ""}


def verdicts():
    """Все вердикты, страны и причины: заголовок, совет, кнопки, нажатие каждой кнопки."""
    for lang, verdict, country, code in itertools.product(("ru", "tj"), bot.TITLES, [*bot.COUNTRY_NAMES, "нет"], tj.SIGNS):
        name = f"{lang} {verdict} {country} {code}"
        bot.judge = lambda ad: f"1 | Склад | {verdict} | Кто подпишет договор?; неясно, что платят\nАГЕНТСТВО | нет | {country}\nКОДЫ | {code}"
        p = say(name, text=AD[lang])
        check(f"{name}: заголовок", p["text"].startswith((tj.TITLES if lang == "tj" else bot.TITLES)[verdict]), p["text"][:60])
        rows = p["reply_markup"]["inline_keyboard"]
        rules, up, down = LABELS[lang]
        stop = verdict == "Подозрительно" and code in bot.STOP
        check(f"{name}: совет", ((tj if lang == "tj" else bot).ADVICE_STOP in p["text"]) == stop, p["text"])
        stop = verdict == "Подозрительно" and code in bot.STOP
        check(f"{name}: совет не откликаться", ((tj if lang == "tj" else bot).ADVICE_STOP in p["text"]) == stop, p["text"])
        want = ([rules] if country != "нет" else []) + [up, down]
        got = [b["text"] for r in rows for b in r]
        check(f"{name}: кнопки", len(got) == len(want) and all(w in g for w, g in zip(want, got)), got)
        for b in [b for r in rows for b in r]:
            sent.clear()
            pressed.clear()
            bot.press({"id": "1", "data": b["callback_data"], "message": {"message_id": 1, "chat": {"id": 1, "type": "private"}, "reply_markup": p["reply_markup"]}})
            for x in sent:
                clean(f"{name}, нажатие {b['text']}", x)
            done = bool(sent) if b["callback_data"].startswith("rules") else pressed[-1][0] == "editMessageReplyMarkup"
            check(f"{name}: нажатие {b['text']}", pressed[0][0] == "answerCallbackQuery" and done, pressed)
    bot.judge = JUDGE


def menus():
    """Кнопки внизу экрана и команды отвечают сами, без языковой модели."""
    def no_model(*a, **k):
        raise AssertionError("спросили модель")
    bot.ask_model = no_model
    for lang, start, keys in (("ru", bot.MAIN, [bot.MAIN, bot.COUNTRIES]), ("tj", bot.MAIN_TJ, [bot.MAIN_TJ, bot.COUNTRIES_TJ])):
        failed = (tj.FAILED if lang == "tj" else "Не получилось ответить")
        words = [b["text"] for k in keys for r in k["keyboard"] for b in r if b["text"] not in (bot.BTN_TJ, bot.BTN_RU)]
        for t in [*words, "/start", "/help", "/country", "/agency", *(f"/country {c}" for c in bot.COUNTRY_INFO)]:
            chat = next(_chat)
            bot._lang[chat] = lang
            p = say(f"{lang} кнопка {t}", chat, text=t)
            check(f"{lang} кнопка {t}: ответ готов", failed not in p["text"], p["text"][:80])
        check(f"{lang} приветствие: меню", say(f"{lang} старт", chat, text="/start")["reply_markup"] == start)
    for t, want in ((bot.BTN_TJ, bot.MAIN_TJ), (bot.BTN_RU, bot.MAIN)):
        check(f"смена языка {t}", say(f"смена языка {t}", text=t)["reply_markup"] == want)
    bot.ask_model = ASK


def twins():
    """В русских и таджикских текстах один и тот же набор ответов."""
    for name in ("TITLES", "ADVICE", "LINK_ERRORS", "PHOTO_ERRORS", "COUNTRY_NAMES"):
        check(f"тексты на двух языках: {name}", getattr(bot, name).keys() == getattr(tj, name).keys())
    check("тексты на двух языках: справки", bot.COUNTRY_INFO.keys() == tj.INFO.keys() == bot.FLAGS.keys() == bot.COUNTRY_OF.keys())


def troubles():
    """Сломалась страница, фото, модель или реестр: человек получает понятный ответ на своём языке."""
    def fail(error):
        def f(*a, **k):
            raise error
        return f
    for lang, texts in (("ru", bot), ("tj", tj)):
        chat = next(_chat)
        bot._lang[chat] = lang
        for code, text in texts.LINK_ERRORS.items():
            bot.open_link = fail(links.LinkError(code))
            check(f"{lang} ссылка {code}", say(f"{lang} ссылка {code}", chat, text="https://a.ru/1")["text"] == text)
        for code, text in texts.PHOTO_ERRORS.items():
            bot.read_photo = fail(bot.PhotoError(code))
            check(f"{lang} фото {code}", say(f"{lang} фото {code}", chat, photo=[{"file_id": "1"}])["text"] == text)
        bot.open_link, bot.read_photo = OPEN, READ
        for error in (bot.BotError("ошибка 500"), bot.LimitError("ошибка 429"), KeyError("x"), TypeError("x")):
            bot.ask_model = fail(error)
            p = say(f"{lang} модель {type(error).__name__}", chat, text=AD[lang])
            check(f"{lang} модель {type(error).__name__}: без вердикта", not re.search("[🔴🟡🟢]", p["text"]) and "inline_keyboard" not in p["reply_markup"], p)
        bot.ask_model = ASK
        for c in bot.registry.AUTO:
            bot.judge = lambda ad, c=c: f"1 | С | Нормально | понятно\nАГЕНТСТВО | Olden Job | {c}"
            for found in (bot.DOWN.format(bot.COUNTRY_NAMES[c]), "Реестр:\n- не найдено", "Реестр:\n- OLDEN JOB (№ 1 от 2020-01-01, Gdańsk; работает с иностранцами: да)"):
                bot.look_up = lambda name, countries, separate=False, found=found: [found] if separate else found
                p = say(f"{lang} реестр {c} {found[:20]}", chat, text=AD[lang])
                check(f"{lang} реестр {c}: про агентство сказано", "Olden Job" in p["text"] or "olden job" in p["text"].lower(), p["text"])
        bot.judge, bot.look_up = JUDGE, LOOK


GOOD = "1 | Склад | Подозрительно | просят деньги\nАГЕНТСТВО | нет | PL\nКОДЫ | ПУЛ"


def models():
    """Модель ответила пусто, не по формату или лишнее."""
    bot.stats.recall, bot.stats.remember = lambda key: None, lambda *a: None
    os.environ["GEMINI_API_KEY"] = "G"
    for n, broken in enumerate((None, "", "Не могу помочь", "1 | Склад", "КОДЫ | ПУЛ", {"ошибка": 1})):
        bot.post_json = lambda url, payload, *a, broken=broken, **k: \
            {"choices": [{"message": {"content": broken}}]} if "gemini" in payload["model"] else {"choices": [{"message": {"content": GOOD}}]}
        bot._paused.clear()
        for lang in ("ru", "tj"):
            p = say(f"{lang} Gemini ответил {broken!r}", text=f"{AD[lang]}, {n} смены")
            check(f"{lang} Gemini ответил {broken!r}: спросили запасную", p["text"].startswith("🔴"), p["text"][:80])
    del os.environ["GEMINI_API_KEY"]
    bot.judge = lambda ad: GOOD
    bot.look_up = lambda name, countries, separate=False: "Реестр:\n- не найдено"
    chat = "привет, расскажи про работу"
    for answer, want in (("ОБЪЯВЛЕНИЕ", "🔴"), ("**ОБЪЯВЛЕНИЕ**", "🔴"), ("Ответ\nОБЪЯВЛЕНИЕ", "🔴"), ("ОБЪЯВЛЕНИЕ - это вакансия", "🔴"), ("БЕДА.", bot.HOTLINE),
                         ("Вариант\nБЕДА", bot.HOTLINE), ("ОБМАНУЛИ", "банк"), ("АГЕНТСТВО | Olden Job", "olden job"), ("АГЕНТСТВО: Olden Job", "olden job"),
                         ("АГЕНТСТВО | нет", bot.ASK_AGENCY), ("Привет! Чем помочь?", "Привет")):
        bot.ask_model = lambda *a, answer=answer, **k: answer
        check(f"разговор {answer!r}", want.lower() in say(f"разговор {answer!r}", text=chat)["text"].lower(), want)
    bot.ask_model, bot.judge, bot.look_up = ASK, JUDGE, LOOK


def meaning():
    """Причины, язык и содержимое снимка определяются верно."""
    for reason, code in (("нет отзывов о компании", "СУПОРИШ"), ("просят сделать тестовое задание", "СУПОРИШ"), ("контракт с агентством не показывают", "АРТИШ"), ("завод Simmental", "КУРЕР")):
        check(f"не {code}: {reason}", code not in bot.guess_codes([reason]))
    for reason, code in (("платят за отзывы", "СУПОРИШ"), ("оплачиваемые задания с пополнением баланса", "СУПОРИШ"), ("контракт с Минобороны", "АРТИШ"), ("просят sim-карту на своё имя", "КУРЕР"), ("просят 200 евро за визу", "ПУЛ")):
        check(f"{code}: {reason}", code in bot.guess_codes([reason]))
    for text, want in (("хозяин забрал паспорт", "БЕДА"), ("Паспортамро корфармо гирифт", "БЕДА"), ("паспорт забрали и не отдают", "БЕДА"), ("нас не выпускают", "БЕДА"), ("хозяин не платит зарплату 2 месяца", "БЕДА"),
                       ("Маошамро намедиҳанд", "БЕДА"), ("я отправил 500 долларов за визу", "ОБМАНУЛИ"), ("Ман 300 доллар фиристодам", "ОБМАНУЛИ"), ("меня обманули", "ОБМАНУЛИ"),
                       ("Склад в Польше, 2500 евро, жильё", None), ("не платите вперёд?", None), ("какие документы забрать с собой?", None), ("я отправил резюме, что дальше?", None),
                       ("нужен ли загранпаспорт?", None), ("Требуется водитель, зарплату не задерживаем, паспорт обязателен", None), ("можно ли держать деньги в банке?", None)):
        got = bot.in_trouble(text)
        check(f"беда: {text}", got == want, got)
    for text, want in (("виза 400 евро предоплата", "ПУЛ"), ("Без предоплаты, склад", ""), ("Предоплата не нужна", ""), ("Оформление бесплатно, 2500 евро", ""), ("рабочая виза, зарплата 2500 евро", ""),
                       ("Барои ҳуҷҷат 500 евро", "ПУЛ"), ("медосмотр – стоимость 120 злотых", ""), ("оплата за коммунальные услуги 15 злотых", ""), ("забирать конверты у людей", "КУРЕР"),
                       ("Трудоустройство платное", "ПУЛ"), ("контракт, списание долгов", "АРТИШ"), ("сво за документы не отвечаем", "АРТИШ"), ("Продавец в магазин, своих сотрудников ценим", "")):
        got = ",".join(c for c, _ in simple.signs(text))
        check(f"правила: {text}", got == want, got)
    check("вопросы разделены", bot.parse_answer("1 | Т | Проверить | Кто подпишет договор? Какая ставка? Кто платит за бензин?")[1] == ["Кто подпишет договор?", "Какая ставка?", "Кто платит за бензин?"])
    page = "Требуется слесарь на завод в Казани. Оклад 80 000 руб в месяц, график 5/2, трудовой договор, общежитие рядом. Ремонт валов, кардан, коробки передач. Опыт от года, обучение на месте."
    check("русская вакансия со словом «кардан»", not bot.is_tajik(page))
    check("русская вакансия и вопрос на таджикском", bot.is_tajik("Ин эълон хуб аст?\n" + page))
    bot.judge = lambda ad: "1 | С | Проверить | Кто подпишет договор?\nАГЕНТСТВО | нет | RU\nКОДЫ | КОРФАРМО"
    bot.open_link, bot.read_photo = lambda link: ("hh.ru", page), lambda photo: page
    bot.ask_model = lambda *a, **k: "ОБЪЯВЛЕНИЕ"
    for name, m in {"ссылка": {"text": "Аз ман барои виза 200 доллар мепурсанд https://hh.ru/vacancy/1"}, "фото": {"photo": [{"file_id": "1"}], "caption": "Ин эълон хуб аст?"},
                    "текст": {"text": "Ин эълон хуб аст?\n" + page + page}}.items():
        p = say(f"таджикский вопрос, русская вакансия, {name}", **m)
        check(f"{name}: ответ на таджикском", tj.TITLES["Проверить"] in p["text"], p["text"][:80])
    bot.open_link = OPEN
    for text, want in (("Паспортамро корфармо гирифт", True), ("Ту чи кор мекуни?", True), ("Ба Русия коргар лозим", True), ("Маошам намедихад", True),
                       ("Привет, как дела?", False), ("Салом, есть работа?", False), ("Нужен повар на базу отдыха", False), ("В ту фирму звонил, не отвечают", False), ("Салом", False)):
        check(f"язык: {text}", bot.is_tajik(text) == want)
    for text, want in (("вот вакансия https://a.ru/1", ""), ("проверь пожалуйста эту вакансию https://a.ru/1", ""), ("С меня просят 200 $ за визу https://a.ru/1", "С меня просят 200 $ за визу"),
                       ("не платят зарплату https://a.ru/1", "не платят зарплату")):
        check(f"приписка к ссылке: {text}", bot.own_words(text) == want, bot.own_words(text))
    bot.judge = lambda ad: GOOD
    for host, known in (("hh.ru", True), ("spb.hh.ru", True), ("t.me", True), ("hh.ru.visa-job.xyz", False), ("nothh.ru", False)):
        bot.open_link = lambda link, host=host: (host, page)
        check(f"сайт {host}", ("не проверяю" not in say(f"сайт {host}", text="https://a.ru/1")["text"]) == known)
    bot.open_link = OPEN
    check("справка о реестрах без разорванных строк", not re.search(r"\n +", bot.NOTE) and "\n  " not in "".join(bot.COUNTRY_INFO.values()))
    for raw, want in (("08:56 1 92 < 3 Менеджер по закупкам", "«Менеджер"), ("9:41 LTE 100% Повар в Дубай, жильё", "«Повар"), ("10:00-19:00 график, склад в Казани", "«10:00-19:00"), ("3 повара в Дубай, жильё есть", "«3 повара")):
        bot.read_photo = lambda photo, raw=raw: raw + ", договор, оклад 80 000 руб в месяц, ищем с опытом работы, график 5/2, звоните"
        check(f"фото: часы и заряд не видны: {raw[:20]}", want in say("часы на фото", photo=[{"file_id": "1"}])["text"])
    bot.read_photo = READ
    for lang, word in (("ru", "не открываю"), ("tj", "намекушоям")):
        for kind in ("document", "video", "audio", "animation"):
            check(f"{lang} {kind} с подписью: сказано, что файл не открыт", word in say(f"{lang} {kind}", caption=AD[lang], **{kind: {"mime_type": "application/pdf", "file_id": "1"}})["text"])
    long = "; ".join(["очень длинное объяснение " * 40] * 5)
    bot.judge = lambda ad: f"1 | С | Проверить | {long}\nАГЕНТСТВО | нет | RU"
    sent.clear()
    bot.handle({"chat": {"id": 5, "type": "private"}, "text": AD["ru"]})
    check("длинный ответ: кнопки только под последней частью", [("inline_keyboard" in (p.get("reply_markup") or {})) for p in sent] == [False] * (len(sent) - 1) + [True] and len(sent) > 1, len(sent))
    bot.judge, bot.ask_model = JUDGE, ASK


def main():
    bot.telegram = telegram
    bot.stats.count = bot.stats.vote = lambda *a, **k: None
    log, sys.stderr = sys.stderr, open(os.devnull, "w", encoding="utf-8")
    try:
        for part in (twins, menus, verdicts, troubles, models, meaning):
            part()
    finally:
        sys.stderr = log
    print(f"Проверок: {count}. Сбоев: {len(bad)}")
    return not bad


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
