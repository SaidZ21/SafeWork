"""Проверка счётчика на базе-заглушке, без интернета и ключей: python tests/test_stats.py"""
import io
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
for name in list(os.environ):
    if name.endswith(("REST_API_URL", "REDIS_REST_URL")):
        del os.environ[name]
os.environ.update(TELEGRAM_TOKEN="test", OWNER_ID="1")
from safework import bot
from safework import stats

people, numbers, sent, broken = defaultdict(set), defaultdict(lambda: defaultdict(int)), [], []
values = {}


def fake_base(url, commands, headers=None, **_):
    if broken:
        raise bot.BotError("нет связи")
    sent.append(json.dumps(commands, ensure_ascii=False))
    out = []
    for name, *a in commands:
        if name == "PFADD":
            people[a[0]].add(a[1])
        elif name == "HINCRBY":
            numbers[a[0]][a[1]] += a[2]
        elif name == "INCRBYFLOAT":
            values[a[0]] = str(float(values.get(a[0], 0)) + float(a[1]))
            out.append({"result": values[a[0]]})
            continue
        out.append({"result": {"PFCOUNT": lambda: len(set().union(*(people[k] for k in a))),
                               "MGET": lambda: [None] * len(a), "GET": lambda: values.get(a[0]),
                               "HGETALL": lambda: [str(x) for kv in numbers[a[0]].items() for x in kv]}.get(name, lambda: 1)()})
    return out


def main():
    bad = []

    def check(name, ok):
        print("ОК  " if ok else "СБОЙ", name)
        bad.extend([] if ok else [name])

    bot.post_json = fake_base
    stats.count(777001, "🔴 Есть признаки обмана")
    check("без базы ничего не отправляется", not sent)
    os.environ.update(MY_KV_REST_API_URL="https://db.test", MY_KV_REST_API_TOKEN="x")
    bot.telegram = lambda *a, **k: {}
    bot.speaks_tajik = lambda *a: False
    check("посторонний на /stats видит обычное приветствие", bot.reply_to("/stats", 777001)[0].startswith(bot.start(False)))
    check("владелец на /stats видит отчёт", "Людей: 0" in bot.reply_to("/stats", 1)[0])
    sent.clear()
    bot.reply_to = lambda text, chat_id, question="": (
        {"а": "🔴 Есть признаки обмана\nСекретный текст", "б": "🟢 Признаков обмана НЕ обнаружено"}.get(text, "Прочитал страницу\n\n🟡 Не всё понятно, сначала уточните"
         if "http" in text else "Привет, Алишер"), None)
    for person, text in [(777001, "а"), (777001, "б"), (777002, "https://t.me/job/15"), (777002, "салом"), (1, "а"), (777003, "/stats")]:
        bot.handle({"chat": {"id": person}, "text": text})
    total = numbers["sw:total"]
    check("вердикты и ссылки", dict(total) == {"all": 4, "red": 1, "green": 1, "yellow": 1, "talk": 1, "link": 1})
    check("два человека, владелец не считается", len(people["sw:people"]) == 2)
    check("в базу не уходят номера и тексты", not any(x in " ".join(sent) for x in ("777001", "777002", "Секретный", "Алишер", "t.me")))
    stats.vote(777001, "up")
    stats.vote(777002, "down")
    stats.vote(1, "up")
    check("оценки, владелец не считается", "👍 1  👎 1" in stats.report(1))
    text = stats.report(1)
    check("отчёт владельцу", "Людей: 2" in text and "Проверок объявлений: 3" in text and "Людей за 7 дней: 2" in text)
    check("чужому отчёт не виден", "Людей" not in stats.report(777001) and "777001" in stats.report(777001))
    check("расходов нет, пока нет ключа OpenRouter", "ПЛАТНЫЙ" not in text)
    os.environ["OPENROUTER_API_KEY"] = "O"
    asked = []

    def key_info(request, timeout=0):
        asked.append((request.full_url, request.get_header("Authorization")))
        return io.BytesIO(json.dumps({"data": answer}).encode())
    real, stats.urllib.request.urlopen = stats.urllib.request.urlopen, key_info
    answer = {"usage": 1.234}
    check("расходы видны владельцу", "Сегодня: $0.00 из $0.50\nВсего по ключу: $1.23\n\nРЕЕСТРЫ" in stats.report(1))
    check("расходы спрошены по адресу ключа", asked[0] == ("https://openrouter.ai/api/v1/key", "Bearer O"))
    pay = lambda cost: stats.settle(stats.take(0.05), cost)
    pay(0.004)
    pay(4.9e-06)
    check("цены складываются", abs(stats.spent() - 0.004005) < 1e-9 and stats.can_spend())
    pay(None)
    check("цена неизвестна: остаётся всё, что заняли", abs(stats.spent() - 0.054005) < 1e-9)
    check("деньги считаются по дням Душанбе", list(values) == ["sw:money:" + stats.day()])
    values.clear()
    pay(0.49)
    with ThreadPoolExecutor(4) as pool:
        taken = list(pool.map(lambda _: stats.take(0.01), range(4)))
    check("четыре запроса сразу: за лимит не выходим", sum(map(bool, taken)) == 1 and abs(stats.spent() - 0.5) < 1e-9)
    values["sw:money:" + stats.day()] = "0.45"
    check("ровно до лимита: проверка и запрос решают одинаково", stats.can_spend(0.05) and not stats.can_spend(0.051) and stats.take(0.051) is None and bool(stats.take(0.05)))
    check("отказ занятых денег не оставляет", stats.take(0.05) is None and abs(stats.spent() - 0.5) < 1e-9)
    check("лимит кончился", not stats.can_spend() and "Сегодня: $0.50 из $0.50" in stats.report(1))
    values.clear()
    check("новый день: снова можно", stats.can_spend())
    late = stats.take(0.05)
    today, stats.day = stats.day, lambda shift=0: "2099-01-01"
    stats.settle(late, 0.01)
    check("запрос через полночь записан во вчера", list(values) == [late[0]] and stats.spent() == 0)
    stats.day = today
    values.clear()
    answer = None
    check("расходы не узнать: отчёт всё равно есть", "Не получилось узнать все расходы" in stats.report(1) and "Людей: 2" in stats.report(1))
    stats.urllib.request.urlopen = real
    del os.environ["OPENROUTER_API_KEY"]
    broken.append(1)
    check("база не отвечает: деньги не тратим", not stats.can_spend())
    check("база не отвечает: запрос не уходит", stats.take(0.01) is None)
    stats.settle(("sw:money:x", 0.01), 1)
    stats.count(777009, "ответ")
    check("сбой базы не мешает боту", True)
    print("\n" + text + f"\n\nСбоев: {len(bad)}")
    return not bad


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
