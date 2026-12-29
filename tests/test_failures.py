"""Сбои: Telegram повторил сообщение, ответ не дошёл, база не отвечает, два сервера взялись за одно и то же.
Без ключей и интернета. Имена и адреса придуманы.

Запуск из корня репозитория: python tests/test_failures.py
"""
import io
import json
import os
import sys
import threading
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "api")]
for name in [n for n in os.environ if n.endswith(("KV_REST_API_URL", "REDIS_REST_URL"))]:
    del os.environ[name]
os.environ.update(TELEGRAM_TOKEN="T", GEMINI_PAID_KEY="G", KV_REST_API_URL="https://db.example", KV_REST_API_TOKEN="t")
from safework import bot  # noqa: E402
import index  # noqa: E402
from safework import links  # noqa: E402
from safework import simple  # noqa: E402
from safework import stats  # noqa: E402

AD = "Требуются сборщики мебели, зарплата 1500 евро в месяц, график 5/2. Жильё предоставляется. "
FINE = "1 | Требуются сборщики мебели | Нормально | указан оклад; работа понятна\nАГЕНТСТВО | нет | нет\nКОДЫ | нет"
bad, base, lives, sent, asked, broken = 0, {}, {}, [], [], {"db": False, "telegram": 0}


def check(name, got, want=True):
    global bad
    if got != want:
        bad += 1
        print(f"СБОЙ {name}: {got!r}, а нужно {want!r}")


def run(commands, timeout=4):
    if broken["db"]:
        raise TimeoutError
    out = []
    for c in commands:
        if c[0] == "SET":
            out.append(None if "NX" in c and c[1] in base else "OK")
            if out[-1]:
                base[c[1]], lives[c[1]] = c[2], c[c.index("EX") + 1] if "EX" in c else None
        elif c[0] == "INCR":
            base[c[1]] = int(base.get(c[1], 0)) + 1
            out.append(base[c[1]])
        elif c[0] in ("HSET", "HINCRBY"):
            row = base.setdefault(c[1], {})
            row[c[2]] = c[3] if c[0] == "HSET" else row.get(c[2], 0) + c[3]
            out.append(1)
        elif c[0] == "EVAL" and c[1] == stats.PUT_IF_SAME:  # запись недошедшего ответа, если номер разговора прежний
            same = str(base.get(c[3]) or 0) == c[5]
            if same:
                base.setdefault(c[4], {})[c[6]] = c[7]
            out.append(int(same))
        elif c[0] == "SMEMBERS":
            out.append([])
        elif c[0] == "HGETALL":
            out.append([str(x) for pair in base.get(c[1], {}).items() for x in pair])
        elif c[0] == "HDEL":
            out.append(int(base.get(c[1], {}).pop(c[2], None) is not None))
            if not base.get(c[1]):
                base.pop(c[1], None)
        else:
            out.append(base.get(c[1]) if c[0] == "GET" else [base.get(k) for k in c[1:]] if c[0] == "MGET" else [base.pop(k, None) for k in c[1:]] and 1 if c[0] == "DEL" else 0)
    return out


def telegram(method, **params):
    if method == "sendMessage":
        if broken["telegram"]:
            broken["telegram"] -= 1
            error = bot.BotError("Telegram: ошибка")
            error.code = broken.get("code", 502)
            raise error
        sent.append(params["text"])
    return {}


def fresh():
    base.clear(), sent.clear(), asked.clear(), bot._checked.clear(), bot._cuts.clear(), bot._history.clear(), index._seen.clear()
    broken.update(db=False, telegram=0, code=502)


class Request(index.handler):
    def __init__(self, update):
        body = json.dumps(update).encode()
        self.codes, self.rfile, self.wfile = [], io.BytesIO(body), io.BytesIO()
        self.headers = {"X-Telegram-Bot-Api-Secret-Token": index.secret(), "Content-Length": str(len(body))}
        self.do_POST()

    def answer(self, code, text):
        self.codes.append(code)


def post(number, text="/start", chat=1):
    return Request({"update_id": number, "message": {"message_id": number, "chat": {"id": chat, "type": "private"}, "text": text}}).codes


stats.run, bot.telegram, bot.time.sleep = run, telegram, lambda s: None
bot.ask_model = lambda prompt, *a, **k: (asked.append(str(prompt)), FINE)[1]
bot._lang.update({n: "ru" for n in range(50)})

