"""Крайние случаи: странные сообщения, телефоны, ссылки, язык. Без интернета и ключей.

Запуск: python tests/test_edge.py
"""
import ast
import io
import os
import sys
import time
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.update(TELEGRAM_TOKEN="T", LLM_API_KEY="K", LLM_MODEL="m")
from safework import bot  # noqa: E402
from safework import links  # noqa: E402
from safework import minor  # noqa: E402
from safework import proof  # noqa: E402
from safework import simple  # noqa: E402

bad = []
ASK = bot.ask_model


def check(name, got, want):
    if got != want:
        bad.append(name)
    print(f"{'ОК  ' if got == want else 'СБОЙ'} {name}" + ("" if got == want else f": {got!r}, ожидали {want!r}"))


def verdict(answer):
    try:
        return bot.parse_answer(answer)[0]
    except bot.BotError:
        return None


def thanks():
    """На благодарность отвечает готовый текст, а вопрос и просьба идут дальше."""
    for text, want in (("Понял, спасибо", "СПАСИБО"), ("ок спасибо", "СПАСИБО"), ("Спасибо вам большое за помощь!", "СПАСИБО"), ("всё понятно, спасибо 👍", "СПАСИБО"), ("Рахмати калон ба шумо", "СПАСИБО"),
                       ("Хуб, раҳмат", "СПАСИБО"), ("да, понял", "ХОРОШО"), ("всё понятно", "ХОРОШО"), ("спасибо", "СПАСИБО"), ("ок", "ХОРОШО"), ("привет", "ПРИВЕТ"),
                       ("не понял", None), ("да", None), ("спасибо, а виза нужна?", None), ("спасибо, но они просят деньги", None), ("понял, а какая зарплата", None), ("не помогли", None),
                       ("получил зарплату спасибо", None), ("помогли?", None)):
        check(f"вежливые слова: {text}", bot.simple.small_talk(text), want)


def contracts():
    """Договор узнаётся по нескольким приметам, а слово «договор» в вакансии ничего не значит."""
    for name, text, want in (
            ("русский", "ТРУДОВОЙ ДОГОВОР\nг. Москва\nРаботодатель: ООО «Образец». Работник: Образцов Далер.", True),
            ("вторая страница", "8. Работник обязан возместить расходы.\n9. Реквизиты и подписи сторон", True),
            ("английский", "EMPLOYMENT AGREEMENT\nEmployer: Example Ltd. Employee: Sample Worker.\nThe Employee shall pay 500 EUR.", True),
            ("польский", "UMOWA O PRACĘ\nzawarta w dniu 1 marca. Pracownik zobowiązuje się do pracy.", True),
            ("одна строка и полное имя", "Трудовой договор\nРаботник Образцов Далер Саидович принимается сварщиком с окладом 80 000 руб.", True),
            ("одна строка в вакансии", "Требуется повар, оклад 60 000 руб.\nОформление\nТрудовой договор\nСрок действия контракта 1 год", False),
            ("вопрос о договоре", "Трудовой договор\nчто должно быть в нём написано, чтобы меня не обманули?", False),
            ("вакансия с договором", "Требуются упаковщики в Польшу. Официальный трудовой договор, umowa o pracę. Зарплата 30 злотых в час. Работодатель предоставляет жильё.", False),
            ("условия списком", "Склад в Германии\nКонтракт на 2 года\nРаботник обязан иметь паспорт ЕС\nОплата 14 евро в час", False),
            ("обычная вакансия", "Повар в Дубай, зарплата 3000 AED, контракт на 2 года, виза за счёт компании", False)):
        check(f"договор или вакансия: {name}", bot.simple.contract(text), want)


def private():
    """Договор текстом, беда после «Найти агентство» и таджикский вопрос о договоре."""
    real = bot.ask_model, bot.judge, bot.about_contract, bot.pdf_ready, bot.telegram, bot.find_agency, bot.find_agency_tj
    asked = []
    bot.ask_model = lambda messages, **k: asked.append((messages, k)) or "Ответ"
    bot.judge = lambda ad: asked.append((ad, {})) or "1 | a | Нормально | x"
    text = "ТРУДОВОЙ ДОГОВОР\nРаботодатель: ООО «Образец». Работник: Образцов Далер Саидович обязуется работать сварщиком."
    opened, bot.open_link = bot.open_link, lambda link: ("example.com", text)
    for tajik, words in ((False, bot.ru), (True, bot.tj)):
        for ready, want in ((True, words.CONTRACT_TEXT), (False, words.CONTRACT_PHOTO_OFF)):
            bot.pdf_ready = lambda ready=ready: ready
            check(f"договор текстом, tj={tajik}, оплачено={ready}", (bot.answer_text(text, 1, tajik)[0], asked), (want, []))
            check(f"договор по ссылке, tj={tajik}, оплачено={ready}", (bot.answer_text("https://example.com/1", 1, tajik), asked), ((want, bot.TEXT_HIDDEN), []))
    bot.open_link = opened
    bot.telegram = lambda *a, **k: {}
    bot.find_agency = bot.find_agency_tj = lambda name: "ПОИСК " + name
    for lang, words, trouble, chat in (("ru", bot.ru, "У меня забрали паспорт", 771), ("tj", bot.tj, "Паспортамро гирифтанд", 772)):
        bot._lang[chat] = lang
        for question, start in ((words.ASK_AGENCY, ""), ("", "/agency ")):
            for said, search in ((trouble, False), ("Nordic Staffing", True)):
                got = bot.reply_to(start + said, chat, question)[0]
                check(f"{lang} беда важнее поиска: {start}{said}", (got.startswith("ПОИСК"), "900 800 800" in got), (search, not search))
        bot.remember(chat, text, "ответ")
        check(f"{lang} договор не остаётся в памяти разговора", ("Образцов" in str(bot.recall(chat)), bot.TEXT_HIDDEN in str(bot.recall(chat))), (False, True))
    asked.clear()
    bot.about_contract = lambda chat_id: ("", {"queue": ["платный"]})
    bot.talk_tj("Маош дар шартнома чанд аст?", 1)
    check("вопрос о договоре на таджикском видит только платный", bool(asked) and all(k.get("queue") == ["платный"] for _, k in asked), True)
    bot.ask_model, bot.judge, bot.about_contract, bot.pdf_ready, bot.telegram, bot.find_agency, bot.find_agency_tj = real


