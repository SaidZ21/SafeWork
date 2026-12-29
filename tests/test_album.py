"""Проверка альбомов: несколько скриншотов одного объявления получают один ответ. Telegram, модель и база подставные.

python tests/test_album.py
"""
import io
import json
import os
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parent / "api")]
for name in [n for n in os.environ if n.endswith(("KV_REST_API_URL", "REDIS_REST_URL"))]:
    del os.environ[name]
os.environ.update(TELEGRAM_TOKEN="T", GEMINI_PAID_KEY="G")
from safework import bot
import index

bad = []
FIRST = "Теплица в Норвегии, работа без опыта, зарплата 5000 евро в месяц, жильё и билеты бесплатно, график 5/2"
SECOND = "Оформление 300 евро, оплата с первой зарплаты. Поможем с рабочей визой за 10 дней, требуется загранпаспорт"
THIRD = "Набор заканчивается в пятницу. Писать в личные сообщения, компания Nordic Green Test"
DEAL = """ТРУДОВОЙ ДОГОВОР № 5
ООО «Пример», именуемое в дальнейшем «Работодатель», и Образцов Далер заключили договор.
1. Зарплата 2000 евро в месяц, график 5/2, жильё бесплатно.
2. При увольнении раньше срока работник выплачивает работодателю 1500 евро."""
DEAL_TJ = """ШАРТНОМАИ МЕҲНАТӢ
Корфармо: ҶДММ «Намуна». Корманд: Намунаев Далер.
1. Маош 3000 сомонӣ дар як моҳ. 2. Корманд ӯҳдадор аст, ки қоидаҳоро риоя кунад."""
sent, prompts, texts, slow = [], [], {}, [0]
lock = threading.Lock()


def check(name, got, want=True):
    if got != want:
        bad.append(name)
        print(f"СБОЙ {name}\n   получилось: {got!r}\n   нужно:      {want!r}")


def telegram(method, **p):
    if method == "sendMessage":
        with lock:
            sent.append((p["chat_id"], p["text"]))
    return {"file_path": p["file_id"]} if method == "getFile" else []


def model(prompt, queue=None, **k):
    if isinstance(prompt, list) and isinstance(prompt[-1]["content"], list):
        time.sleep(slow[0])
        name = bot.base64.b64decode(prompt[-1]["content"][1]["image_url"]["url"].split(",")[1]).decode()
        if texts[name] is None:
            raise bot.BotError("Языковая модель: ошибка 503")
        return texts[name]
    if isinstance(prompt, list):
        return "ОБЪЯВЛЕНИЕ"
    with lock:
        prompts.append(prompt)
    red = "300 евро" in prompt.rsplit("Теплица", 1)[-1]
    return "1 | Теплица | " + ("Подозрительно | плата за оформление\nАГЕНТСТВО | нет | нет\nКОДЫ | ПУЛ" if red else "Нормально | условия понятны\nАГЕНТСТВО | нет | нет\nКОДЫ | нет")


def redis():
    """База в памяти: столько команд, сколько нужно альбому."""
    data = {}

    def run(commands, timeout=4):
        out = []
        with lock:
            for name, *a in commands:
                if name == "EVAL" and a[0] == bot.stats.ALBUM_ADD:
                    _, _, key, seen, albums, number, item = a
                    if number in data.setdefault(seen, set()):
                        out.append(0)
                        continue
                    data[seen].add(number)
                    data.setdefault(key, []).append(item)
                    data.setdefault(albums, set()).add(key)
                    out.append(len(data[key]))
                elif name == "SMEMBERS":
                    out.append(list(data.get(a[0], ())))
                elif name == "DEL":
                    out.append(sum(data.pop(k, None) is not None for k in a))
                elif name == "EVAL" and a[0] == bot.stats.ALBUM_TAKE:
                    out.append(data.pop(a[2], []))
                elif name == "LLEN":
                    out.append(len(data.get(a[0], [])))
                elif name == "MGET":
                    out.append([None] * len(a))
                else:
                    out.append(None)
        return out
    return run


