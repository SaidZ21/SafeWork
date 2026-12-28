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
os.environ.update(TELEGRAM_TOKEN="T", GEMINI_API_KEY="G", KV_REST_API_URL="https://db.example", KV_REST_API_TOKEN="t")
import bot  # noqa: E402
import index  # noqa: E402
import links  # noqa: E402
import simple  # noqa: E402
import stats  # noqa: E402

AD = "Требуются сборщики мебели, зарплата 1500 евро в месяц, график 5/2. Жильё предоставляется. "
FINE = "1 | Требуются сборщики мебели | Нормально | указан оклад; работа понятна\nАГЕНТСТВО | нет | нет\nКОДЫ | нет"
bad, base, sent, asked, broken = 0, {}, [], [], {"db": False, "telegram": 0}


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
                base[c[1]] = c[2]
        elif c[0] == "INCR":
            base[c[1]] = int(base.get(c[1], 0)) + 1
            out.append(base[c[1]])
        elif c[0] in ("HSET", "HINCRBY"):
            row = base.setdefault(c[1], {})
            row[c[2]] = c[3] if c[0] == "HSET" else row.get(c[2], 0) + c[3]
            out.append(1)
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
bot.reply_to_contract, bot.pdf_ready = real, ready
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

print(f"Сбоев: {bad}")
sys.exit(bool(bad))