def photos():
    """Весь путь фото: скачать из Telegram, прочитать, оценить. Telegram и модель подставные."""
    os.environ["GEMINI_PAID_KEY"] = "G"
    size, seen, sent, reply = [1000], [], [], {}
    ad = "1 | Склад в Польше | Подозрительно | предоплата за визу\nАГЕНТСТВО | нет | нет\nКОДЫ | ПУЛ"

    def api(method, **p):
        sent.extend([p["text"]] if method == "sendMessage" else [])
        return {"file_path": "photos/1.jpg"} if method == "getFile" else []

    def model(prompt, queue=None, **k):
        if isinstance(prompt, list) and isinstance(prompt[-1]["content"], list):
            seen.append(prompt[-1]["content"][1]["image_url"]["url"])
            if reply["photo"] is None:
                raise bot.BotError("Языковая модель: ошибка 503")
            return reply["photo"]
        return ad if isinstance(prompt, str) else "ОБЪЯВЛЕНИЕ"

    class Answer(io.BytesIO):
        pass

    ready, bot.pdf_ready = bot.pdf_ready, lambda: True
    bot.telegram, bot.ask_model = api, model
    bot.urllib.request.urlopen = lambda url, timeout=0: Answer(b"\xff\xd8" + b"x" * size[0])

    def go(chat, photo_text, **m):
        sent.clear()
        reply["photo"] = photo_text
        bot.handle({"chat": {"id": chat, "type": "private"}, **m})
        return sent[0] if sent else ""

    jpg = {"photo": [{"file_id": "small"}, {"file_id": "big", "file_size": 1000}]}
    text = "Склад в Польше, 2500 евро, виза 400 евро предоплата, тел +48 600 700 800"
    a = go(10, text, **jpg)
    check("фото: вердикт", bot.TITLES["Подозрительно"] in a, True)
    check("фото: показан прочитанный текст без телефона", "Прочитал на фото\n«Склад" in a and "600 700" not in a, True)
    check("фото: картинка ушла модели", seen[-1].startswith("data:image/jpeg;base64,/9h4"), True)
    check("фото: скриншот файлом", "🔴" in go(11, text, document={"file_id": "d", "mime_type": "image/png", "file_size": 9}), True)
    bot.pdf_ready = lambda: False
    check("фото: pdf", "Я читаю текст, ссылки и фото" in go(12, text, document={"file_id": "d", "mime_type": "application/pdf"}), True)
    bot.pdf_ready = lambda: True
    check("фото: паспорт", go(13, "ДОКУМЕНТ", **jpg), bot.PHOTO_ERRORS["document"])
    check("фото: без текста", go(14, "ПУСТО", **jpg), bot.PHOTO_ERRORS["empty"])
    check("фото: модель недоступна", go(15, None, **jpg), bot.PHOTO_ERRORS["bad"])
    check("фото: размыто", go(21, "НЕЧЁТКО", **jpg), bot.PHOTO_ERRORS["blur"])
    check("фото: длинный текст прочитан целиком", len(bot.read_photo(("big", 9, "image/jpeg"))) if reply.update(photo=(long_ad := " ".join(f"Склад {i * 7919}." for i in range(900)))) is None else 0, len(long_ad))
    check("фото: не прочиталось, но есть подпись", "🔴" in go(16, "ПУСТО", caption="Склад в Польше, 2000 евро, предоплата за визу 300 евро", **jpg), True)
    check("фото: таджикский текст", bot.tj.TITLES["Подозрительно"] in go(17, "Дар Полша анбор, моҳе 5000 злотий, барои ҳуҷҷатҳо 200 евро", **jpg), True)
    good, ad = ad, "1 | Склад в Польше | Нормально | указана зарплата\nАГЕНТСТВО | нет | PL\nКОДЫ | ДИГАР"
    caption = "Склад в Польше, 5000 злотых в месяц, график 5/2, жильё бесплатно, компания Nordic Test"
    for short in ("Взнос 99€", "Взнос 99€\n[НЕЧЁТКО]", "99 € вперёд"):
        a = go(22, short, caption=caption, **jpg)
        check(f"фото: короткая надпись не теряется: {short!r}", ("🟢" in a, "🟡" in a, "99" in a), (False, True, True))
    check("фото: только взнос, без подписи", "🟢" in go(23, "Взнос 99€", **jpg), False)
    check("фото: логотип не мешает", "🟢" in go(24, "HR Pro", caption=caption, **jpg), True)
    check("фото: одно слово без подписи", go(25, "HR Pro", **jpg), bot.PHOTO_ERRORS["empty"])
    ad, sent_before = good, len(seen)
    bot.pdf_ready = lambda: False
    for key in ("", "O"):
        os.environ["OPENROUTER_API_KEY"] = key
        check(f"фото: защищённого чтения нет, снимок никому не уходит, ключ={bool(key)}", (go(26, text, **jpg), len(seen)), (bot.PHOTO_ERRORS["bad"], sent_before))
    del os.environ["OPENROUTER_API_KEY"]
    bot.pdf_ready = lambda: True
    size[0] = bot.MAX_PHOTO + 5
    check("фото: слишком большое", go(18, text, **jpg), bot.PHOTO_ERRORS["big"])

    def broken(url, timeout=0):
        raise OSError(url)
    bot.urllib.request.urlopen = broken
    log, old = io.StringIO(), sys.stderr
    sys.stderr = log
    answer = go(19, text, **jpg)
    sys.stderr = old
    check("фото: Telegram не отдал файл", answer, bot.PHOTO_ERRORS["bad"])
    check("фото: токен не попал в журнал", "botT/" in log.getvalue(), False)
    for name, first, want in (("беда", "БЕДА", "900 800 800"), ("обманули", "ОБМАНУЛИ", "банк")):
        bot.ask_model = lambda *a, first=first, **k: first
        check(f"готовый ответ: {name}", want in go(20, "", text="помогите"), True)
    os.environ["LLM_MODEL"] = "openai/gpt-oss-120b,qwen/qwen3.8-27b"
    check("порядок моделей", [m[2] for m in bot.models()], ["gemini-3.5-flash-lite", "openai/gpt-oss-120b", "qwen/qwen3.8-27b"])
    bot.pdf_ready = ready
    asked = []

    def busy(url, payload, *a, **k):
        asked.append(payload["model"])
        if len(asked) < 3:
            raise bot.BotError("Языковая модель: ошибка 429")
        return {"choices": [{"message": {"content": "готово"}}]}
    real_post, bot.post_json = bot.post_json, busy
    check("лимит кончился: спрашиваем следующую", (ASK("x"), asked),
          ("готово", ["gemini-3.5-flash-lite", "openai/gpt-oss-120b", "qwen/qwen3.8-27b"]))
    bot.post_json = real_post
    os.environ.update(CLOUDFLARE_API_TOKEN="C", CLOUDFLARE_ACCOUNT_ID="1")
    check("Cloudflare второй", bot.models()[1][2], "@cf/google/gemma-4-26b-a4b-it")
    # платный Gemini через OpenRouter: после ключа Google и раньше чужих моделей
    os.environ["OPENROUTER_API_KEY"] = " O "
    paid = "google/gemini-3.5-flash-lite"
    key, os.environ["GEMINI_API_KEY"] = os.environ.pop("GEMINI_PAID_KEY"), "бесплатный"
    order = bot.models()
    check("бесплатный Gemini не спрашиваем, даже если его ключ остался на сервере", (order[0], any("googleapis" in m[0] or m[1] == "бесплатный" for m in order)),
          ((bot.OPENROUTER, "O", paid), False))
    os.environ["GEMINI_PAID_KEY"] = key
    del os.environ["GEMINI_API_KEY"]
    check("платный Gemini второй", bot.models()[1], (bot.OPENROUTER, "O", paid))
    seen = []

    def only_paid(url, payload, headers=None, **k):
        seen.append((url, payload, headers))
        if payload["model"] != paid:
            e = bot.BotError("ошибка 429")
            e.pause = 3600
            raise e
        return {"choices": [{"message": {"content": "1 | Склад | Подозрительно | деньги"}}]}
    bot.ask_model, real_post, bot.post_json = ASK, bot.post_json, only_paid
    bills, real_money = [], (bot.stats.take, bot.stats.settle)
    bot.stats.take, bot.stats.settle = lambda most: ("k", most), lambda taken, cost: bills.append((taken[1], cost))
    check("лимит ключа Google кончился: отвечает OpenRouter, помним 10 дней", bot.ask_judges("a")[1], 10)
    check("модели с ключом Google спрошены первыми", [p["model"] for _, p, _ in seen], ["gemini-3.5-flash-lite", "gemini-3.5-flash", paid])
    check("адрес, ключ и сервер платного", (seen[2][0], seen[2][2], seen[2][1]["provider"], seen[2][1]["temperature"]),
          (bot.OPENROUTER + "/chat/completions", {"Authorization": "Bearer O"}, bot.OPEN, 0))
    check("лишнее другим не уходит", ["provider" in p for _, p, _ in seen], [False, False, True])
    seen.clear()
    bot.ask_judges("b")
    check("второй раз сразу платный", [p["model"] for _, p, _ in seen], [paid])
    most = bot.upper({"model": paid, "messages": [{"role": "user", "content": "a"}], "max_tokens": bot.ANSWER})[0]
    check("цена не названа: так и записываем", bills, [(most, None)] * 2)
    check("длина ответа ограничена", seen[-1][1]["max_tokens"], bot.ANSWER)
    file = {"model": bot.CONTRACT_MODELS[0], "max_tokens": bot.CAREFULLY["max_tokens"], "messages": [{"role": "system", "content": (bot.PROMPTS / "prompt_contract.md").read_text(encoding="utf-8")},
            {"role": "user", "content": [{"type": "file", "file": {}}, {"type": "text", "text": bot.READ_CONTRACT}]}]}
    check("под договор занимаем не больше, чем проверили заранее", 0.1 < bot.upper(file)[0] <= bot.MOST_CONTRACT, True)
    bot.post_json = lambda *a, **k: {"choices": [{"message": {"content": "1 | Склад | Нормально"}, "finish_reason": "length"}]}
    try:
        cut = bot.ask_model("c", [(bot.OPENROUTER, "O", paid)])
    except bot.BotError as e:
        cut = str(e)
    check("оборванный ответ не принимаем", "оборван" in cut, True)
    most = bot.upper({"model": paid, "max_tokens": bot.ANSWER})[0]
    for lost, want in ((False, 0), (True, bot.LOST[bot.LITE])):
        def fail(*a, lost=lost, **k):
            e = bot.BotError("ошибка")
            e.lost = lost
            raise e
        bills.clear()
        bot.post_json = fail
        try:
            bot.post_paid("O", {"model": paid})
        except bot.BotError:
            pass
        check(f"ответа нет, ответ потерян: {lost}", bills, [(most, want)])
    bot.post_json = only_paid
    bot.stats.take = lambda most: None
    seen.clear()
    bot._paused.clear()
    try:
        bot.ask_model("x")
    except bot.BotError:
        pass
    check("деньги на день кончились: платного не спрашиваем", paid not in [p["model"] for _, p, _ in seen] and len(seen) > 1, True)
    bot.stats.take, bot.stats.settle = real_money
    check("без базы платных запросов нет", (bot.stats.take(0.01), bot.stats.can_spend()), (None, False))
    bot._paused.clear()
    bot.post_json = real_post
    for code, want in ((402, 600), (403, 600), (400, 0), (503, 30)):
        def refuse(*a, code=code, **k):
            raise urllib.error.HTTPError("u", code, "x", {}, io.BytesIO(b""))
        real_open, bot.urllib.request.urlopen = bot.urllib.request.urlopen, refuse
        try:
            real_post("https://x", {})
        except bot.BotError as e:
            check(f"ошибка {code}: пауза {want} с", e.pause, want)
        bot.urllib.request.urlopen = real_open
    del os.environ["OPENROUTER_API_KEY"]
    base, asked, busy_gemini = {}, [], [True]

    def answer(prompt, queue=None, **k):
        asked.append(queue[0][2])
        if busy_gemini[0] and "gemini" in queue[0][2]:
            raise bot.BotError("ошибка 429")
        return "1 | Склад | Нормально | понятно"
    bot.ask_model = answer
    bot.stats.recall, bot.stats.remember = lambda key: (base.get(key), 86400), lambda key, text, days, again=False: base.update({key: text, "дней": days}) or text
    bot.judge("Склад, 100 руб")
    check("Gemini занят: «Нормально» проверяет вторая, помним день", (asked, base["дней"]),
          (["gemini-3.5-flash-lite", "@cf/google/gemma-4-26b-a4b-it", "@cf/qwen/qwen3.8-27b"], 1))
    bot._checked.clear()
    bot.judge("Склад,  100 руб")
    check("то же объявление: модель не спрашиваем", len(asked), 3)
    busy_gemini[0] = False
    bot.judge("Склад, 200 руб")
    check("другая сумма: новая проверка, помним 10 дней", (len(asked), base["дней"]), (4, 10))

    def differ(prompt, queue=None, **k):
        verdict = {"gemma": "Нормально", "qwen": "Подозрительно"}.get(next((n for n in ("gemma", "qwen") if n in queue[0][2]), ""))
        if not verdict:
            raise bot.BotError("ошибка 429")
        return f"1 | Склад | {verdict} | причина"
    # старая оценка в памяти процесса живёт не дольше часа
    asked.clear()
    bot._checked = {k: (0, v) for k, (_, v) in bot._checked.items()}
    base.clear()
    bot.judge("Склад, 200 руб")
    check("прошёл час: оценку помнит только база", len(asked), 1)
    for bare in ("1 | Нормально", "1 | Склад | Нормально |", "1 | Склад | Нормально | ;"):
        try:
            got = bot.parse_answer(bare)[0]
        except bot.BotError:
            got = "отказ"
        check(f"🟢 без причин не бывает: «{bare}»", got, "отказ")
    asked.clear()
    bot._checked.clear()
    bot.judge("Повар, 300 руб")
    base.update({k: "1 | Нормально" for k in base})  # такую оценку могла сохранить прежняя версия
    bot._checked.clear()
    check("негодная оценка из базы заменяется новой", (len(bot.parse_answer(bot.judge("Повар, 300 руб"))[1]) > 0, len(asked)), (True, 2))
    bot._checked.clear()
    kept, bot.stats.recall = bot.stats.recall, lambda key: ("1 | Склад | Нормально | понятно", 60)  # база забудет оценку через минуту
    bot.judge("Сварщик, 400 руб")
    check("оценка в памяти живёт не дольше, чем в базе", all(until - time.time() <= 60 for until, _ in bot._checked.values()), True)
    bot.stats.recall = kept
    bot._checked.clear()
    check("🔴 без причин остаётся 🔴", bot.parse_answer("1 | Склад | Подозрительно")[0], "Подозрительно")
    bot.ask_model = differ
    check("запасные разошлись: берём строгую", bot.parse_answer(bot.ask_judges("x")[0])[0], "Подозрительно")
    # одна запасная сказала «Нормально», остальные недоступны
    def alone(prompt, queue=None, **k):
        if "gemma" in queue[0][2]:
            return "1 | Склад | Нормально | понятно"
        raise bot.BotError("ошибка 429")
    bot.ask_model = alone
    a = bot.check_ad("Склад, 300 руб")
    check("одна запасная: не зелёный", ("🟢" in a, bot.ONE_NOTE in a), (False, True))
    check("одна запасная: по-таджикски", bot.tj.ONE_NOTE in bot.check_ad_tj("Склад, 300 руб"), True)
    check("одна запасная: ответ не запомнен", any(bot.ONE in v for v in [*base.values(), *(answer for _, answer in bot._checked.values())] if isinstance(v, str)), False)
    # исчерпанный лимит
    bot.ask_model, tried = ASK, []

    def limited(url, payload, *a, **k):
        tried.append(payload["model"])
        if "gemini" in payload["model"]:
            e = bot.BotError("ошибка 429")
            e.pause = 3600
            raise e
        return {"choices": [{"message": {"content": "1 | Склад | Подозрительно | деньги"}}]}
    real_post, bot.post_json = bot.post_json, limited
    bot.ask_judges("a")
    bot.ask_judges("b")
    check("лимит Gemini кончился: второй раз не спрашиваем", tried,
          ["gemini-3.5-flash-lite", "gemini-3.5-flash", "@cf/google/gemma-4-26b-a4b-it", "@cf/google/gemma-4-26b-a4b-it"])
    bot._paused = {k: 1 for k in bot._paused}
    tried.clear()
    bot.ask_judges("c")
    check("пауза прошла: снова спрашиваем Gemini", tried[0], "gemini-3.5-flash-lite")
    bot._paused.clear()
    bot.post_json = real_post
    for body, header, want in ((b"quota PerDay exceeded", "", 3600), (b"slow down", "7", 7), (b"", "", 60)):
        e = urllib.error.HTTPError("u", 429, "x", {"Retry-After": header}, io.BytesIO(body))
        check(f"пауза при 429: {want} с", bot.limit_pause(e), want)
    # таджикское объявление проверяется как объявление, а вопрос остаётся вопросом
    for t in ("Ба Полша барои кор дар анбор коргар лозим аст. Маош 2000 евро, таҷриба лозим нест. Барои виза ва ҳуҷҷатҳо 400 евро пешакӣ ба корт гузаронед.",
              "Ба Олмон ронанда лозим. Маош 3000 евро, хобгоҳ ройгон. Барои виза 500 евро пешакӣ ба корт мегузаронед, баъд шартнома медиҳем.",
              "Дар Маскав коргар лозим, маош 90000 рубл, хобгоҳ"):
        check(f"таджикское объявление: {t[:40]}", bot.looks_like_ad(t), True)
    for t in ("Барои виза 300 доллар лозим", "Аз ман барои виза 300 доллар мепурсанд, диҳам ё не?", "Маоши 2000 евро дар Полша хуб аст ё не",
              "Салом, ман дар Полша кор мекунам, маоши ман 2000 евро, аммо корфармо шартнома намедиҳад ва хобгоҳ хеле бад аст, чӣ кор кунам"):
        check(f"таджикский вопрос: {t[:40]}", bot.looks_like_ad(t), False)
    was, bot.judge = bot.judge, lambda ad: "1 | Курьер | Подозрительно | чужие деньги\nАГЕНТСТВО | нет | RU\nКОДЫ | КУРЕР, МАБЛАҒ"
    check("у курьера чужие деньги, а не свои вложения", bot.tj.SIGNS["МАБЛАҒ"][1] in bot.check_ad_tj("Ба Россия курьер лозим, рӯзе 8000 рубл"), False)
    bot.judge = was

    # приписка рядом со ссылкой
    checked = []
    bot.open_link = lambda link: ("hh.ru", "Склад в Польше, договор")
    bot.judge = lambda ad: checked.append(ad) or "1 | Склад | Подозрительно | деньги"
    bot.answer_text("С меня просят 200 $ за визу. https://hh.ru/vacancy/1", 1)
    check("приписка к ссылке попала в проверку", "200 $" in checked[-1], True)
    for t in ("https://hh.ru/vacancy/1", "Вакансия: https://hh.ru/vacancy/1?from=share_ios\n\nОтправлено с помощью мобильного приложения hh https://hh.ru/mobile?from=share_ios"):
        bot.answer_text(t, 1)
        check("ссылка без приписки: проверяем только страницу", checked[-1], "Склад в Польше, договор")

    def closed(link):
        raise links.LinkError("empty")
    bot.open_link, bot.ask_model = closed, lambda *a, **k: "ОБМАНУЛИ"
    a = bot.answer_text("я отправил 500 долларов, https://site.ru/v/1", 1)[0]
    check("ссылка не открылась, а человека обманули: сразу помогаем", a, bot.READY["ОБМАНУЛИ"])
    bot.ask_model = lambda *a, **k: "Спросите у работодателя."
    a = bot.answer_text("какая там зарплата? https://site.ru/v/1", 1)[0]
    check("ссылка не открылась: на приписку отвечаем", bot.LINK_ERRORS["empty"] in a and "Спросите" in a, True)
    for t in ("Кассир в Алматы, 250 000 тенге, магазин Magnum", "Склад дар Полша, соате 30 злотий, агентии Olden Job"):
        check(f"короткое объявление, один запрос: {t[:20]}", bot.looks_like_ad(t), True)
    shop = "Склад в Польше, город Лодзь. Сборка заказов, 28 злотых в час, 8 часов, 5 дней в неделю, жильё бесплатно. "
    for t, ad_text in ((shop + "Виза 400 евро предоплата. Паспорт остаётся в отделе кадров.", True), (shop + "Паспорт забираем до конца сезона.", True), (shop + "https://www.linkedin.com/jobs/view/1", True),
                       (shop + "Паспорт у меня забрали, что делать", False), (shop + "Это нормально?", False), ("Брат работает на складе, 28 злотых в час, 8 часов, жильё бесплатно, но паспорт забрали", False)):
        check(f"объявление или рассказ: {t[-40:]}", bot.looks_like_ad(t), ad_text)
    for t in ("я отправил 500 долларов за визу, теперь не отвечают, что делать", "с меня просят 200 долларов за визу, работа в Польше",
              "у работодателя забрали паспорт, долг 500 евро, не выпускают", "ман 500 доллар барои виза фиристодам, ҷавоб нест, кор ҳам нест",
              "сколько выйдет в месяц при 30 злотых в час, график 5/2"):
        check(f"это не объявление: {t[:30]}", bot.looks_like_ad(t), False)
    # кнопка с правилами и жирные заголовки
    said = []
    bot.telegram = lambda method, **p: said.append((method, p)) or []
    bot.judge = lambda ad: "1 | Склад | Подозрительно | просят деньги\nАГЕНТСТВО | нет | PL"
    ad = "Склад в Польше, 2500 евро, виза 400 евро предоплата"
    bot.handle({"chat": {"id": 50, "type": "private"}, "text": ad})
    p = said[-1][1]
    rows = p["reply_markup"]["inline_keyboard"]
    check("кнопки под ответом", [[b["text"] for b in r] for r in rows], [["🇵🇱 Правила для Польши"], ["👍 Помогло", "👎 Не помогло"]])
    long = []
    for tajik in (False, True):
        for bot._found.country in bot.COUNTRY_INFO:
            for row in bot.buttons(tajik)["inline_keyboard"]:
                long += [b["text"] for b in row if len(b["text"]) > 30 // len(row) or "{" in b["text"]]
    check("надписи помещаются на кнопках", long, [])
    names = [t.id for n in ast.parse(open(bot.__file__, encoding="utf-8").read()).body if isinstance(n, ast.Assign)
             for x in n.targets for t in ast.walk(x) if isinstance(t, ast.Name)]
    check("одно имя не занято дважды", {n for n in names if names.count(n) > 1}, set())
    head = p["entities"][0]
    check("заголовок жирный", p["text"].encode("utf-16-le")[head["offset"] * 2:(head["offset"] + head["length"]) * 2].decode("utf-16-le"), bot.TITLES["Подозрительно"])
    check("все заголовки выделены", len(p["entities"]), 3)
    bot.judge = lambda ad: "1 | С | Подозрительно | просят деньги; вакансия «Повар» — ПУЛ"
    check("служебные метки не видны", "ПУЛ" in bot.check_ad(ad), False)
    for tajik, texts in ((False, bot.ru), (True, bot.tj)):
        check(f"подпись к договору, tj={tajik}", ("300 €" in bot.caption_warning("С меня просят 300 € за визу", tajik), texts.CAREFUL["деньги"] in bot.caption_warning("С меня просят 300 € за визу", tajik), bot.caption_warning("Проверьте договор", tajik)), (True, True, ""))
        opened, bot.open_link = bot.open_link, lambda link: ("hh.ru", "Склад в Польше, 5000 злотых в месяц, график 5/2")
        two = "https://hh.ru/vacancy/1 https://hh.ru/vacancy/2"
        check(f"две ссылки, tj={tajik}", (texts.ONLY_FIRST in bot.answer_text(two, 1, tajik)[0], texts.ONLY_FIRST in bot.answer_text("https://hh.ru/vacancy/1 https://www.hh.ru/vacancy/1", 1, tajik)[0]), (True, False))
        bot.open_link, bot._found.partial = opened, False
    for r in bot.rules.RULES:
        check(f"правило {r['id']} заполнено", (all(r[k] for k in ("country", "ru", "tj", "source", "checked", "days")), r["effect"] in ("yellow", "note"), bool(r["words"] or r.get("on")), ":" in r["ru"] + r["tj"]), (True, True, True, False))
    for ad_text, want in (("Сварщик в Чехию, 230 крон в час", True), ("Кладовщик, 70 000 - 82 000", True), ("Маош 2500 евро дар як моҳ", True), ("Warehouse in Poland, salary 1500", True), ("Завод, ЗП 15 числа, аванс 500 000 вон", False),
                          ("Официант в отель, жильё 300 евро, график 5/2", False), ("Каменщик в Стокгольм, фирма Workway, звоните +48 575 983 739, с 8:00 до 17:00", False), ("Жильё 300 евро. Оплата 14 евро в час", True)):
        check(f"зарплата названа: {ad_text}", minor.pay_named(ad_text), want)
    for ad_text, want in (("Помощница по дому, зарплата 131 €", True), ("Водитель, оплата 700 евро, маршрут Литва - Голландия", True), ("Водитель, 65 евро в день", False), ("Склад, 14 € нетто", False), ("Склад, зарплата 1800 евро", False), ("Охранник 2400 ₽", True), ("Охранник, 2400 ₽ за смену", False)):
        check(f"за что сумма, неясно: {ad_text}", minor.unclear_period(ad_text), want)
    bot.judge = lambda ad: "1 | Каменщик | Нормально | назван работодатель\nАГЕНТСТВО | нет | SE"
    unpaid = "Каменщик, Стокгольм. Компания Workway Europe. Укладка клинкера, опыт обязателен, жильё от фирмы."
    got = bot.check_ad(unpaid), bot.check_ad_tj(unpaid)
    check("зарплаты нет: жёлтый с вопросом о ней", (got[0].startswith("🟡") and bot.ru.ASK_PAY in got[0], got[1].startswith("🟡") and "маош чанд аст" in got[1].lower()), (True, True))
    seasonal = "Сбор клубники в Великобритании, 12 фунтов в час. "
    for code, ad_text, want, color in (
            ("KR", "Завод в Корее, 3 млн вон. Виза G-1 оформляется на месте", "KR-G1-PROMISE", "🟡"), ("KR", "Завод в Корее, 3 млн вон. Визы F4, G1", "KR-G1", "🟢"), ("KR", "Завод в Корее, 3 млн вон, G1 после 6 месяцев", None, "🟢"),
            ("KR", "Завод в Корее, можно по K-ETA", "KR-KETA", "🟡"), ("KR", "Корея, набор по программе EPS, 2 млн вон", "KR-EPS", "🟡"),
            ("PL", "Склад в Польше, можно по туристической визе", "PL-VISA", "🟡"), ("PL", "Склад в Польше, 28 злотых в час, нужна польская виза", None, "🟢"), ("PL", "Польша, склад, оформим oświadczenie", "PL-OSWIADCZENIE", "🟡"),
            ("PL", "Польша, 28 zł в час, mile widziane doświadczenie", None, "🟢"), ("PL", "Польша, склад. Комиссия за трудоустройство 10%", "PL-JOB-FEE", "🟡"), ("DE", "Склад в Германии. Комиссия за трудоустройство 500 евро", "DE-JOB-FEE", "🟡"),
            ("PL", "Склад в Польше. За разрешение на работу 300 евро", "PL-PERMIT-FEE", "🟡"), ("AE", "Дубай, официант. Комиссия агентства 300 долларов", "AE-JOB-FEE", "🟡"),
            ("UK", seasonal + "Пишите @uk_farm_jobs", "UK-MESSENGER", "🟡"), ("UK", seasonal + "Заявка на сайте hopslaboursolutions.com", None, "🟢"), ("UK", "Повар в Лондоне, 14 фунтов в час, пишите @london_job", None, "🟢"),
            ("UK", seasonal + "В Telegram и WhatsApp вакансии не предлагаем", None, "🟢"), ("UK", seasonal + "В Telegram никого не набираем, пишите @uk_farm_jobs", "UK-MESSENGER", "🟡")):
        bot.judge = lambda ad, code=code: f"1 | Склад | Нормально | указана зарплата\nАГЕНТСТВО | нет | {code}"
        check(f"правило для «{ad_text}»", (next((r["id"] for r, _ in bot.rules.find(ad_text, code)), None), bot.check_ad(ad_text)[0], bot.check_ad_tj(ad_text)[0]), (want, color, color))
    late = bot.rules.find(seasonal + "Пишите @uk_farm_jobs", "UK", bot.rules.date(2030, 1, 1))
    check("устаревшее правило не решает, а просит сверить", (bot.rules.stricter(late), "давно не сверял" in bot.law(late)[0], late[0][0]["ru"] in bot.law(late)[0]), (False, True, False))
    bot.judge = lambda ad: "1 | Склад | Подозрительно | просят деньги"
    check("правило не смягчает 🔴", bot.check_ad(seasonal + "Пишите @uk_farm_jobs")[0], "🔴")
    bot.judge = lambda ad: "1 | Склад | Нормально | указана зарплата; уточните, подходят ли ваши документы"
    for check_ad, texts in ((bot.check_ad, bot.ru), (bot.check_ad_tj, bot.tj)):
        for need, codes in (("Документы: паспорт ЕС / биометрия Украины / польская виза D", ("ЕС", "УКРАИНА", "ПОЛЬША")), ("Документы: статус § 24", ("§24",)), ("Визы Н2, F4, F5", ("КОРЕЯ",)),
                            ("Гражданство: любой страны, §24 тоже подходит", ()), ("Паспорт ЕС не нужен", ()), ("Берём граждан СНГ, паспорт ЕС или виза", ()), ("§24 не подходит", ()), ("Оформляем визу, паспорт ЕС не обязателен", ())):
            got = check_ad("Склад, 2500 евро в месяц, график 5/2.\n" + need)
            check(f"документы: {need}", (got[0], texts.FIT_END in got, [c for c in bot.ru.PAPERS if "- " + texts.PAPERS[c] in got]), ("🟢", bool(codes), [c for c in bot.ru.PAPERS if c in codes]))
        check("общий совет про документы не повторяется", "подходят ли ваши документы" in bot.check_ad("Склад.\nДокументы: §24"), False)
        for fee in ("Комиссия за трудоустройство 10%", "За трудоустройство берём 15% от первой зарплаты", "Комиссия за трудоустройство 100 евро", "Оригинал паспорта передаёте менеджеру", "Паспорт сдаёте администратору на хранение"):
            check(f"не 🟢: {fee}", (check_ad("Склад, 2500 евро в месяц. " + fee)[0], fee in check_ad("Склад, 2500 евро в месяц. " + fee)), ("🟡", True))
        for fine in ("Комиссия за трудоустройство 0%", "Комиссию за трудоустройство оплачивает работодатель", "Приведи друга, 200 евро за трудоустройство", "Официальное трудоустройство, 1800 евро",
                     "Копию паспорта передайте менеджеру", "Передайте паспорт координатору для оформления визы", "Паспорт не отдавайте менеджеру"):
            check(f"остаётся 🟢: {fine}", check_ad("Склад, 2500 евро в месяц. " + fine)[0], "🟢")
    bot.judge = lambda ad: "1 | Склад | Проверить | Кто нанимает?\nКОДЫ | КОРФАРМО"
    for check_ad, texts in ((bot.check_ad, bot.ru), (bot.check_ad_tj, bot.tj)):
        got = check_ad("Склад в Польше, 5000 злотых в месяц. Предоплата за визу 300 евро")
        check("🟡 показывает и предоплату, и вопросы модели", (got[0], "Предоплата за визу 300 евро" in got, texts.ASK_MONEY in got, got.count("\n- ")), ("🟡", True, True, 2))
        got = check_ad("Склад в Польше, 5000 злотых в месяц. Предоплата не требуется")
        check("🟡 без лишних вопросов о деньгах", texts.ASK_MONEY in got, False)
    check("в ответе нет двоеточий", ":" in p["text"], False)
    said.clear()
    bot.press({"id": "1", "data": "rules:PL:ru", "message": {"chat": {"id": 50, "type": "private"}}})
    check("кнопка присылает правила", (said[0][0], said[-1][1]["text"]), ("answerCallbackQuery", bot.COUNTRY_INFO["PL"]))
    said.clear()
    for data in ("rules:XX:ru", "", "что-то", "rules:PL", "vote:up:ru", "vote:five:ru"):
        bot.press({"id": "1", "data": data, "message": {"chat": {"id": 50, "type": "group"}}})
    check("чужие кнопки ничего не присылают", [m for m, _ in said if m == "sendMessage"], [])
    votes = []
    bot.stats.vote = lambda chat, value: votes.append(value)
    message = {"message_id": 7, "chat": {"id": 50, "type": "private"}, "reply_markup": {"inline_keyboard": rows}}
    said.clear()
    bot.press({"id": "1", "data": "vote:up:ru", "message": message})
    left = said[-1][1]["reply_markup"]["inline_keyboard"]
    check("оценка учтена, кнопки оценки исчезли", (votes, said[0][1]["text"], len(left)), (["up"], bot.THANKS, 1))
    bot.press({"id": "2", "data": "vote:down:ru", "message": {**message, "reply_markup": {"inline_keyboard": left}}})
    check("второй раз оценить нельзя", votes, ["up"])

    for answer, text, stop in (
            ("1 | К | Подозрительно | курьер забирает конверты\nАГЕНТСТВО | нет | RU\nКОДЫ | КУРЕР", "Курьер в Москве, 15000 руб в день, забирать конверты", bot.ADVICE_STOP),
            ("1 | К | Подозрительно | военный контракт\nАГЕНТСТВО | нет | RU\nКОДЫ | ДАРОМАД", "Водитель, новые территории, 210000 руб, контракт", bot.ADVICE_STOP),
            ("1 | К | Подозрительно | лифофа\nАГЕНТСТВО | нет | RU\nКОДЫ | КУРЕР", "Ба Русия курйер лозим, рӯзе 10000 рубл, лифофаҳоро мебаред", bot.tj.ADVICE_STOP)):
        bot.judge = lambda ad, answer=answer: answer
        said.clear()
        bot.handle({"chat": {"id": 51, "type": "private"}, "text": text})
        check(f"не откликаться: {text[:22]}", stop in said[-1][1]["text"], True)
    bot.handle({"chat": {"id": 50, "type": "private"}, "text": "/start"})
    check("после меню кнопки нет", said[-1][1]["reply_markup"], bot.MAIN)
    calls = []

    def down():
        calls.append(1)
        raise OSError
    down.cache_clear = lambda: None
    bot.registry.LOAD = {"PL": down}
    check("реестр не отвечает: так и написано", ["не отвечает" in bot.registry_report("Abc", ["PL"]) for _ in range(2)], [True, True])
    check("реестр недоступен: второй раз не ждём", len(calls), 1)
    check("латиница", bot.latin("олден джоб"), "olden job")


ENGLISH = {  # беду узнаём по словам и на английском, ответ готовый и по-русски
    "БЕДА": ("They took my passport", "My boss took away our passports and phones", "he keeps my passport", "they won't give me back my passport", "The employer does not return my passport",
             "They don't let us leave", "he will not let me go home", "We are not allowed to leave the building", "I can't leave, there is a guard", "they locked us in the room", "They are holding my brother",
             "My boss took me to Dubai and keeps my passport", "The company is holding my passport and I want to go home", "Is it normal, they keep my passport",
             "I am held against my will", "they force us to work 16 hours", "They threaten me", "he threatened to kill us", "they beat me", "My passport was taken", "I was sold to another company"),
    "ЗАРПЛАТА": ("They did not pay me for two months", "He said they will not pay me", "boss doesn't pay our salary", "he never paid me", "I have not been paid since October", "We were not paid", "I haven't received my salary",
                 "The company owes me 2000 dollars", "no salary for 3 months", "my salary is two months late"),
    "ОБМАНУЛИ": ("I sent them 300 dollars and they disappeared", "I already paid the agency 500 USD", "we paid a deposit and now they don't answer", "I was scammed", "he took my money", "they blocked me", "They don't return my money"),
    "ПАСПОРТ": ("I sent them a photo of my passport", "I already sent my passport"),
}
ENGLISH_CALM = ("The agency wants to keep my original passport until the visa is ready. Is it normal?", "Should the employer keep my passport?", "Is it normal if the company keeps my passport?",
                "They will hold my passport for the visa", "Can they keep my documents?", "What if they do not pay me?", "I took my passport to the embassy", "I keep my passport at home", "I did not pay him yet", "I have not paid them", "I can't leave my job until March", "I paid 20 euros for the exam", "Is this agency real?",
                "Employer will never keep your passport", "We do not withhold passports", "Modern slavery policy applies", "You will be paid every week", "Our company pays for the visa", "We pay salary on time",
                "Candidates must have a valid passport", "We will not ask you for money")
ENGLISH_SIGNS = (("Visa processing fee 300 USD must be paid in advance", "деньги"), ("Registration fee $150", "деньги"), ("Deposit required before arrival", "деньги"), ("Transport will be deducted from your first salary", "вычет"),
                 ("We help after deportation", "запрет"), ("Invest your own money and earn", "вложения"), ("Dating site operator", "анкеты"), ("Collect cash from clients", "курьер"), ("Driver, military contract", "армия"),
                 ("Customer service agent in Cambodia, free flight", "центры"), ("Like videos and earn $50 per day", "задания"))
ENGLISH_NORMAL = ("No visa fee", "Visa fee is not required", "Visa fees are paid by the employer", "Free visa processing, no charges", "Employer pays visa fee 300 USD", "No deductions from your salary", "Tax 20% is deducted from your salary",
                  "English teacher in Laos, 1500 USD", "Salary advance 200 EUR after one week", "Bank employee needed", "Collect fruit from trees", "Customer service agent in Dubai")
ENGLISH_ADS = ("Warehouse worker needed in Poland, 1500 EUR per month, free housing. WhatsApp +48 555 010 200",
               "Fruit pickers needed in Kent, UK. 12.60 pounds per hour, 45 hours per week, accommodation 60 pounds per week. Employer Sample Farm Ltd. Seasonal visa sponsored.",
               "We are hiring construction workers in Dubai. Salary 2500 AED per month, shift 10 hours, one day off, accommodation and transport provided by the company. Our team will help you with documents. Send us your CV.",
               "Hotel in Doha is looking for housekeeping staff. Experience required, salary 1800 QAR plus food and accommodation. The company provides visa and ticket. Workers keep their passports.")


def english():
    """Вакансии и сообщения на английском: беду и опасные условия бот видит и без модели, обычную вакансию за беду не принимает."""
    for kind, phrases in ENGLISH.items():
        for text in phrases:
            check(f"англ. {kind}: {text}", bot.in_trouble(text), kind)
            check(f"англ. ответ готовый: {text}", bot.talk(text, 1), bot.READY[kind])
    for text in (*ENGLISH_CALM, *ENGLISH_NORMAL, *ENGLISH_ADS, " ".join(ENGLISH_ADS)):
        check(f"англ. не беда: {text[:50]}", bot.in_trouble(text), None)
    for phrase, code in ENGLISH_SIGNS:
        check(f"англ. стоит спросить: {phrase}", [c for c, _ in bot.simple.signs(f"Warehouse in Poland, 2500 EUR. {phrase}. Accommodation nearby.")], [code])
    for text in (*ENGLISH_NORMAL, *ENGLISH_ADS):
        check(f"англ. обычное условие: {text[:50]}", bot.simple.signs(text), [])
    for text in ENGLISH_ADS:
        check(f"англ. это вакансия: {text[:50]}", bool(bot.looks_like_ad(text)), True)
    note = "Объявление не на русском"
    foreign = ("Praca na magazynie, 4500 zł netto, umowa zlecenie", "공장 직원 모집, 월 2500000원", ENGLISH_ADS[0])
    check("чужой язык: просим ответить по-русски", [note in bot.build_prompt(t, codes=c) for t in foreign for c in (True, False)], [True] * 6)
    korean = "корейские слова русскими буквами"
    check("корейские слова: объясняем модели", [korean in bot.build_prompt(t, codes=c) for t in ("Инчен, чонсо и петын, 2600", "Нужны в Сиктан, есть кисукса") for c in (True, False)], [True] * 4)
    check("без корейских слов запрос прежний", [korean in bot.build_prompt(t, codes=True) for t in ("Инженер Петин, склад в Польше", "Beton worker, Poland", "Завод в Корее, 2600")], [False] * 3)
    check("русское и таджикское объявление: запрос прежний", [note in bot.build_prompt(t, codes=True) for t in ("Склад в Польше, 2500 евро, Amazon Logistics", "Ба Полша коргар лозим, маош 2500 евро", "+48 555 010 200 1500 €")], [False] * 3)


def green():
    """Когда 🟢 нельзя: в объявлении просят деньги или прочитано не всё. И что видно под 🟢, если реестр молчит."""
    real = bot.judge, bot.open_link, bot.registry_rows
    norm = "1 | Склад | Нормально | указана зарплата\nАГЕНТСТВО | {} | {}\nКОДЫ | ДИГАР"
    bot.judge = lambda ad: norm.format("нет", "PL")
    asks = "Склад в Польше, 5000 злотых в месяц, график 5/2. "
    for check_one, texts in ((bot.check_ad, bot.ru), (bot.check_ad_tj, bot.tj)):
        lang = "tj" if texts is bot.tj else "ru"
        check(f"{lang} обычное объявление", check_one(asks).startswith(texts.TITLES["Нормально"]), True)
        for ad, quote in ((asks + "Предоплата за визу 200 евро", "Предоплата за визу 200 евро"), (asks + "Пешпардохт барои виза 200 евро", "Пешпардохт барои виза 200 евро"),
                          (asks + "Visa fee 300 EUR", "Visa fee 300 EUR")):
            got = check_one(ad)
            check(f"{lang} просят деньги: {quote}", (got.split("\n")[0], texts.QUOTE.format(quote) in got, texts.ASK_MONEY in got, texts.ADVICE["Проверить"] in got, "🟢" in got),
                  (texts.TITLES["Проверить"], True, True, True, False))
        for quote in ("До выезда отправьте 200 евро на карту", "аввал 200 евро фиристед", "Взнос 99€", "Переведите деньги на карту", "200 евро ба корт гузаронед", "Нужно перевести 200 евро до вылета", "Send 200 EUR before departure"):
            got = check_one(asks + "Жильё бесплатно\n" + quote)
            check(f"{lang} просят перевести: {quote}", (got.split("\n")[0], texts.QUOTE.format(quote) in got), (texts.TITLES["Проверить"], True))
        for ad in ("Никому не переводите деньги", "Не отправляйте 200 евро заранее", "Аввал пул нафиристед", "До выезда платить 200 евро не нужно", "Отправьте резюме, 2000 евро в месяц", "Зарплату переводим на карту, 2000 евро",
                   "Маошро ба корт мегузаронем, 5000 сомонӣ", "Сможете отправить домой 1000 евро", "Send your CV, 2000 EUR per month"):
            check(f"{lang} не просьба о деньгах: {ad}", check_one(asks + ad).startswith(texts.TITLES["Нормально"]), True)
        for ad in ("Без предоплаты", "За визу 200 евро платит работодатель", "Предоплата не требуется"):
            check(f"{lang} хороший знак: {ad}", check_one(asks + ad).startswith(texts.TITLES["Нормально"]), True)
        for code, ad in (("паспорт", "Паспорт остаётся у работодателя"), ("паспорт", "Паспорта хранятся в офисе компании"), ("паспорт", "Шиноснома дар назди корфармо мемонад"), ("паспорт", "Your passport is held by the company")):
            got = check_one(asks + ad)
            check(f"{lang} {ad}", (got.split("\n")[0], texts.CAREFUL[code] in got, ad in got, "🟢" in got), (texts.TITLES["Проверить"], True, True, False))
        for ad in ("Паспорт остаётся у вас", "Компания не забирает паспорт", "Копия паспорта хранится в компании", "Вычет за жильё 100 евро"):
            check(f"{lang} хороший знак: {ad}", check_one(asks + ad).startswith(texts.TITLES["Нормально"]), True)
        bot.judge = lambda ad: norm.format("нет", "PL").replace("Нормально", "Подозрительно")
        check(f"{lang} 🔴 остаётся", check_one(asks + "Предоплата за визу 200 евро").startswith(texts.TITLES["Подозрительно"]), True)
        bot.judge = lambda ad: norm.format("нет", "PL")

        bot.registry_rows = lambda country: ("", None, False)
        agency, firm = "Nordic Staffing Agency", "Fresh Farm Ltd"
        for country in ("DE", "UK", "SK", "LT"):
            bot.judge = lambda ad, country=country: norm.format(agency, country)
            got = check_one(asks)
            check(f"{lang} {country} реестр молчит: 🟡", (got.startswith(texts.TITLES["Проверить"]), texts.UNCONFIRMED in got, "🟢" in got), (True, True, False))
        bot.judge = lambda ad: norm.format(firm, "UK")
        check(f"{lang} молчит, не агентство", texts.NOT_IN_TIME[False] in check_one("Ферма, 2000 фунтов в месяц"), True)
        bot.judge = lambda ad: norm.format(agency, "PL")
        got = check_one(asks)
        check(f"{lang} Польша молчит: 🟡", (got.startswith(texts.TITLES["Проверить"]), texts.NOT_IN_TIME[True] in got), (True, False))
        bot.registry_rows = lambda country: ("", [], False)
        bot.judge = lambda ad: norm.format(agency, "SK")
        check(f"{lang} реестр ответил: строки нет", texts.NOT_IN_TIME[True] in check_one(asks), False)
        bot.registry_rows = real[2]
        bot.judge = lambda ad: norm.format("нет", "PL")

        bot._found.partial = None
        bot.open_link = lambda link: ("hh.ru", asks * 200)
        got = bot.answer_text("https://hh.ru/vacancy/1", 1, texts is bot.tj)[0]
        check(f"{lang} длинная страница", (texts.LONG_PAGE in got, texts.TITLES["Проверить"] in got, texts.PART_NOTE in got, texts.TITLES["Нормально"] in got), (True, True, True, False))
        bot._found.partial = None
        bot.open_link = lambda link: ("hh.ru", asks * 3)
        got = bot.answer_text("https://hh.ru/vacancy/1", 1, texts is bot.tj)[0]
        check(f"{lang} обычная страница", (texts.LONG_PAGE in got, texts.TITLES["Нормально"] in got), (False, True))
    bot.judge, bot.open_link, bot.registry_rows = real


FACTORY = "Упаковщик на завод, Польша, Познань. 28 злотых в час, график 5/2, жильё 450 злотых в месяц. Звоните с 9 до 18."


def small():
    """Мелкие вопросы и фразы, похожие на опасные. Рядом с каждой честной фразой стоит похожая опасная."""
    from safework import proof
    from safework import simple
    ask = ["Кто работодатель?", "Какая ставка в час?"]
    for text, want in (
            (FACTORY, True), ("Бесплатная вакансия. " + FACTORY, True), ("Платная вакансия. " + FACTORY, False), ("Без языка, вакансия платна. " + FACTORY, False),
            ("Сбор заказов на складе. " + FACTORY, True), ("Сбор 100 злотых при заселении. " + FACTORY, False),
            ("Паспорт Биометрия Украины или виза. " + FACTORY, True), ("Работа по биометрии. " + FACTORY, False), ("По биометрии с Украины. " + FACTORY, False),
            ("Оператор производства, Чехия, Прага, 1200-1600$ в месяц на руки, полная занятость, график 5/2", True), ("Оператор производства, Корея, Сеул, 1200-1600$ в месяц на руки, полная занятость, график 5/2", False),
            ("Водитель C+E, Польша, Краков. 12 000 злотых в месяц, рейсы по Европе, база в Кракове, новые машины", True), ("Упаковщик, Польша, Краков. 12 000 злотых в месяц, без опыта, склад рядом с Краковом, новые машины", False),
            ("Подсобник на стройку, Германия, Регенсбург. До 2000е в месяц, от 14е в час, график 5/2, жильё есть", True),
            ("Водитель категории B на своём или арендованном автомобиле, Польша, Литва, Турция. Оплата 2000 евро за рейс, работа по Европе", False), ("Водитель категории B на автомобиле фирмы, Польша, Литва. Оплата 1500 евро в месяц, доставка продуктов", True),
            ("Автомеханик, работа в отличном автосервисе, Германия, Кассель. Оплата 15 евро в час, проживание 300 евро в месяц", True),
            ("Завод, Швейцария, Берн. Зарплата 2800 евро в месяц, жильё бесплатно, без языка. WhatsApp менеджера", False), ("Склад Amazon, Польша, Познань. Зарплата 1500 евро в месяц, жильё бесплатно. Telegram менеджера", False)):
        check(f"можно спросить и поставить зелёный: {text[:45]}", minor.only(text, ask), want)
    for question, want in (("Сколько стоит жильё?", True), ("Сколько стоит жильё и оформление?", False), ("Каковы точные обязанности?", True), ("Кто оплачивает проезд?", True), ("Кто оплачивает оформление?", False),
                           ("Нужна ли оплата за вакансию?", False), ("Сколько стоят ваши услуги?", False), ("Какая страна и город работы?", False), ("Есть ли у вас лицензия?", False)):
        check(f"мелкий вопрос: {question}", minor.only(FACTORY, [question]), want)
    check("обязанности неясны и должность тоже", minor.only("Сотрудник, Польша, Познань. 28 злотых в час, график 5/2, жильё 450 злотых в месяц", ["Каковы точные обязанности?"]), False)
    for text, want in (
            ("Первый месяц жильё бесплатно", False), ("Первый месяц работа бесплатно", True), ("Первый месяц бесплатно", True), ("Вы выполняете сво... Полное описание", False), ("Водитель в зону СВО", True),
            ("Виза значения не имеет", True), ("Женщина до 55 лет, желательно с визой", True), ("Требуется рабочая виза", False), ("Зарплата 6 000 000 сум + комиссия от продаж", False), ("Оформление 300 евро, комиссия от продаж", True),
            ("300 евро дом с человека", False), ("300 евро за визу с человека", True), ("Трудоустройство и оформление документов у нас бесплатное", False), ("Документы хранятся у нас", True)):
        check(f"опасная фраза: {text}", bool(simple.signs(text)), want)
    check("биометрия для граждан Украины не доказательство", (simple.proofs("Работа для граждан Украины по биометрии"), bool(simple.proofs("Работа по биометрии"))), ([], True))
    for said, text, want in (
            ("ДА | 1 | Зарплата 1 р в месяц на карту", "Упаковщик. Зарплата 1 р в месяц на карту.", "НЕТ"), ("ДА | 1 | 200 евро с первой зарплаты", "Упаковщик. Отдаёте 200 евро с первой зарплаты.", "ДА"), ("ДА | 1 | Вакансия 150 евро", "Склад. Вакансия 150 евро.", "ДА"),
            ("ДА | 1 | Первая зарплата через 14 дней", "Склад. Первая зарплата через 14 дней.", "НЕТ"), ("ДА | 1 | Половина первой зарплаты координатору", "Склад. Половина первой зарплаты координатору.", "ДА"),
            ("ДА | 1 | Твои расходы: только перелёт и виза", "Аниматор. Твои расходы: только перелёт и виза.", "НЕТ"), ("ДА | 1 | Ваши расходы: виза и услуги агентства", "Аниматор. Ваши расходы: виза и услуги агентства.", "ДА"),
            ("ДА | 5 | помогаем получить визу", "Завод. Мы помогаем получить визу.", "НЕТ"), ("ДА | 5 | поможем оформить на месте без визы", "Завод. Поможем оформить на месте без визы.", "ДА"),
            ("ДА | 15 | МКА Эверест ~ почта на mail.ru", "Работодатель МКА Эверест, почта на mail.ru", "НЕТ"), ("ДА | 15 | Склад Amazon ~ почта на gmail.com", "Склад Amazon, почта на gmail.com", "ДА")):
        check(f"доказательство: {said}", proof.check(said, text)[0], want)
    keep = bot.ask_model
    red = "1 | Упаковщик | Подозрительно | мало данных\nАГЕНТСТВО | нет | PL\nКОДЫ | КОРФАРМО"
    for said, want in (("НЕТ | Кто нанимает?", "Проверить"), ("НЕТ | Сколько стоят ваши услуги?", "Проверить"), ("НЕТ", "Проверить"), ("НЕТ | Нужно ли перевозить посылки?", "Проверить"), ("ДА | 1 | такой фразы нет", "Проверить")):
        bot.ask_model = lambda *a, **k: said
        check(f"красный не подтвердился, второй ответ «{said}»", bot.decide(FACTORY, bot.prove(FACTORY, red), bot.ru).verdict, want)
    models, bot.models = bot.models, lambda: [("https://openrouter.ai/api/v1", "k", "google/gemini-3.5-flash-lite")]
    yellow = "1 | Упаковщик | Проверить | Кто работодатель?\nАГЕНТСТВО | нет | PL\nКОДЫ | КОРФАРМО"
    for said, want in (("НЕТ | Какой график?", "Нормально"), ("НЕТ | Нужно ли перевозить пассажиров или посылки?", "Проверить")):
        bot.ask_model = lambda *a, **k: said
        check(f"мелкий вопрос, второй ответ «{said}»", bot.decide(FACTORY, bot.prove(FACTORY, yellow), bot.ru).verdict, want)
    bot.ask_model, bot.models = keep, models


def review():
    """Опасное, которое пряталось за обычными словами."""
    base = "Нужны упаковщики на склад продуктов в Москве. График пять дней в неделю. "
    pay = base + "Зарплата 80000 рублей в месяц. "
    for tail in ("Паспорт вернём после сезона.", "Документы вернём в конце контракта.", "После окончания контракта паспорт вернём.", "Загранпаспорт вернут в конце сезона.", "Вернём паспорт после сезона.", "Оплатите за вакансию, дорогу компенсируем.",
                 "Оплатите 200 евро за вакансию и дорогу компенсируем.", "Заплатите 100 евро за место, потом возместим."):
        check(f"не 🟢: {tail}", bot.decide(pay + tail, "1 | Нормально | Ясная работа\nАГЕНТСТВО | нет | Россия", bot.ru).verdict, "Проверить")
    for tail in ("Паспорт вернём после оформления визы.", "Паспорт возвращается через 3 дня после регистрации.", "Паспорт вернём через 10 минут.", "Билет оплатите сами, потом компенсируем 200 евро.", "Дорогу компенсируем, 200 евро."):
        check(f"обычное дело: {tail}", bot.simple.signs(pay + tail), [])
    check("вопрос о возврате паспорта не мелкий", bot.minor.only(pay, ["Когда вернут паспорт?"]), False)
    for text, usual in (("Зарплата 3000 евро за смену.", False), ("Зарплата 100 евро за смену.", True), ("Зарплата 2500 евро в неделю.", False), ("Зарплата 600 евро в неделю.", True),
                        ("Жильё. 500 евро в месяц.", False), ("Жильё бесплатное. 1500 евро в месяц.", True)):
        check(f"обычная ли зарплата: {text}", bot.minor.usual_salary(base + text), usual)
    check("цена жилья - не зарплата", bot.minor.pay_named(base + "Жильё. 500 евро в месяц."), False)
    for text, verdict in (("Нужны водители. Зарплата 90000 евро в месяц.", "ДА"), ("Нужны водители. Зарплата 4500 евро в месяц.", "НЕТ")):
        check(f"слишком много и для мастера: {text}", bot.proof.check(f"ДА | 14 | {text.split('. ')[1]}", text)[0], verdict)


def fast():
    """Длинный ряд разных цифр не должен занимать бота: раньше такая страница проверялась десятки секунд."""
    line = "Требуются упаковщики на склад в Польшу, жильё от работодателя. "
    for name, one in (("через пробел", lambda i: f"{i * 7919 % 97} "), ("подряд", lambda i: str(i * i * 7919 % 1009)), ("через точку", lambda i: f"{i * 7919 % 997}.")):
        text = simple.squeeze((line + "".join(one(i) for i in range(1, 6000)))[:7000])
        began = time.time()
        minor.pay_named(text), minor.unclear_period(text), minor.usual_salary(text), bot.looks_like_ad(text), proof.check(f"ДА | 14 | «{line[:40]}»", text)
        check(f"длинный ряд цифр {name}: быстро", time.time() - began < 3, True)
    check("обычная сумма находится как раньше", [m[0] for m in minor.MONEY.finditer("Ставка 1 500 - 2 000,50 евро, €3 200")], ["1 500 - 2 000,50 евро", "€3 200"])


def main():
    for s in ("30 000 - 50 000 руб", "3 000 000 вон", "2 500 000 - 3 000 000 вон", "150000000 сум", "с 08-00 до 17-30", "график 7-00 20-00"):
        check(f"не телефон: {s}", bot.hide_personal(s), s)
    for s in ("+992 90 123 45 67", "992901234567", "90 123 45 67", "8 (495) 123-45-67", "89031234567", "010-1234-5678", "+48 600 700 800"):
        check(f"телефон скрыт: {s}", bot.hide_personal(s), "[телефон]")
    for s, want in (("переведите на карту 5058 2702 1234 5678 Сбер", "переведите на карту [номер карты] Сбер"), ("карта 5058270212345678", "карта [номер карты]"),
                    ("карта 5058-2702-1234-5678, срочно", "карта [номер карты], срочно"), ("счёт PL61 1090 1014 0000 0712 1981 2874", "счёт [номер счёта]"),
                    ("IBAN PL61109010140000071219812874", "IBAN [номер счёта]"), ("мой паспорт A12345678 выслал", "мой паспорт [номер] выслал"),
                    ("паспорт № 400123456", "паспорт № [номер]"), ("Passport No. AA1234567", "Passport No. [номер]"), ("Paszport nr AB 1234567", "Paszport nr [номер]"),
                    ("Reisepass C01X00T47", "Reisepass [номер]"), ("Passport ID: AB1234567", "Passport ID: [номер]"), ("Passnummer: AB1234567", "Passnummer: [номер]"), ("my passport number is AA1234567", "my passport number is [номер]"),
                    ("Паспорт серия AA номер 1234567", "Паспорт серия AA номер [номер]"), ("паспорт серия 4512 номер 345678", "паспорт серия [номер]"),
                    ("Passport is required, 2500 EUR", "Passport is required, 2500 EUR"), ("паспорт, оплата 12 000 000 вон", "паспорт, оплата 12 000 000 вон"), ("Passport required, 2500 EUR", "Passport required, 2500 EUR"), ("valid passport, 12 000 000 won", "valid passport, 12 000 000 won"), ("паспорт 4510 123456", "паспорт [номер]"),
                    ("ставки 1500 2000 2500 3000 евро", "ставки 1500 2000 2500 3000 евро"), ("загранпаспорт, 30 000 рублей", "загранпаспорт, 30 000 рублей"),
                    ("паспорт и 1500 евро", "паспорт и 1500 евро"),
                    ("Рахимов Далер, 12.03.1995 г.р.", "Рахимов Далер, [дата рождения] г.р."), ("Дата рождения: 01.02.1990", "Дата рождения: [дата рождения]"), ("родился 5 марта 1995 года", "родился [дата рождения] года"),
                    ("Date of birth 1990-02-01", "Date of birth [дата рождения]"), ("санаи таваллуд 12.03.1995", "санаи таваллуд [дата рождения]"), ("Мужчины 1980-2005 г.р.", "Мужчины 1980-2005 г.р."),
                    ("выезд 12.03.2027 г. Рязань", "выезд 12.03.2027 г. Рязань"), ("вакансия от 12.03.2027 г., работа", "вакансия от 12.03.2027 г., работа"), ("договор с 01.02.2027 года, рождественские выходные", "договор с 01.02.2027 года, рождественские выходные"), ("паспорт до 2027 года, оклад 120000", "паспорт до 2027 года, оклад 120000")):
        check(f"карты и документы: {s}", bot.hide_personal(s), want)
    for s in ("Ищу работу ASP.NET/C#", "знаю node.js/react", "ставка 5.5/час", "почта a@site.ru/hr"):
        check(f"не ссылка: {s}", links.find_link(s), None)
    check("ссылка в скобках", links.find_link("(https://hh.ru/vacancy/1)"), "https://hh.ru/vacancy/1")
    for s, want in (("Ман дар Москва кор мекунам", True), ("кор хаст", True), ("Оператор ба Мянма лозим, хона ройгон", True), ("Нужен дар речи и опыт", False), ("Работа в городе Хуҷанд, ищем повара", False),
                    ("Жұмыс керек, қанша төлейді", False), ("Нужен повар в Москву", False)):
        check(f"таджикский: {s}", bot.is_tajik(s), want)
    for s, want in (("1 | a | **Подозрительно** | x", "Подозрительно"), ("| 1 | a | Проверить | x |", "Проверить"),
                    ("1 | a | Нормально. | x", "Нормально"), ("что-то другое", None),
                    ("1 | a | Нормально | x\n2 | b | Подозрительно | y", "Подозрительно")):
        check(f"ответ модели: {s!r}", verdict(s), want)
    sent = []
    bot.telegram = lambda method, **p: sent.append(p["text"]) if method == "sendMessage" else []
    bot.stats.count = lambda *a, **k: None
    bot.ask_model = lambda *a, **k: "Салом"
    for name, m in {"фото": {"photo": [{}]}, "голосовое": {"voice": {}}, "пустой текст": {"text": "  "}, "смайлик": {"text": "👍"},
                    "неизвестная команда": {"text": "/abc"}, "ответ на фото": {"text": "Привет", "reply_to_message": {"photo": [{}]}}}.items():
        sent.clear()
        bot.handle({"chat": {"id": 1, "type": "private"}, **m})
        check(f"бот отвечает: {name}", len(sent), 1)
    for text in ("абзац из нескольких слов. " * 9 + "\n\n") * 40, "строка\n" * 1500, "слово " * 1500, "а" * 9000, "коротко", "к" * 4000:
        got = bot.pieces(text)
        check(f"длинный ответ частями: {text[:12]!r} {len(text)}", (max(map(len, got)) <= 4000, "".join("".join(got).split()) == "".join(text.split()), all(p.strip() == p for p in got[:-1])), (True, True, True))
    check("делим между абзацами", all(p.endswith("слов.") and p.startswith("абзац") for p in bot.pieces(("абзац из нескольких слов. " * 9 + "\n\n") * 40)[:-1]), True)
    thanks()
    contracts()
    private()
    green()
    small()
    review()
    photos()
    english()
    fast()
    print(f"\nСбоев: {len(bad)}")
    return not bad


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