fresh()
first = post(1)
index._seen.clear()  # повтор попал на другой сервер
check("на повтор второй раз не отвечаем", (first, post(1), len(sent)), ([200], [200], 1))
base["sw:upd:2"] = "busy"
check("пока отвечает другой сервер, Telegram просят прислать позже", (post(2), len(sent)), ([503], 1))
fresh()
broken["telegram"] = 2
check("ответ дошёл с третьего раза", (post(3), len(sent)), ([200], 1))
broken["telegram"] = 3
check("ответ не дошёл, а на повтор бот ответил", (post(4), post(4), len(sent)), ([503], [200], 2))
fresh()
paid = []
bot.reply_to_contract, real = lambda *a: (paid.append(1), ("Договор проверен. " + "Условие. " * 700, bot.MAIN))[1], bot.reply_to_contract
bot.pdf_ready, ready = lambda: True, bot.pdf_ready
pdf = {"update_id": 30, "message": {"message_id": 30, "chat": {"id": 1, "type": "private"}, "document": {"file_id": "p", "file_name": "a.pdf", "mime_type": "application/pdf"}}}
broken["telegram"] = 3
codes = Request(pdf).codes + Request(pdf).codes
check("готовый ответ на договор не теряется и не оплачивается дважды", (codes, len(paid), len(sent) > 1, any("sw:out" in k for k in base)), ([503, 200], 1, True, False))
broken["telegram"] = 6
sent.clear(), paid.clear()
two = [{**pdf, "update_id": n, "message": {**pdf["message"], "message_id": n}} for n in (40, 41)]
codes = [Request(u).codes for u in two + two]
check("два ответа одному человеку не дошли, оба отданы на повторе", (codes, len(paid), any("sw:out" in k for k in base)), ([[503], [503], [200], [200]], 2, False))
check("недошедшие ответы посчитаны", base["sw:total"]["lost"], 3)
broken["telegram"] = 12  # альбом не дошёл ни сразу, ни через две минуты ожидания, а сам Telegram его не повторит
sent.clear()
check("ответ на альбом не дошёл", bot.deliver({"chat": {"id": 1}, "message_id": 50, "media_group_id": "g"}, [["Ответ на альбом", []]], bot.MAIN), False)
post(51)
check("ответ на альбом пришёл со следующим сообщением", (sent[0], len(sent)), ("Ответ на альбом", 2))
broken["telegram"] = 12
bot.deliver({"chat": {"id": 1}, "message_id": 60, "media_group_id": "g"}, [["Личный ответ", []]], bot.MAIN)
sent.clear()
post(61, "/forget")
check("на /forget старый ответ не приходит", (len(sent), "Личный ответ" in sent, [k for k in base if k.startswith("sw:out")]), (1, False, []))
broken["telegram"] = 6
before = base["sw:total"]["lost"]
Request({**two[0], "update_id": 70, "message": {**pdf["message"], "message_id": 70}})
Request({**two[0], "update_id": 70, "message": {**pdf["message"], "message_id": 70}})
check("один ответ считается один раз", base["sw:total"]["lost"] - before, 1)
sent[:] = ["Ответ на альбом"]
post(52)
check("и только один раз", sent.count("Ответ на альбом"), 1)
broken["telegram"] = 3
Request({**pdf, "update_id": 31, "message": {**pdf["message"], "message_id": 31}})
post(32, "/forget")
check("/forget удаляет и неотправленный ответ", [k for k in base if k.startswith("sw:out")], [])
stats.forget(1)
bot.known(1)
broken["telegram"] = 3
real_send, real_run = bot.telegram, stats.run


def pressed(method, **params):  # человек нажал /forget, пока ответ не доходил
    if method == "sendMessage" and broken["telegram"] == 1:
        stats.forget(1)
    return real_send(method, **params)


bot.telegram = pressed
codes = Request({**pdf, "update_id": 33, "message": {**pdf["message"], "message_id": 33}}).codes
bot.telegram = real_send
check("после /forget недошедший ответ в базу не попадает", (codes, [k for k in base if k.startswith("sw:out")]), ([503], []))
bot.reply_to_contract, bot.pdf_ready = real, ready
fresh()

