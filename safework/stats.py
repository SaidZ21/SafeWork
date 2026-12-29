"""Анонимный счётчик: сколько людей пользуется ботом и какие ответы они получают. Здесь же память готовых оценок,
копии открытых реестров и короткая память разговора.

Счётчик не сохраняет тексты, имена и номера чатов. Люди считаются через HyperLogLog в Redis: база хранит
только отпечаток для подсчёта уникальных посетителей, восстановить из него людей нельзя. Поэтому число
людей приблизительное, обычно с точностью около 1%.

Нужна база Redis с доступом по REST (Upstash). Без неё бот работает как обычно, просто ничего не считает.
"""
import base64
import calendar
import hashlib
import hmac
import json
import os
import re
import sys
import threading
import time
import urllib.request
import zlib

DAY = 24 * 3600
KEEP = 90 * DAY           # подневная статистика удаляется через 90 дней
OFFSET = 5 * 3600         # сутки считаются по Душанбе
VERDICTS = {"🔴": "red", "🟡": "yellow", "🟢": "green"}
DAY_MONEY = 0.5           # больше этого бот за сутки на платный Gemini не тратит, в долларах


def database():
    """(адрес, ключ) базы из переменных окружения или None. Vercel может добавить к именам свою приставку."""
    for end in ("KV_REST_API", "REDIS_REST"):
        for name, url in os.environ.items():
            if name.endswith(end + "_URL") and url.startswith("https://"):
                token = os.environ.get(name[:-3] + "TOKEN")
                if token:
                    return url.rstrip("/"), token
    return None


# что помнится о разговоре и сколько секунд. Телефоны, почта, карты и паспорта скрыты до записи, /forget удаляет всё сразу
# talk - обычный разговор, private - разговор, пока помнится договор: его видит только Gemini
MEMORY = {"talk": 3600, "private": 3600, "ad": 7 * DAY, "contract": 3600}


def owner():
    return os.environ.get("OWNER_ID", "").strip()


def run(commands, timeout=4):
    from . import bot
    url, token = database()
    rows = bot.post_json(url + "/pipeline", commands, {"Authorization": "Bearer " + token},
                         timeout=timeout, what="счётчик", retry=False)
    if any("error" in r for r in rows):
        raise bot.BotError("счётчик: база вернула ошибку")
    return [r["result"] for r in rows]


def state():
    """Состояние счётчика для служебной страницы, без цифр."""
    if not database():
        return "выключен, база не подключена"
    try:
        run([["PFCOUNT", "sw:people"]])
    except Exception:
        return "база не отвечает"
    return "работает" if owner() else "работает, владелец не указан"


def day(shift=0):
    return time.strftime("%Y-%m-%d", time.gmtime(time.time() + OFFSET - shift * DAY))


def kind(answer):
    """Вердикт по заголовку ответа. Для обычного разговора - talk."""
    found = re.search("^(🔴|🟡|🟢)", answer[:600], re.M)
    return VERDICTS[found.group(1)] if found else "talk"


def fingerprint(chat_id):
    """Вместо номера чата в базе лежит его отпечаток: без токена бота номер по нему не узнать."""
    return hmac.new(os.environ.get("TELEGRAM_TOKEN", "").encode(), str(chat_id).encode(), hashlib.sha256).hexdigest()


def names(chat_id):
    return [f"sw:{name}:{fingerprint(chat_id)}" for name in MEMORY]


# Redis выполняет это одним действием: если номер разговора уже другой, не пишется ничего
KEEP_IF_SAME = """if (redis.call('GET', KEYS[1]) or '0') ~= ARGV[1] then return 0 end
for i = 2, #KEYS do redis.call('SET', KEYS[i], ARGV[2 * i - 2], 'EX', ARGV[2 * i - 1]) end
return 1"""


