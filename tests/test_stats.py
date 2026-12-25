"""Проверка счётчика на базе-заглушке, без интернета и ключей: python tests/test_stats.py"""
import io
import json
import os
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
for name in list(os.environ):
    if name.endswith(("REST_API_URL", "REDIS_REST_URL")):
        del os.environ[name]
os.environ.update(TELEGRAM_TOKEN="test", OWNER_ID="1")
import bot
import stats

people, numbers, sent, broken = defaultdict(set), defaultdict(lambda: defaultdict(int)), [], []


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
        out.append({"result": {"PFCOUNT": lambda: len(set().union(*(people[k] for k in a))),
                               "MGET": lambda: [None] * len(a),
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
    check("посторонний на /stats видит обычное приветствие", bot.reply_to("/stats", 777001)[0].startswith(bot.START))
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
    answer = {"usage": 1.234, "usage_daily": 0.2, "limit_remaining": None}
    check("расходы без лимита", "Сегодня: $0.20\nВсего: $1.23\n\nРЕЕСТРЫ" in stats.report(1))
    answer["limit_remaining"] = 3.766
    check("расходы с лимитом", "Всего: $1.23\nДо лимита ключа: $3.77" in stats.report(1))
    check("расходы спрошены по адресу ключа", asked[0] == ("https://openrouter.ai/api/v1/key", "Bearer O"))
    answer = None
    check("расходы не узнать: отчёт всё равно есть", "Не получилось узнать расходы" in stats.report(1) and "Людей: 2" in stats.report(1))
    stats.urllib.request.urlopen = real
    del os.environ["OPENROUTER_API_KEY"]
    broken.append(1)
    stats.count(777009, "ответ")
    check("сбой базы не мешает боту", True)
    print("\n" + text + f"\n\nСбоев: {len(bad)}")
    return not bad


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