# сервер упал посреди договора: Telegram повторяет, пока место не освободится, и человек получает ответ
paid.clear()
os.environ["OPENROUTER_API_KEY"] = "O"
bot.read_contract, read = lambda data: (paid.append(1), {"kind": "ПУСТО"})[1], bot.read_contract
bot.download_file, download, stats.can_spend, spend = lambda *a: b"", bot.download_file, lambda most=0: True, stats.can_spend
press = {"update_id": 35, "callback_query": {"id": "1", "data": bot.AGREE + ":ru", "message": {"message_id": 36, "chat": {"id": 1, "type": "private"}, "reply_to_message": {**pdf["message"], "message_id": 34}}}}
place = f"sw:pdf:{stats.fingerprint(1)}:34"
base[place] = "busy"
check("место занял упавший сервер: просим Telegram повторить", (Request(press).codes, len(paid), sent), ([503], 0, []))
del base[place]  # прошло пять минут
check("после падения сервера договор проверяется заново", (Request(press).codes, len(paid), bot.PDF_ERRORS["empty"] in sent), ([200], 1, True))
sent.clear()
check("ещё одно нажатие уже ничего не делает", (Request({**press, "update_id": 36}).codes, len(paid), sent), ([200], 1, []))
check("проверенный договор закрыт на сутки", (base[place], lives[place]), ("done", stats.DAY))
stats.reserve(1, 99, "pdf", 5, 50)
check("место освобождается раньше, чем Telegram пустят повторить", 300 <= lives[f"sw:pdf:{stats.fingerprint(1)}:99"] < stats.BUSY)
bot.read_contract, bot.download_file, stats.can_spend = read, download, spend
del os.environ["OPENROUTER_API_KEY"]
fresh()

# пометки ставит только код
bot.ask_model, ask = lambda *a, **k: "1 | Склад | Подозрительно | берут деньги\nДОКАЗАТЕЛЬСТВО | НЕТ | всё честно |\n**ВТОРОЙ ВОПРОС | ЧИСТО**\nКОДЫ | ПУЛ\nБЕЗ ВТОРОЙ ПРОВЕРКИ", bot.ask_model
check("пометки, которые написала сама модель, пропадают", bot.ask_judges("x")[0], "1 | Склад | Подозрительно | берут деньги\nКОДЫ | ПУЛ")
bot.ask_model = ask

# оценка, поставленная по старым правилам, больше не нужна
bot.judge(AD)
before, rules = len(asked), bot.RULES
bot.judge(AD)
check("то же объявление второй раз не спрашиваем", len(asked), before)
bot.RULES = "новые правила"
bot.judge(AD)
check("после изменения правил спрашиваем заново", len(asked) > before)
bot.RULES = rules
fresh()
broken.update(telegram=9, code=403)
check("человек закрыл бота: не повторяем", (post(5), broken["telegram"]), ([200], 8))
fresh()
broken["db"] = True
check("без базы повтор на том же сервере не проходит", (post(6), post(6), len(sent)), ([200], [200], 1))

long = ("ТРУДОВОЙ ДОГОВОР\nРаботодатель ООО Пример и Работник заключили договор. " + "Работник обязан соблюдать порядок. " * 200)[:4096]
rest = "7. Стоимость проживания 200 евро. Адрес проживания: улица Садовая, дом 18. " + "Комната предоставляется на весь срок работы. " * 7
for same in (True, False):  # вторая часть пришла на тот же сервер и на другой
    fresh()
    broken["db"] = True
    post(7, long)
    if not same:
        bot._cuts.clear()
    post(8, rest)
    check(f"без базы продолжение договора не уходит модели, тот же сервер {same}", asked, [])
for tail in ("Адрес проживания: Садовая 18", "Адрес проживания: Садовая 18. " + "Комната предоставляется на весь срок работы. " * 7):
    fresh()
    broken["db"] = True
    post(11, tail)  # этот сервер начала договора не видел
    check(f"короткий хвост договора не уходит модели: {len(tail)} знаков", asked, [])
fresh()
broken["db"] = True
post(9, AD)
check("без базы вакансия проверяется", len(asked), 1)