def photo(chat, number, name, group="g", **more):
    return {"chat": {"id": chat, "type": "private"}, "message_id": number, "photo": [{"file_id": name, "file_size": 9}],
            **({"media_group_id": group} if group else {}), **more}


def deliver(*messages, gap=0.0):
    sent.clear()
    prompts.clear()
    bot._checked.clear()
    threads = [threading.Thread(target=bot.handle, args=(m,)) for m in messages]
    for t in threads:
        t.start()
        time.sleep(gap)
    for t in threads:
        t.join()
    return [t for _, t in sent]


def cases(where):
    def same(name, got, want=True):
        check(f"{where}: {name}", got, want)
    texts.update(a=FIRST, b=SECOND, c=THIRD, blur="НЕЧЁТКО", part=FIRST + "\n[НЕЧЁТКО]\n[нечетко]", no="ПУСТО", doc="ДОКУМЕНТ", down=None)
    n = 1000 if where == "с базой" else 2000
    got = deliver(photo(n, 1, "a"), photo(n, 2, "b"), photo(n, 3, "c"))
    same("три фото, один ответ", len(got), 1)
    same("одна оценка на весь альбом", len(prompts), 1)
    same("в проверку попал весь текст", all(x in prompts[0] for x in (FIRST[:40], "300 евро", "Nordic Green Test")))
    same("оценка по всем фото", "🔴" in got[0] and got[0].startswith("Прочитал 3 фото как одно объявление"))
    got = deliver(photo(n + 1, 9, "c"), photo(n + 1, 8, "b"), photo(n + 1, 7, "a"))
    same("порядок по номеру сообщения", len(got) == 1 and prompts[0].index(FIRST[:40]) < prompts[0].index("300 евро") < prompts[0].index("Nordic Green"))
    got = deliver(photo(n + 2, 1, "a"), photo(n + 2, 2, "b"), photo(n + 2, 3, "c"), gap=.15)
    same("фото приходят по очереди", len(got) == 1 and "Прочитал 3 фото" in got[0])
    got = deliver(photo(n + 2, 3, "c"), photo(n + 2, 1, "a"))
    same("повтор от Telegram", got, [])
    got = deliver(photo(n + 3, 1, "a"), photo(n + 3, 2, "down"), photo(n + 3, 3, "no"))
    same("непрочитанное фото названо", len(got) == 1 and "Фото 2 прочитать не получилось, поэтому проверка неполная" in got[0] and "На фото 3 не нашёл текста" in got[0])
    same("не всё прочитано, зелёной оценки нет", "🟡" in got[0] and "🟢 Признаков" not in got[0] and bot.PART_NOTE in got[0] and bot.ADVICE["Проверить"] not in got[0])
    got = deliver(photo(n + 30, 1, "a"), photo(n + 30, 2, "blur"))
    same("размытое фото: зелёной оценки нет", len(got) == 1 and "Фото 2 нечёткое, поэтому проверка неполная" in got[0] and "🟡" in got[0] and "🟢 Признаков" not in got[0])
    got = deliver(photo(n + 31, 1, "part", None))
    same("размыта часть фото: зелёной оценки нет", len(got) == 1 and "Фото 1 нечёткое, поэтому проверка неполная" in got[0] and "🟡" in got[0] and "🟢 Признаков" not in got[0] and "ЧЁТКО]" not in got[0] + prompts[0])
    texts["all"] = "[НЕЧЁТКО]\n[НЕЧЁТКО]\n[НЕЧЁТКО]"
    same("размыто всё, ответ построчно", deliver(photo(n + 32, 1, "all", None)), [bot.PHOTO_ERRORS["blur"]])
    got = deliver(photo(n + 20, 1, "b"), photo(n + 20, 2, "down"))
    same("не всё прочитано, красная оценка остаётся", len(got) == 1 and "🔴" in got[0] and bot.PART_NOTE not in got[0])
    got = deliver(photo(n + 21, 1, "a"), photo(n + 21, 2, "no"))
    same("картинка без текста оценку не меняет", len(got) == 1 and "🟢" in got[0])
    got = deliver(photo(n + 22, 1, "down", None, caption=FIRST))
    same("подпись есть, фото не прочиталось", len(got) == 1 and got[0].startswith(bot.ru.ONLY_CAPTION) and "🟡" in got[0] and "🟢 Признаков" not in got[0])
    got = deliver(photo(n + 23, 1, "no", None, caption=FIRST))
    same("подпись и картинка без текста", len(got) == 1 and "🟢" in got[0] and bot.ru.ONLY_CAPTION not in got[0])
    got = deliver(photo(n + 24, 1, "a", None))
    same("следующая проверка снова обычная", len(got) == 1 and "🟢" in got[0])
    # сама проверка договора по фото - в test_contract.py, здесь вместо неё пометка
    real, bot.reply_to_contract_photos = bot.reply_to_contract_photos, lambda pages, private, ad, tajik, *a: f"ДОГОВОР {len(pages)} {tajik}"
    texts.update(deal=DEAL, page="5. Работник обязан жить в общежитии.\n6. Подписи сторон", deal_tj=DEAL_TJ)
    same("договор на фото не оценивается как вакансия", (deliver(photo(n + 25, 1, "deal", None)), prompts), (["ДОГОВОР 1 False"], []))
    same("договор на двух фото", (deliver(photo(n + 27, 1, "deal"), photo(n + 27, 2, "page")), prompts), (["ДОГОВОР 2 False"], []))
    same("договор на таджикском", (deliver(photo(n + 28, 1, "deal_tj", None)), prompts), (["ДОГОВОР 1 True"], []))
    same("договор не запоминается", bot.recall(n + 27), [])
    bot.reply_to_contract_photos = real
    got = deliver(photo(n + 4, 1, "b"), photo(n + 4, 2, "doc"))
    same("паспорт среди фото", len(got) == 1 and "Фото 2 похоже на личный документ" in got[0] and "🔴" in got[0])
    same("ничего не прочиталось", deliver(photo(n + 5, 1, "no"), photo(n + 5, 2, "down")), [bot.PHOTO_ERRORS["bad"]])
    got = deliver(photo(n + 6, 1, "a"), photo(n + 6, 2, "b"), photo(n + 7, 1, "a"), photo(n + 7, 2, "c"))
    same("два человека сразу", sorted((c, "🔴" in t) for c, t in sent), [(n + 6, True), (n + 7, False)])
    got = deliver(photo(n + 8, 1, "a", "g1"), photo(n + 8, 2, "b", "g2"))
    same("два альбома одного человека", len(got), 2)
    got = deliver(photo(n + 9, 1, "a", None), photo(n + 9, 2, "b", None))
    same("отдельные фото проверяются отдельно", len(got) == 2 and all(t.startswith("Прочитал на фото") for t in got))
    got = deliver(photo(n + 10, 1, "a", caption="Это правда? Мой номер +992 900 111 222"), photo(n + 10, 2, "b"))
    same("подпись учтена, телефон скрыт", len(got) == 1 and "900 111" not in prompts[0])
    video = {"chat": {"id": n + 11, "type": "private"}, "media_group_id": "v", "video": {}}
    same("несколько видео, один ответ", len(deliver({**video, "message_id": 1}, {**video, "message_id": 2})), 1)
    got = deliver(photo(n + 12, 1, "a"), {**video, "chat": {"id": n + 12, "type": "private"}, "media_group_id": "g", "message_id": 2}, photo(n + 12, 3, "b"))
    same("видео среди фото", len(got) == 1 and "Прочитал 2 фото" in got[0])
    bot.set_lang(n + 13, "tj")
    got = deliver(photo(n + 13, 1, "a"), photo(n + 13, 2, "b"), photo(n + 13, 3, "down"))
    same("ответ на таджикском", len(got) == 1 and got[0].startswith("2 суратро ҳамчун як эълон хондам") and "Сурати 3-ро хонда натавонистам" in got[0])
    got = deliver(photo(n + 13, 11, "a", "h"), photo(n + 13, 12, "down", "h"))
    same("не всё прочитано, на таджикском", len(got) == 1 and "🟡" in got[0] and bot.tj.PART_NOTE in got[0] and bot.tj.TITLES["Нормально"] not in got[0])
    texts["six"] = "Шестое фото, его читать не нужно"
    got = deliver(*[photo(n + 14, i, "a" if i < 6 else "six") for i in range(1, 11)])
    same("десять фото, прочитаны первые пять", len(got) == 1 and "Прочитал 5 фото" in got[0] and "читаю до 5 фото, остальные не проверил" in got[0] and "Шестое" not in prompts[0])
    same("лимит сообщений", bot.allowed(n + 14) and len(bot._history[n + 14]), 6)
    got = deliver(*[photo(n + 17, i, x) for i, x in enumerate("abcab", 1)])
    same("ровно пять фото", len(got) == 1 and "Прочитал 5 фото" in got[0] and "остальные" not in got[0])
    texts["long"] = "Теплица в Норвегии, работа, зарплата 5000 евро. " + " ".join(f"Условие {i * 7919} хорошее." for i in range(300))
    got = deliver(*[photo(n + 15, i, "long") for i in (1, 2, 3)])
    same("слишком много текста", len(got) == 1 and "проверил только начало" in got[0])
    forget = threading.Timer(.25, bot.forget, (n + 18,))  # человек передумал, пока бот ждал остальные фото
    forget.start()
    same("после /forget собираемый альбом забыт", deliver(photo(n + 18, 1, "a"), photo(n + 18, 2, "b")), [])
    forget.join()
    same("следующий альбом после /forget проверяется", len(deliver(photo(n + 18, 3, "a", "h"), photo(n + 18, 4, "b", "h"))), 1)
    pdf = {"chat": {"id": n + 16, "type": "private"}, "media_group_id": "p", "document": {"file_id": "x", "mime_type": "application/pdf"}}
    same("договоры в PDF не склеиваются", bot.in_album(pdf), False)