def keep(chat_id, epoch=0, **items):
    """Запоминает части разговора, см. MEMORY. Сбой базы не мешает боту. epoch - номер разговора из kept():
    если за время проверки человек нажал /forget, номер стал другим, и старое уже не записывается."""
    if not database():
        return
    who = fingerprint(chat_id)
    keys = ["sw:epoch:" + who] + [f"sw:{name}:{who}" for name in items]
    values = [x for name, value in items.items() for x in (json.dumps(value, ensure_ascii=False), str(MEMORY[name]))]
    try:
        run([["EVAL", KEEP_IF_SAME, str(len(keys)), *keys, str(epoch), *values]], timeout=3)
    except Exception as e:
        print(f"память разговора: {e.__class__.__name__}", file=sys.stderr)


def kept(chat_id):
    """Словарь с частями разговора (чего нет, то None) и его номером epoch. None, если базы нет или она не ответила."""
    if not database():
        return None
    try:
        *found, epoch = run([["MGET"] + names(chat_id) + ["sw:epoch:" + fingerprint(chat_id)]], timeout=3)[0]
        return {**{name: json.loads(value) if value else None for name, value in zip(MEMORY, found)}, "epoch": int(epoch or 0)}
    except Exception as e:
        print(f"память разговора: {e.__class__.__name__}", file=sys.stderr)
        return None


def forget(chat_id):
    """Удаляет всё, что помнится о разговоре. False, если база не ответила."""
    if not database():
        with _albums_lock:
            for key, (_, items) in _albums.items():
                if key.startswith(f"sw:album:{fingerprint(chat_id)}:"):
                    items.clear()
        return True
    try:
        who = fingerprint(chat_id)
        epoch, albums = "sw:epoch:" + who, "sw:albums:" + who
        found = run([["INCR", epoch], ["EXPIRE", epoch, DAY], ["DEL", "sw:out:" + who] + names(chat_id), ["SMEMBERS", albums]], timeout=5)[-1]
        if found:  # альбомы, которые бот собирает прямо сейчас
            run([["DEL", *found, albums]], timeout=5)
        return True
    except Exception as e:
        print(f"память разговора: {e.__class__.__name__}", file=sys.stderr)
        return False


def reserve(chat_id, message_id, what, per_person, per_day):
    """Место для одного платного запроса, до самого запроса: ok, person, all, again (по этому сообщению всё уже сделано),
    busy (им занят другой сервер) или down. what - pdf или compare, у них разные счётчики."""
    who, today = fingerprint(chat_id), f"sw:{what}:{day()}"
    try:
        first, state = run([["SET", f"sw:{what}:{who}:{message_id}", "busy", "NX", "EX", WORKS], ["GET", f"sw:{what}:{who}:{message_id}"]])
        if first != "OK":
            return "busy" if state in ("busy", None) else "again"
        mine = run([["INCR", f"{today}:{who}"], ["EXPIRE", f"{today}:{who}", DAY]])[0]
        if int(mine) > per_person and str(chat_id) != owner():
            return "person"  # такая попытка не занимает место в общем лимите
        return "all" if int(run([["INCR", today], ["EXPIRE", today, DAY]])[0]) > per_day else "ok"
    except Exception as e:
        print(f"лимит {what}: {e.__class__.__name__}", file=sys.stderr)
        return "down"


def settled(chat_id, message_id, what):
    """Платная проверка закончилась. Если сервер упал раньше, отметки не будет, и повтор от Telegram сможет начать заново."""
    try:
        run([["SET", f"sw:{what}:{fingerprint(chat_id)}:{message_id}", "done", "EX", DAY]], timeout=3)
    except Exception as e:
        print(f"лимит {what}: {e.__class__.__name__}", file=sys.stderr)


OUT = 3600  # сколько секунд хранится готовый, но не доставленный ответ


PUT_IF_SAME = """if (redis.call('GET', KEYS[1]) or '0') ~= ARGV[1] then return 0 end
redis.call('HSET', KEYS[2], ARGV[2], ARGV[3])
redis.call('EXPIRE', KEYS[2], ARGV[4])
return 1"""