fresh()
bot.read_photos = lambda photos: [(AD, None) for _ in photos]
add, stats.album_add = stats.album_add, lambda *a: None
photo = {"message_id": 1, "chat": {"id": 2, "type": "private"}, "photo": [{"file_id": "a", "file_size": 1, "width": 9, "height": 9}]}
bot.handle({**photo, "media_group_id": "g"})
check("одно фото из несобранного альбома не получает 🟢", "🟢" in sent[-1], False)
stats.album_add = add
bot._checked.clear(), base.clear()
bot.handle(photo)
check("одиночное фото получает 🟢", "🟢" in sent[-1])
broken["telegram"] = 5  # Telegram уже сказали «принято», второй раз фото не придёт
bot._checked.clear(), base.clear(), sent.clear()
stats.album_add = lambda *x: None
bot.handle({**photo, "media_group_id": "h", "message_id": 40})
stats.album_add = add
check("ответ на альбом дошёл после долгого сбоя", len(sent), 1)
for extra in ("video", "voice", "audio", "document"):
    fresh()
    bot.handle({"message_id": 3, "chat": {"id": 3, "type": "private"}, "text": AD, extra: {"file_id": "a", "file_name": "a.docx"}})
    check(f"{extra} не прочитан, 🟢 нет", "🟢" in sent[-1], False)

fresh()
gate, answers = threading.Barrier(2, timeout=.3), [FINE, FINE.replace("Нормально", "Подозрительно")]


def slow(prompt, *a, **k):
    if "Признаки обмана:" in prompt:  # второй вопрос после 🔴
        return ""
    try:
        gate.wait()
    except threading.BrokenBarrierError:
        pass
    return answers.pop()


keep, bot.ask_model, got = bot.ask_model, slow, []
threads = [threading.Thread(target=lambda: got.append(bot.check_ad(AD)[:1])) for _ in range(2)]
[t.start() for t in threads], [t.join() for t in threads]
check("двое прислали одно и то же: оценка одна", (len(set(got)), len(answers)), (1, 1))
check("замки не копятся", bot._turns, {})
check("другой сервер успел раньше: верна его оценка", (stats.remember("k", "первая", 1), stats.remember("k", "вторая", 1), stats.remember("k", "новая", 1, again=True)), ("первая", "первая", "новая"))

fresh()
database, stats.database = stats.database, lambda: None
begun, go = threading.Event(), threading.Event()
bot.ask_model = lambda *a, **k: (begun.set(), go.wait(2), FINE)[2]
work = threading.Thread(target=bot.handle, args=({"message_id": 5, "chat": {"id": 9, "type": "private"}, "text": AD},))
work.start(), begun.wait(2)
bot.handle({"message_id": 6, "chat": {"id": 9, "type": "private"}, "text": "/forget"})
go.set(), work.join()
check("/forget во время проверки удаляет всё", bot.recall(9), [])
stats.database, bot.ask_model = database, keep

fresh()
base[f"sw:asks:{stats.day()}:{stats.fingerprint(4)}"] = bot.LIMIT_PER_DAY
post(20, AD, chat=4)
check("суточный лимит", (asked, sent[-1]), ([], bot.ru.TOO_MANY_DAY))
post(21, "Меня заперли и забрали паспорт", chat=4)
check("на беду лимит не действует", sent[-1].startswith(bot.ru.TOO_MANY_DAY), False)

page = "<html><body><main>" + f"<p>{AD}</p>" * 5 + "</main><aside>Паспорт забираем до конца сезона</aside></body></html>"
links.download = lambda url: page
check("опасное сбоку страницы видно", "Паспорт забираем" in links.read_link("https://example.com/a"))
for text in ("Паспорт\nзабираем до конца сезона", "Шиноснома\nдар дасти мо мемонад", "Your passport\nstays in our office", "П💼а💼с💼п💼о💼р💼т забираем до конца сезона"):
    check(f"разорванная фраза: {text!r}", bool(simple.signs(AD + "\n" + text)))
for text in ("Возможность долговременной или постоянной работы", "Покупка билетов и долгожданный вылет в Италию", "Оплата перелёта в одну сторону до 300 € в конце сезона", "Транспорт предоставляют, но его стоимость потом удерживают из зарплаты",
             "Работа в выходные дни. Проживание предоставляется бесплатно работодателем", "Оплата 15 злотых в час для тех, кто проработал у нас полный год", "Смена 8 часов, обеденный перерыв не оплачивается",
             "У нас официальное оформление, нужны документы", "Работа в аэропорту, отвечать на вопросы пассажиров", "Приглашаем на работу в Норвегию 2027 | €4 000–€5 700", "Первый месяц бесплатное проживание", "1 час неоплачиваемого обеда", "Перед рейсом 100 евро переводят новичкам", "Наши услуги для кандидата — 0 €", "Проезд компенсируем после отработанной командировки", "ТЕНТ 85 евро сутки", "Плитка 20–30 zł/м2"):
    text = AD + "\n" + text + "."
    check(f"обычное условие: {text[-60:]}", (bot.danger(text, bot.ru), bot.in_trouble(text)), (None, None))