class Socket(io.BytesIO):
    pass


def server():
    """Альбому сервер отвечает сразу, остальным сообщениям - после проверки. Иначе Telegram не пришлёт следующее фото."""
    log = []
    real, bot.handle = bot.handle, lambda m: log.append("проверка")

    class Request(index.handler):
        def __init__(self, update):
            body = json.dumps(update).encode()
            self.headers = {"X-Telegram-Bot-Api-Secret-Token": index.secret(), "Content-Length": str(len(body))}
            self.rfile, self.wfile = io.BytesIO(body), Socket()

        def answer(self, code, text):
            log.append(code)
    m = photo(1, 1, "a")
    Request({"update_id": 1, "message": m}).do_POST()
    check("сервер: альбом", log, [200, "проверка"])
    log.clear()
    Request({"update_id": 2, "message": photo(1, 2, "a", None)}).do_POST()
    check("сервер: одно фото", log, ["проверка", 200])
    log.clear()

    def broken(m):
        raise ValueError
    bot.handle = broken
    Request({"update_id": 3, "message": m}).do_POST()
    check("сервер: сбой в альбоме, один ответ", log, [200])
    bot.handle = real


def main():
    bot.telegram, bot.ask_model = telegram, model
    bot.urllib.request.urlopen = lambda url, timeout=0: Socket(url.rsplit("/", 1)[1].encode())
    bot.stats.count = lambda *a, **k: None
    bot.ALBUM_QUIET, bot.LIMIT_PER_HOUR = .5, 40
    real = bot.stats.database, bot.stats.run
    ready, bot.pdf_ready = bot.pdf_ready, lambda: True  # фото читает только платный Gemini, здесь он подставной
    cases("без базы")
    bot.stats.database, bot.stats.run = lambda: ("https://db", "t"), redis()
    cases("с базой")

    def down(*a, **k):
        raise bot.BotError("счётчик: нет связи")
    bot.stats.run = down
    old, sys.stderr = sys.stderr, io.StringIO()
    got = deliver(photo(3000, 1, "a"), photo(3000, 2, "b"))
    sys.stderr = old
    check("база не отвечает: каждое фото само по себе", len(got) == 2 and all(t.startswith("Прочитал на фото") for t in got))
    bot.stats.database, bot.stats.run = real
    server()
    print(f"\nСбоев: {len(bad)}")
    return not bad


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