def put_out(chat_id, epoch, message_id, parts, markup, waits, again=False):
    """Ответ готов, но Telegram его не принял. Отдадим позже, второй раз договор не проверяем. waits - Telegram сам это сообщение
    не повторит (альбом), поэтому ответ уйдёт вместе со следующим сообщением человека.
    again - этот ответ уже посчитан. epoch - номер разговора из kept(): после /forget ничего не записывается."""
    if not database():
        return False
    who = fingerprint(chat_id)
    try:
        saved = json.dumps([parts, markup, waits], ensure_ascii=False)
        run([["EVAL", PUT_IF_SAME, "2", "sw:epoch:" + who, "sw:out:" + who, str(epoch), str(message_id), saved, str(OUT)]] +
            ([] if again else [["HINCRBY", "sw:total", "lost", 1], ["HINCRBY", "sw:day:" + day(), "lost", 1]]), timeout=3)
        return True
    except Exception as e:
        print(f"неотправленное: {e.__class__.__name__}", file=sys.stderr)
        return False


def take_out(chat_id, message_id, only_mine=False):
    """(ответ на это сообщение или None, [ответы на прежние альбомы]). Каждый - (номер сообщения, части, кнопки). Взятое из базы удаляется."""
    if not database():
        return None, []
    key, mine, older = "sw:out:" + fingerprint(chat_id), None, []
    try:
        rows = run([["HGETALL", key]], timeout=3)[0] or []
        for number, saved in zip(rows[::2], rows[1::2]):
            parts, markup, waits = json.loads(saved)
            if number == str(message_id):
                mine = (number, parts, markup)
            elif waits and not only_mine:
                older.append((number, parts, markup))
        taken = ([mine] if mine else []) + older
        if taken:  # второй сервер мог взять тот же ответ: отправит тот, кто успел удалить
            gone = run([["HDEL", key, number] for number, _, _ in taken], timeout=3)
            left = {number for (number, _, _), ok in zip(taken, gone) if ok}
            mine, older = mine if mine and mine[0] in left else None, [x for x in older if x[0] in left]
        return mine, older
    except Exception as e:
        print(f"неотправленное: {e.__class__.__name__}", file=sys.stderr)
        return None, []


def checks_today(chat_id):
    """Сколько сообщений человек прислал моделям за сутки, вместе с этим. 0, если базы нет: сбой базы не должен никому мешать."""
    if not database() or str(chat_id) == owner():
        return 0
    key = f"sw:asks:{day()}:{fingerprint(chat_id)}"
    try:
        return int(run([["INCR", key], ["EXPIRE", key, DAY]], timeout=3)[0])
    except Exception as e:
        print(f"лимит в сутки: {e.__class__.__name__}", file=sys.stderr)
        return 0


# Фото альбома приходят отдельными сообщениями. Здесь лежат их номера и подписи, пока бот собирает альбом, не дольше двух минут
ALBUM_ADD = """if redis.call('SADD', KEYS[2], ARGV[1]) == 0 then return 0 end
redis.call('EXPIRE', KEYS[2], 3600)
local n = redis.call('RPUSH', KEYS[1], ARGV[2])
redis.call('EXPIRE', KEYS[1], 120)
redis.call('SADD', KEYS[3], KEYS[1])
redis.call('EXPIRE', KEYS[3], 120)
return n"""
ALBUM_TAKE = "local all = redis.call('LRANGE', KEYS[1], 0, -1) redis.call('DEL', KEYS[1]) return all"
_albums, _albums_lock = {}, threading.Lock()  # то же самое в памяти, когда базы нет


def album_add(chat_id, group, item):
    """Каким по счёту легло фото: 1 - первое, 0 - это сообщение уже приходило. None, если база не ответила."""
    key = f"sw:album:{fingerprint(chat_id)}:{group}"
    if not database():
        with _albums_lock:
            seen, items = _albums.setdefault(key, (set(), []))
            if item["id"] in seen:
                return 0
            seen.add(item["id"])
            items.append(item)
            return len(items)
    try:
        return int(run([["EVAL", ALBUM_ADD, "3", key, key + ":seen", "sw:albums:" + fingerprint(chat_id), str(item["id"]), json.dumps(item, ensure_ascii=False)]])[0])
    except Exception as e:
        print(f"альбом: {e.__class__.__name__}", file=sys.stderr)
        return None