for title, money in (("Водитель категории С", "330 000 ₽"), ("Охранник", "4000 - 4300 ₽"), ("Зарплата 19 € в час.", "4700-5000€")):
    text = f"{title}\n{money}\n\nОбязанности:\n• Работа на складе\nПремия до 20 000 ₽, проживание 300 ₽ в день"
    check(f"зарплата отдельной строкой: {money}", bot.danger(text, bot.ru), None)
for text in ("Доступ к базе: 200 евро\nПодбор места: 300 евро\nСбор за выезд: 100 евро", "Перевести заранее\n300 евро", "С вас\n300 евро", "За подбор\n300 евро", "Паспорт\nЗабираем до конца сезона",
             "Паспорт каждого сотрудника после прибытия на территорию предприятия и окончания процедуры заселения остаётся у директора"):
    check(f"опасное не спряталось: {text[:40]!r}", bool(bot.danger("Склад, зарплата 1500 евро\n" + text, bot.ru)))
check("плата отдельной строкой", bool(bot.danger("Склад, 2500 евро в месяц\nОформление документов\n300 €\nЖильё есть", bot.ru)))

# 🔴 без причины в тексте
BAKERY = "Производство хлебобулочных изделий\nГермания, Нюрнберг, Бамберг (60 км от Нюрнберга)\n11,50 евро в час нетто\nАгентство (Украина)\nПодробности по ссылке"
SAID = "1 | Производство хлебобулочных изделий | Подозрительно | агентство из другой страны берет оплату за услуги; неясно, легально ли трудоустройство\nАГЕНТСТВО | нет | DE\nКОДЫ | ПУЛ"
bot._found.partial = None
for texts in (bot.ru, bot.tj):
    d = bot.decide(BAKERY, SAID, texts)
    check("деньги модель выдумала: не 🔴 и не 🟢", (d.verdict, d.reasons[0]), ("Проверить", bot.ru.PROBLEM["pays"]))
    for line in ("Оформление 100 евро.", "Наши услуги после приезда.", "Место закрепим после оплаты 80 фунтов.", "Скидываете двести евро менеджеру.", "Паспорт хранится у бригадира.", "Чек пришлите в личку."):
        check(f"причина в тексте есть, 🔴 остаётся: {line}", bot.decide(BAKERY + "\n" + line, SAID, texts).verdict, "Подозрительно")
for reasons, want in (("Прямое указание на граждан Украины; нет условий для граждан Таджикистана", "Проверить"), ("не указан работодатель; связь только через Telegram", "Проверить"),
                      ("не указан работодатель; доход не соответствует работе", "Проверить"), ("нет данных о работодателе; работа без договора", "Подозрительно"),
                      ("неясно, кому платить предоплату", "Проверить"), ("оригинал паспорта остаётся у агентства", "Подозрительно")):
    check(f"причины: {reasons}", bot.decide(BAKERY, f"1 | Производство | Подозрительно | {reasons}\nАГЕНТСТВО | нет | DE\nКОДЫ | ДИГАР", bot.ru).verdict, want)
bot._found.partial = True
check("прочитано не всё: 🔴 остаётся", bot.decide(BAKERY, SAID, bot.ru).verdict, "Подозрительно")
bot._found.partial = None
real, bot.judge = bot.judge, lambda ad: SAID
check("человек видит вопрос про деньги", (bot.ru.PROBLEM["pays"] in bot.check_ad(BAKERY), bot.tj.PROBLEM["pays"] in bot.check_ad_tj(BAKERY)), (True, True))
print(bot.check_ad(BAKERY) + "\n\n" + bot.check_ad_tj(BAKERY), file=sys.stderr)
bot.judge = real
for money in ("80 фунтов", "200 дирхамов", "£80", "500 сомони"):
    check(f"сумма понята: {money}", bool(simple.A_SUM.search(money)), True)

