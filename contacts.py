"""Сверка контактов: та ли почта и тот ли сайт у фирмы, которую называет объявление.

Реестр подтверждает, что фирма есть, но не что пишет именно она. Поэтому почта и ссылки из объявления сверяются
с адресами, которые фирма сама публикует (data/contacts.json). Модели ИИ в этом не участвуют. Чужой адрес не доказывает
обман, поэтому сверка может только убрать 🟢. Совпадение тоже не доказывает, кто пишет: адрес отправителя подделывают.
"""
import json
import re
from datetime import date, timedelta
from pathlib import Path

import simple

BOOK = json.loads((Path(__file__).parent / "data" / "contacts.json").read_text(encoding="utf-8"))
for f in BOOK["firms"]:
    f["words"] = re.compile(f["words"], re.I)

# общие площадки: по адресу страницы не видно, чья она
SHARED = ("facebook.com", "fb.com", "instagram.com", "linkedin.com", "tiktok.com", "youtube.com", "youtu.be", "twitter.com", "x.com", "vk.com", "ok.ru",
          "t.me", "telegram.me", "wa.me", "whatsapp.com", "viber.com", "imo.im")
ENDS = "com|org|net|uk|eu|info|biz|site|online|shop|store|work|jobs|top|xyz|club|live|pro|app|page|dev|link|me|ru|ua|tj|uz|kg|kz|by|pl|lt|lv|ee|de|cz|sk|ro|bg|in|co|io"
HOST = r"(?:[\w-]{1,63}\.){1,6}[^\W\d_]{2,20}"  # длина ограничена, иначе длинный повтор надолго занимает бота
MAIL = re.compile(rf"(?:[\w+-]\s?@\s?|\[почта на )({HOST})", re.I)
LINK = re.compile(r"\bhttps?://([^\s/?#]{1,300})", re.I)
BARE = re.compile(rf"(?<![\w@./-])((?:[\w-]{{1,63}}\.){{1,6}}(?:{ENDS}))(?![\w@-]|\.\w)", re.I)
ADDRESS = re.compile(rf"(?<!\S)\S{{0,200}}@\S{{0,200}}|https?://\S{{1,300}}|(?<![\w-]){HOST}", re.I)
CYRILLIC = str.maketrans("аеорсухкмтвнпіј", "aeopcyxkmtbhnij")


def hosts(ad):
    """Адреса в том порядке, в каком они стоят в объявлении."""
    found = [(m.start(), m[1]) for m in MAIL.finditer(ad)]
    found += [(m.start(), m[1].rpartition("@")[2].partition(":")[0]) for m in LINK.finditer(ad)]  # https://настоящий@чужой ведёт на чужой
    found += [(m.start(), m[1]) for m in BARE.finditer(ad)]
    return list(dict.fromkeys(h for h in (host.lower().strip(".").removeprefix("www.") for _, host in sorted(found)) if "." in h))


def under(host, names):
    return any(host == n or host.endswith("." + n) for n in names)


def far(a, b):
    """Сколько букв нужно изменить, чтобы из одного слова получилось другое."""
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        last, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            last, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, last + (x != y))
    return row[-1]


def like(host, firm):
    """Чужой адрес похож на настоящий: лишняя буква, другое окончание, название внутри чужого адреса, русская буква вместо латинской."""
    host = host.translate(CYRILLIC)
    if under(host, firm["own"]):
        return True  # настоящий адрес сюда не попадает, значит, в нём русские буквы
    parts = [p.replace("-", "") for p in host.split(".")[:-1]]
    for own in firm["own"]:
        core = own.split(".")[0].replace("-", "")
        if any(core in p or (len(p) > 4 and far(p, core) <= (2 if len(core) > 8 else 1)) for p in parts):
            return True
    return False


def fresh(today=None):
    return (today or date.today()) <= date.fromisoformat(BOOK["checked"]) + timedelta(days=BOOK["days"])


def find(ad, country, site=None):
    """[(фирма, что нашли, адрес)]. Что нашли: own - её адрес, agent - её агент, like - похож на её адрес, other - адреса нет в нашем списке,
    none - почты и ссылок в объявлении нет. site - сайт, который человек прислал ссылкой."""
    seen, found = ([site] if site else []) + hosts(ad), []
    words = ADDRESS.sub(" ", ad)
    named, rare = [f for f in BOOK["firms"] if f["words"].search(words)], [f for f in BOOK["firms"] if not f.get("common")]
    # Concordia и Pro-Force есть и в других странах, а сайт с почти таким же названием, как у остальных, говорит сам за себя
    if (country or simple.country(ad)) != BOOK["country"] and not (site and any(like(site, f) or under(site, f["own"]) for f in named + rare)):
        return []
    for host in seen:
        if under(host, BOOK["state"]) or under(host, SHARED):
            continue
        firm, what = next(((f, k) for f in BOOK["firms"] for k, names in (("own", f["own"]), ("agent", f.get("agents", ()))) if under(host, names)), (None, None))
        if not firm:
            firm, what = next(((f, "like") for f in named + rare if like(host, f)), (None, None))
        if not firm and len(named) == 1:  # если фирм несколько, неясно, чей это должен быть адрес
            firm, what = named[0], "other"
        if firm:
            found.append((firm, what, host))
    found += [(f, "none", None) for f in named if not any(f is x for x, _, _ in found)]
    return sorted(found, key=lambda x: ("like", "other", "agent", "own", "none").index(x[1]))[:2]


def stricter(found):
    return fresh() and any(what in ("like", "other") for _, what, _ in found)