def album_size(chat_id, group):
    key = f"sw:album:{fingerprint(chat_id)}:{group}"
    if not database():
        return len(_albums[key][1])
    try:
        return int(run([["LLEN", key]])[0])
    except Exception:
        return 0


def album_take(chat_id, group):
    """Все собранные фото по порядку. После этого альбом пуст, и опоздавшее фото проверится само по себе."""
    key = f"sw:album:{fingerprint(chat_id)}:{group}"
    if not database():
        with _albums_lock:
            found, _albums[key][1][:] = list(_albums[key][1]), []
            for old in list(_albums)[:-200]:
                del _albums[old]
    else:
        found = [json.loads(x) for x in run([["EVAL", ALBUM_TAKE, "1", key]])[0]]
    return sorted(found, key=lambda item: item["id"])


def count(chat_id, answer, linked=False, contract=False):
    """Добавляет одно обращение. Сообщения владельца не считаются. Сбой счётчика не мешает боту."""
    if not database() or str(chat_id) == owner():
        return
    person = fingerprint(chat_id)
    today = day()
    commands = [["PFADD", "sw:people", person], ["PFADD", "sw:people:" + today, person],
                ["EXPIRE", "sw:people:" + today, KEEP], ["EXPIRE", "sw:day:" + today, KEEP]]
    for field in ["all", "contract" if contract else kind(answer)] + (["link"] if linked else []):
        commands[:0] = [["HINCRBY", "sw:total", field, 1], ["HINCRBY", "sw:day:" + today, field, 1]]
    try:
        run(commands)
    except Exception as e:
        print(f"счётчик: {e.__class__.__name__}", file=sys.stderr)


def vote(chat_id, value):
    """Нажатие «Помогло» (up) или «Не помогло» (down). Хранится только число нажатий."""
    if not database() or str(chat_id) == owner():
        return
    try:
        run([["HINCRBY", "sw:total", value, 1], ["HINCRBY", "sw:day:" + day(), value, 1]])
    except Exception as e:
        print(f"счётчик: {e.__class__.__name__}", file=sys.stderr)


def recall(key):
    """(готовая оценка объявления по отпечатку, сколько секунд ей ещё верить) или (None, 0)."""
    if not database():
        return None, 0
    try:
        answer, left = run([["GET", "sw:ad:" + key], ["TTL", "sw:ad:" + key]], timeout=3)
        return answer, max(0, left or 0)
    except Exception as e:
        print(f"память ответов: {e.__class__.__name__}", file=sys.stderr)
        return None, 0


def remember(key, answer, days, again=False):
    """Запоминает оценку и возвращает ту, что теперь в базе. Если то же объявление в ту же секунду проверил другой сервер, верной
    считается первая оценка: два человека не должны получить разные ответы. again - прежняя запись не читается, её надо заменить."""
    if not database():
        return answer
    try:
        return run([["SET", "sw:ad:" + key, answer, *([] if again else ["NX"]), "EX", days * DAY], ["GET", "sw:ad:" + key]], timeout=3)[1] or answer
    except Exception as e:
        print(f"память ответов: {e.__class__.__name__}", file=sys.stderr)
        return answer


BUSY, DONE = 320, DAY  # сервер работает над сообщением не дольше 300 секунд
WORKS = 300            # столько же держится место под платный запрос: меньше BUSY, чтобы повтор после падения сервера уже мог его занять