for reasons, ad, want in (("Гражданская работа связана с военным билетом", "Кассир в магазин, 75 000 рублей в месяц, график 2/2. Нужен военный билет для военнообязанных", "Проверить"),
                          ("работа связана с военным контрактом", "Водитель, служба по контракту с Минобороны, 200 000 рублей в месяц, график сменный", "Подозрительно"),
                          ("Крупное известное название при личной почте gmail", "Руководитель отдела продаж, 6000 долларов в месяц, свободный английский, пишите на почту", "Проверить"),
                          ("огромный доход для менеджера", "Менеджер по продажам в строительную компанию, Таллин, 3000 евро в месяц, опыт от года", "Проверить"),
                          ("доход не соответствует работе", "Помощник, удалённая работа без опыта, Братислава, 3000 евро в месяц, обучение", "Подозрительно"),
                          ("слишком высокая зарплата", "Рыбное производство в Норвегии, мужчины и женщины, 6000-7000 евро в месяц, жильё бесплатно", "Подозрительно")):
    check(f"причина сверена с текстом: {reasons}", bot.decide(ad, f"1 | Работа | Подозрительно | {reasons}\nАГЕНТСТВО | нет | DE\nКОДЫ | ДИГАР", bot.ru).verdict, want)
d = bot.decide(BAKERY + "\nДевушки для сопровождения гостей в клуб.", SAID.replace("неясно, легально ли трудоустройство", "девушек зовут развлекать гостей"), bot.ru)
check("выдуманная причина не показывается", (d.verdict, "оплату" in " ".join(d.reasons)), ("Подозрительно", True))  # код сам нашёл опасное, причины модели не трогаем
d = bot.decide(BAKERY, SAID.replace("неясно, легально ли трудоустройство", "нужно обмануть пограничников"), bot.ru)
check("🔴 остаётся по другой причине, выдуманной нет", (d.verdict, d.reasons, "ПУЛ" in d.codes), ("Подозрительно", ["нужно обмануть пограничников"], False))
for reasons in ("гражданская охрана связана с зоной КТО; военный контракт", "работа связана с СВО", "нелегальная работа для граждан Таджикистана", "гражданам обещают работу без разрешения", "зовут в воинскую часть"):
    check(f"военное и нелегальное не смягчаем: {reasons}", bot.decide("Охранник на объект, 260 000 рублей в месяц, ночные смены, опыт не требуется, всему научим", f"1 | Охранник | Подозрительно | {reasons}\nАГЕНТСТВО | нет | RU\nКОДЫ | ДИГАР", bot.ru).verdict, "Подозрительно")
for reasons in ("работа только для граждан Украины и Беларуси (дискриминация по гражданству)", "требования по гражданству исключают соискателей из РТ; не указан работодатель"):
    check(f"гражданство не обман: {reasons}", bot.decide(BAKERY, f"1 | Пекарня | Подозрительно | {reasons}\nАГЕНТСТВО | нет | DE\nКОДЫ | ДИГАР", bot.ru).verdict, "Проверить")
for code, bad_text, fine_text in (
        ("люди", "Нужен водитель перевезти людей из точки А в точку Б, оплата за человека 700$", "Водитель автобуса, перевозка пассажиров по городу, 1500 евро в месяц"),
        ("люди", "Ронанда лозим, одамонро аз сарҳад гузаронидан лозим", "Ронандаи автобус лозим, маош 5000 сомонӣ"),
        ("виза", "Виза выдаётся на руки без посещения консульства, гарантированно", "Визу получаете в консульстве сами, решение принимает консул"),
        ("биометрия", "Трудоустройство по биометрии: да", "По биометрии не берём, нужна рабочая виза"),
        ("армия", "Охранник в зону КТО, 260 000 рублей", "Кто хочет работать, пишите"), ("нелегально", "Виза: Не обязательно", "Виза: обязательна"),
        ("нелегально", "Любые визы, принимаем также нелегалов", "Нужна виза F4 или H2")):
    check(f"новый признак {code}", (code in dict(simple.signs(bad_text)), code in dict(simple.signs(fine_text))), (True, False))