def claim(update_id):
    """Можно ли браться за сообщение: new, busy (им занят другой сервер), done (уже отвечено) или None, если база не ответила.
    Telegram присылает сообщение повторно, когда ответ задержался, и повтор может попасть на другой сервер."""
    if not database():
        return None
    try:
        first, state = run([["SET", f"sw:upd:{update_id}", "busy", "NX", "EX", BUSY], ["GET", f"sw:upd:{update_id}"]], timeout=3)
        return "new" if first == "OK" else "done" if state == "done" else "busy"
    except Exception as e:
        print(f"повторы: {e.__class__.__name__}", file=sys.stderr)
        return None


def finish(update_id, answered):
    """Отмечает, что на сообщение ответили. Если ответ не ушёл, отметка снимается, и Telegram пришлёт его ещё раз."""
    if not database():
        return
    try:
        run([["SET", f"sw:upd:{update_id}", "done", "EX", DONE] if answered else ["DEL", f"sw:upd:{update_id}"]], timeout=3)
    except Exception as e:
        print(f"повторы: {e.__class__.__name__}", file=sys.stderr)


def days_since(when):
    """Сколько дней прошло с даты вида 2026-12-24."""
    return round((calendar.timegm(time.strptime(day(), "%Y-%m-%d")) - calendar.timegm(time.strptime(when, "%Y-%m-%d"))) / DAY)


def save_copy(country, date, rows):
    """Реестр ответил: запоминаем день и, если переданы строки, копию на случай сбоя. Не чаще раза в сутки."""
    if not database():
        return
    try:
        if run([["GET", f"sw:reg:{country}:day"]], timeout=5)[0] == day():
            return
        commands = [["SET", f"sw:reg:{country}:day", day()], ["DEL", f"sw:reg:{country}:down", f"sw:reg:{country}:told"]]
        if rows:
            packed = base64.b64encode(zlib.compress(json.dumps([day(), date, rows], ensure_ascii=False).encode(), 9)).decode()
            commands[:0] = [["SET", f"sw:reg:{country}", packed]]
        run(commands, timeout=20)
    except Exception as e:
        print(f"копия реестра {country}: {e.__class__.__name__}", file=sys.stderr)


def registry_failed(country):
    """Реестр не ответил. Возвращает, сколько дней подряд он молчит."""
    if not database():
        return 0
    try:
        return days_since(run([["SET", f"sw:reg:{country}:down", day(), "NX"], ["GET", f"sw:reg:{country}:down"]])[1])
    except Exception as e:
        print(f"реестр {country}: {e.__class__.__name__}", file=sys.stderr)
        return 0


def once(key, days):
    """True только один раз за столько дней."""
    try:
        return run([["SET", key, "1", "NX", "EX", int(days * DAY)]])[0] == "OK"
    except Exception:
        return False


def may_refresh():
    """Страница обновления реестров открыта всем, поэтому работает не чаще раза в час."""
    return database() is not None and once("sw:reg:try", 1 / 24)


def read_copy(country):
    """(день загрузки, дата данных, строки) или None."""
    if not database():
        return None
    try:
        packed = run([["GET", f"sw:reg:{country}"]], timeout=20)[0]
        return tuple(json.loads(zlib.decompress(base64.b64decode(packed)))) if packed else None
    except Exception as e:
        print(f"копия реестра {country}: {e.__class__.__name__}", file=sys.stderr)
        return None


def spent():
    """Сколько бот потратил сегодня на платный Gemini, в долларах."""
    return max(0.0, float(run([["GET", "sw:money:" + day()]], timeout=3)[0] or 0))


def can_spend(most=0):
    """Хватит ли сегодня денег на запрос ценой до most. None, если база не отвечает: тогда деньги лучше не тратить.
    Без базы расходы не посчитать, поэтому платных запросов нет."""
    if not database():
        return False
    try:
        return spent() + (most or 1e-6) <= DAY_MONEY + 1e-9  # точно столько же, сколько разрешает take
    except Exception as e:
        print(f"расходы: {e.__class__.__name__}", file=sys.stderr)
        return None