# второй вопрос: 🔴 держится только на словах из объявления
from safework import proof  # noqa: E402
RED = "1 | Склад | Подозрительно | сомнительная вакансия\nАГЕНТСТВО | нет | DE\nКОДЫ | ПУЛ"
SHOP = "Склад в Германии, 1900 евро в месяц, только для граждан Украины. Нашу помощь оплатите после приезда, 150 евро. Известная фирма, пишите на shop@gmail.com"
for said, want in (("ДА | 1 | Нашу помощь оплатите после приезда, 150 евро", "🔴"), ("ДА | 1 | помощь оплатить после приезда 150 евро", "🔴"), ("ДА | 1 | переведите 300 евро на карту менеджера", "🟡"), ("НЕТ | Кто нанимает?", "🟡"),
                   ("НЕТ", "🟡"), ("ДА | 14 | 1900 евро в месяц", "🟡"), ("ДА | 12 | только для граждан Украины", "🟡"), ("ДА | 15 | shop@gmail.com", "🟡"), ("ДА | 77 | Склад в Германии", "🔴"), ("не знаю", "🔴"), ("", "🔴")):
    for tajik, check_one in ((False, bot.check_ad), (True, bot.check_ad_tj)):
        fresh()
        bot.ask_model = lambda prompt, *a, said=said, **k: said if "Признаки обмана:" in prompt else RED
        answer = check_one(SHOP + " " * len(said))
        check(f"второй вопрос, {said!r}, tj={tajik}", answer[:1], want)
        if said.startswith("ДА | 1 | Нашу") and not tajik:
            check("человек видит фразу из объявления", "«Нашу помощь оплатите после приезда, 150 евро»" in answer, True)


def down(prompt, *a, **k):
    if "Признаки обмана:" in prompt:
        raise bot.BotError("нет связи")
    return RED


fresh()
bot.ask_model = down
check("второй вопрос без ответа: 🔴 остаётся", bot.check_ad(SHOP)[:1], "🔴")
fresh()
bot.ask_model = lambda prompt, *a, **k: (asked.append(prompt), RED)[1]
check("код сам нашёл опасное: второй раз не спрашиваем", (bot.check_ad("Склад, 1900 евро. Предоплата 200 евро за оформление документов.")[:1], len(asked)), ("🔴", 1))
bot.ask_model = keep

# советы и аренда - не опасность, а «виза не важна» - опасность
for text, want in (("Моторист, 180 000 ₽. Уточняйте актуальность и полный перечень документов у работодателя.", []), ("Перечень документов уточняйте, паспорт остаётся у работодателя", ["паспорт"]),
                   ("Каменщик, от 13 € в час. Жильё: предоставляется, 250 € / месяц, с человека", []), ("Жильё 250 € / месяц, с человека. Оформление 300 € с человека", ["деньги"]),
                   ("Завод в Корее, виза не имеет значения", ["нелегально"]), ("Склад, при наличии любых виз", ["нелегально"]), ("Нужна любая рабочая виза", []),
                   ("Уточняйте требования у менеджера: паспорт остаётся у работодателя.", ["паспорт"]), ("Жильё бесплатно, комиссия агентства 300 € в месяц с человека.", ["деньги"]),
                   ("Бесплатная вакансия по биометрии для граждан Украины", ["биометрия"]), ("По биометрии не берём", [])):
    check(f"признаки: {text[:45]}", [code for code, _ in simple.signs(text)], want)
for text, want in (("Сварщик, Финляндия\n💰 19 €", True), ("Инженер, €90K – €150K + опционы, оклад по итогам", True), ("Сварщик, зарплата 2000 €\nОформление визы\n💰 500 €", False)):
    check(f"понятная сумма: {text[:30]}", simple.unclear_sum(text) is None, want)
for text, said, want in (("Работа в Литве, 5 евро в час", "ДА | 5 | 5 евро в час", "НЕТ"), ("Без договора, 5 евро в час", "ДА | 5 | Без договора", "ДА"),
                         ("Домработница в Майами, 4300 $ в месяц", "ДА | 14 | 4300 $ в месяц", "НЕТ"), ("Уборщица в Польше, 4300 € в месяц", "ДА | 14 | 4300 € в месяц", "ДА"),
                         ("Удалённо, без опыта, 2600 $ в месяц", "ДА | 9 | удалённая работа за большие деньги", "ДА"), ("Склад в Берлине. Загранник вернём после сезона", "ДА | 2 | Загранник вернём после сезона", "ДА"), ("Склад в Польше. Американская компания. 4300 € в месяц", "ДА | 14 | 4300 € в месяц", "ДА"),
                         ("Удалённо, без опыта, 900,00 € в месяц", "ДА | 9 | лёгкие деньги", "НЕТ"), ("Удалённо, без опыта, 900 $ в месяц", "ДА | 9 | удалённая работа за большие деньги", "НЕТ"),
                         ("Полицейский. Проверка наличия военного билета, гражданство РФ", "ДА | 12 | Полицейский", "НЕТ")):
    check(f"доказательство: {text[:40]}", proof.check(said, text)[0], want)
check("модель повторила признак вместо цитаты: 🔴 остаётся", proof.check("ДА | 8 | Деньги за лайки, отзывы, скачивание видео и другие простые задания в интернете.", "Смотрите видео, 500 $ в неделю"), None)
CHAT = "Удалённая работа. Общаетесь в чате с клиентами сайта знакомств.\nДоход от 2800 долларов в месяц, опыт не нужен."
check("в кавычках слова из объявления, а не пересказ", proof.check("ДА | 9 | Удалённая работа от 2800 долларов в месяц", CHAT)[2], "Доход от 2800 долларов в месяц, опыт не нужен")
for texts, words in ((bot.ru, "В объявлении написано «Виза не имеет значения»."), (bot.tj, "Дар эълон навишта шудааст «Виза не имеет значения».")):
    check("фраза в красном ответе", bot.decide("Завод в Корее, 2,8 млн вон. Виза не имеет значения.", RED, texts).phrase, words)
for number, quote, want in (
        (5, "В Дубае пока числитесь отдыхающими, а смены начинаются уже завтра", "ДА"), (5, "легенда одна, будто приехали посмотреть город", "ДА"),
        (5, "цель поездки в анкете по нашему требованию пишете другую", "ДА"), (5, "Оплата 8 евро/час в командировке и 5 евро в час в Литве", "НЕТ"),
        (5, "зарплата без договора, наличными", "ДА"), (1, "аз ду маоши аввалатон барои ёфтани ҷойи кор 150 доллар мегирем", "ДА"),
        (1, "первую зарплату координатор забирает себе", "ДА"), (1, "Зарплата 1500 евро в месяц на карту", "НЕТ")):
    check(f"признак {number}, цитата: {quote[:45]}", proof.check(f"ДА | {number} | {quote}", "Нужны работники. " + quote + ". Звоните.")[0], want)
check("за друга не платят", proof.check("ДА | 11 | кто позвал друга в канал", "Учитель, 600 Kč в час. Первыми узнают те, кто позвал друга в канал.")[0], "НЕТ")
check("опыт от трёх лет", proof.check("ДА | 9 | от 4500 $ в месяц", "Удалённо, реклама, от 4500 $ в месяц. Опыт закупки от 3 лет")[0], "НЕТ")

# мелкие вопросы: 🟢 с советом, только если код спокоен и Gemini отдельно подтвердила, что обмана нет
PLAIN = "Склад в Польше, Лодзь. Зарплата 1500 евро в месяц, график 5/2, жильё бесплатно. Нужны мужчины и женщины до 50 лет."
YELLOW = "1 | Склад | Проверить | Кто подпишет договор?; Какие условия проживания?\nАГЕНТСТВО | нет | нет\nКОДЫ | КОРФАРМО"
for ad, first, second, want in ((PLAIN, YELLOW, "НЕТ | Кто работодатель?", "🟢"), (PLAIN + " ", YELLOW, "ДА | 1 | Зарплата 1500 евро", "🟡"), (PLAIN + ". ", YELLOW, "Не знаю", "🟡"),
                                (PLAIN + " Виза на месте.", YELLOW, "НЕТ | Кто работодатель?", "🟡"), (PLAIN + " Наша помощь 150 евро с первой зарплаты.", YELLOW, "НЕТ | Кто?", "🟡"),
                                (PLAIN + " Нужен загранпаспорт.", YELLOW.replace("Какие условия проживания?", "Сколько стоит оформление?"), "НЕТ | Кто?", "🟡"),
                                (PLAIN.replace("1500", "4500"), YELLOW, "НЕТ | Кто?", "🟡"), (PLAIN.replace("Зарплата 1500 евро в месяц", "Хорошая зарплата"), YELLOW, "НЕТ | Кто?", "🟡")):
    for check_one in (bot.check_ad, bot.check_ad_tj):
        fresh()
        bot.ask_model = lambda prompt, *a, first=first, second=second, **k: second if "Признаки обмана:" in prompt else first
        check(f"мелкие вопросы: {ad[-45:]!r} {second[:12]}", check_one(ad)[:1], want)


def second_down(prompt, *a, **k):
    if "Признаки обмана:" in prompt:
        raise bot.BotError("нет связи")
    return YELLOW


fresh()
bot.ask_model = second_down
check("второй ответ не пришёл: 🟡 остаётся", bot.check_ad(PLAIN)[:1], "🟡")
bot.ask_model = keep

print(f"Сбоев: {bad}")
sys.exit(bool(bad))