def take(most):
    """Занимает деньги до запроса: иначе несколько запросов сразу вместе вышли бы за лимит.
    Возвращает запись, которую потом закроет settle, или None, если денег не хватает или база не отвечает."""
    if not database():
        return None
    key = "sw:money:" + day()
    try:
        total = float(run([["INCRBYFLOAT", key, f"{most:.6f}"], ["EXPIRE", key, 2 * DAY]], timeout=3)[0])
    except Exception as e:
        print(f"расходы: {e.__class__.__name__}", file=sys.stderr)
        return None
    if total <= DAY_MONEY + 1e-9:
        return key, most
    settle((key, most), 0)
    return None


def settle(taken, cost):
    """Вместо занятых денег записывает настоящую цену. Если сервис её не назвал, остаётся всё, что заняли."""
    key, most = taken
    if not isinstance(cost, (int, float)):
        return
    try:
        run([["INCRBYFLOAT", key, f"{cost - most:.6f}"]], timeout=3)
    except Exception as e:
        print(f"расходы: {e.__class__.__name__}", file=sys.stderr)


def money():
    """Расходы на платный Gemini для владельца. Пустая строка, если ключа OpenRouter нет."""
    from . import bot
    for address, key, _ in bot.paid_gemini():
        lines = ["ПЛАТНЫЙ GEMINI"]
        try:
            lines.append(f"Сегодня: ${spent():.2f} из ${DAY_MONEY:.2f}")
            with urllib.request.urlopen(urllib.request.Request(address + "/key", headers={"Authorization": "Bearer " + key}), timeout=5) as r:
                lines.append(f"Всего по ключу: ${json.load(r)['data']['usage']:.2f}")
        except Exception as e:
            print(f"расходы: {e.__class__.__name__}", file=sys.stderr)
            lines.append("Не получилось узнать все расходы")
        return "\n".join(lines)
    return ""


def report(chat_id):
    """Ответ на /stats."""
    if not owner() or str(chat_id) != owner():
        return f"Статистику видит только владелец бота. Ваш номер в Telegram: {chat_id}"
    if not database():
        return "База для счётчика ещё не подключена."
    week = [day(i) for i in range(7)]
    total, today, people, people_today, people_week = run([
        ["HGETALL", "sw:total"], ["HGETALL", "sw:day:" + week[0]], ["PFCOUNT", "sw:people"],
        ["PFCOUNT", "sw:people:" + week[0]], ["PFCOUNT"] + ["sw:people:" + d for d in week]], timeout=10)

    def block(title, rows, count):
        n = {k: int(v) for k, v in zip(rows[::2], rows[1::2])}
        checks = sum(n.get(v, 0) for v in VERDICTS.values())
        return (f"{title}\nЛюдей: {count}\nСообщений: {n.get('all', 0)}\nПроверок объявлений: {checks}\n"
                f"🔴 {n.get('red', 0)}  🟡 {n.get('yellow', 0)}  🟢 {n.get('green', 0)}\nПо ссылке: {n.get('link', 0)}\n"
                f"Договоров: {n.get('contract', 0)}\n"
                f"👍 {n.get('up', 0)}  👎 {n.get('down', 0)}" + (f"\nОтветов, которые Telegram не принял сразу: {n['lost']}" if n.get("lost") else ""))
    from . import bot
    names = bot.registry.AUTO
    marks = run([["MGET"] + [f"sw:reg:{c}:{end}" for c in names for end in ("day", "down")]], timeout=5)[0]
    registries = []
    for c, ok, down in zip(names, marks[::2], marks[1::2]):
        dot = [".".join(reversed(d.split("-"))) if d else "" for d in (ok, down)]
        registries.append(f"{bot.FLAGS[c]} " + (f"скачан {dot[0]}" if ok else "ещё не скачан") + (f", не отвечает с {dot[1]}" if down else ""))
    return "\n\n".join(filter(None, [block("ВСЕГО", total or [], people), block("СЕГОДНЯ", today or [], people_today),
                                     f"Людей за 7 дней: {people_week}", money(), "РЕЕСТРЫ\n" + "\n".join(registries),
                                     "Ваши собственные сообщения не считаются."]))
