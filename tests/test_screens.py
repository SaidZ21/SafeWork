"""Что видит человек: каждый экран, каждая кнопка и каждый ответ на двух языках. Без интернета и ключей.

Telegram и модели подставные. Тест проходит все сочетания и ищет то, чего человек видеть не должен:
служебные слова, пустые места в тексте, обрезанные надписи, кнопки, которые ничего не делают.
Запуск: python tests/test_screens.py
"""
import html
import io
import itertools
import json
import os
import re
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.update(TELEGRAM_TOKEN="T", LLM_API_KEY="K", LLM_MODEL="first,second")
from safework import bot  # noqa: E402
from safework import check_registry as registry  # noqa: E402
from safework import links  # noqa: E402
from safework import simple  # noqa: E402
from safework import texts_tj as tj  # noqa: E402
from phrases import PHRASES  # noqa: E402

bad, count = [], 0
ASK, JUDGE, OPEN, READ = bot.ask_model, bot.judge, bot.open_link, bot.read_photo
# надписи записаны здесь ещё раз словами: если сравнивать с переменными бота, подмену текста не заметить
LABELS = {"ru": ("Правила для ", "👍 Помогло", "👎 Не помогло", "📤 Отправить другу"),
          "tj": ("Қоидаҳо барои ", "👍 Кӯмак кард", "👎 Кӯмак накард", "📤 Ба дӯст фиристодан")}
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
    if method == "getMe":
        return {"username": "SafeWorkTJ_bot"}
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
            check(f"{name}: метка кнопки", 0 < len(b.get("callback_data", "").encode()) <= 64 or b.get("url", "").startswith("https://t.me/share/url?url=https%3A%2F%2Ft.me%2FSafeWorkTJ_bot&text="), b)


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
        rules, up, down, friend = LABELS[lang]
        stop = verdict == "Подозрительно" and code in bot.STOP
        check(f"{name}: совет не откликаться", ((tj if lang == "tj" else bot.ru).ADVICE_STOP in p["text"]) == stop, p["text"])
        want = ([rules] if country != "нет" else []) + [up, down, friend]
        got = [b["text"] for r in rows for b in r]
        check(f"{name}: кнопки", len(got) == len(want) and all(w in g for w, g in zip(want, got)), got)
        for b in [b for r in rows for b in r if "url" not in b]:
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
    for name in ("TITLES", "ADVICE", "LINK_ERRORS", "PHOTO_ERRORS", "COUNTRY_NAMES", "REPORT", "SMALL_TALK", "CAREFUL", "PROBLEM"):
        check(f"тексты на двух языках: {name}", getattr(bot.ru, name).keys() == getattr(tj, name).keys())
    check("слова реестров на двух языках", bot.registry.WORDS.keys() == tj.REGISTRY_WORDS.keys())
    check("готовый ответ на каждую беду на двух языках", bot.READY.keys() == bot.TROUBLE_TJ.keys() and set(bot.TROUBLE_TJ.values()) <= tj.ANSWERS.keys())
    check("на каждое условие есть совет", {c for c, _ in simple.SIGNS + simple.MORE} == bot.ru.CAREFUL.keys())
    for c in bot.COUNTRY_INFO:
        check(f"справка {c}: дата и источник", all(re.search(r"(Проверено|Санҷида шуд) \d\d\.\d\d\.20\d\d\. (Источник|Манбаъ) \S", t[c]) for t in (bot.COUNTRY_INFO, tj.INFO)), bot.COUNTRY_INFO[c][-120:])
    check("тексты на двух языках: справки", bot.COUNTRY_INFO.keys() == tj.INFO.keys() == bot.FLAGS.keys() == bot.COUNTRY_OF.keys())


def troubles():
    """Сломалась страница, фото, модель или реестр: человек получает понятный ответ на своём языке."""
    def fail(error):
        def f(*a, **k):
            raise error
        return f
    for lang, texts in (("ru", bot.ru), ("tj", tj)):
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
            chat = next(_chat)
            bot._lang[chat] = lang
            bot.judge = lambda ad, c=c: f"1 | С | Нормально | понятно\nАГЕНТСТВО | Olden Job | {c}"
            for row in (None, [], ["OLDEN JOB LTD", *ROWS[c][0][1:]], ["BIG OLDEN JOB", *ROWS[c][0][1:]]):
                registers(**{c: row and [row] if row is not None else None})
                p = say(f"{lang} реестр {c} {row}", chat, text=AD[lang])
                check(f"{lang} реестр {c} {row}: про агентство сказано", "olden job" in p["text"].lower() or (row is None and texts.COUNTRY_NAMES[c][:4] in p["text"]) or c == "KR" and not row or c == "AE" and (not row or row[0] != "OLDEN JOB LTD"), p["text"])
        bot.judge = JUDGE


ROWS = {"NO": [["NORD CREW AS", "912345678", "Bergen", "Godkjent"], ["BAD CREW AS", "912345679", "Oslo", "Ikke godkjent"], ["WAIT CREW AS", "912345680", "Oslo", "Søknad under behandling"], ["ODD CREW AS", "912345681", "Oslo", "Ny status"]],
        "PL": [["OLDEN JOB SP. Z O.O.", "34180", "Gdańsk", "tak", ""], ["STOP JOB", "5", "Łódź", "tak", "zawieszona"], ["LOCAL JOB", "6", "Łódź", "nie", ""]],
        "UK": [["HOPS Labour Solutions Ltd", "Ross-on-Wye", "Seasonal Worker", "Temporary Worker (A rating)"], ["HOPS Labour Solutions Ltd", "Ross-on-Wye", "Skilled Worker", "Worker (A rating)"],
               ["BIG ORANGE MEDIA LTD", "Reigate", "Skilled Worker", "Worker (A rating)"]],
        "CZ": [["Práce Všem s.r.o.", "24269166", "", "valid"], ["Jan Novák", "", "", "valid"]],
        "LT": [["UAB „Šiaulių Darbas“", "306010666", "", "listed"]],
        "RU": [["НАДЁЖНЫЕ ЛЮДИ / НЛ", "9715399358", "", "valid"], ["СТАРЫЙ СКЛАД", "9715399359", "", "revoked"], ["ТИХИЙ СКЛАД", "9715399360", "", "paused"]],
        "SK": [["Trenkwalder a.s.", "35861169", "Bratislava", "valid"], ["Dom Job s.r.o.", "44382669", "", "agent"]],
        "LV": [["SIA \"7DRIVE\"", "44103123102", "Rīga", "valid"]], "HR": [["3ida employment d.o.o.", "", "Zagreb", "valid"], ["Stari Posao d.o.o.", "", "Split", "bankrupt"]],
        "RS": [["DEKRA OUTSOURCING", "20798033", "", "valid"], ["AT AFRICA LINK", "", "", "zakaz"]], "RO": [["WORK FORCE SRL", "19063522", "Bucureşti", "valid"]],
        "DE": [["Olden Personal GmbH & Co. KG", "", "Berlin, Dresden", "listed"], ["Randstad Deutschland GmbH & Co. KG", "", "Dresden", "listed"]],
        "AE": [["Maids Cc Domestic Workers Services", "", "https://mohre.gov.ae/en/services/approved-services-centers-new1/maids-cc-domestic-workers-services", "domestic"]],
        "KR": [["하나인력", "Хана инрёк", "Ансан, Сеул, Пусан", "korea", 40], ["Crimson Jobs", "", "Сеул", "korea", 1], ["조은건설인력", "Чоынгонсоль инрёк", "Ульджин", "korea", 1]]}


REAL_LOAD = dict(registry.LOAD)
REAL_SLOW = bot.SLOW
REAL_SPARE, bot.spare_copy = bot.spare_copy, lambda country: None  # копия из проекта проверяется отдельно


def excel(*sheets):
    """Настоящий, только маленький файл .xlsx: листы, в них строки, в строках {столбец: текст}."""
    words, out = [], io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for i, rows in enumerate(sheets, start=1):
            body = ""
            for n, row in enumerate(rows, start=1):
                cells = ""
                for column, text in row.items():
                    words.append(text)
                    cells += f'<c r="{column}{n}" t="s"><v>{len(words) - 1}</v></c><c r="ZZ{n}" s="1"/>'
                body += f'<row r="{n}">{cells}</row>'
            z.writestr(f"xl/worksheets/sheet{i}.xml", f'<worksheet xmlns="{registry.XML[1:-1]}"><sheetData>{body}</sheetData></worksheet>')
        z.writestr("xl/sharedStrings.xml", f'<sst xmlns="{registry.XML[1:-1]}">' + "".join(f"<si><t>{html.escape(w)}</t></si>" for w in words) + "</sst>")
        z.writestr("xl/workbook.xml", f'<workbook xmlns="{registry.XML[1:-1]}" xmlns:r="urn:r"><sheets>' + "".join(f'<sheet name="{i}" r:id="r{i}"/>' for i in range(1, len(sheets) + 1)) + "</sheets></workbook>")
        z.writestr("xl/_rels/workbook.xml.rels", '<Relationships xmlns="urn:x">' + "".join(f'<Relationship Id="r{i}" Target="worksheets/sheet{i}.xml"/>' for i in range(1, len(sheets) + 1)) + "</Relationships>")
    return out.getvalue()


def files():
    """Реестры, которые лежат файлами: названия, отметки о запрете, старые записи и неполный файл."""
    def rows(country, pages, least=None):
        registry.get, registry.full = lambda url, *a, **k: next(v for k, v in pages.items() if k in url), lambda r, n: full(r, least or 1)
        REAL_LOAD[country].cache_clear()
        try:
            return {x[0]: x[1:] for x in REAL_LOAD[country]()[1]}
        except OSError:
            return None
        finally:
            REAL_LOAD[country].cache_clear()
    get, full = registry.get, registry.full
    long = "ОБЩЕСТВО С ОГРАНИЧЕННОЙ ОТВЕТСТВЕННОСТЬЮ"
    link = lambda name: f'<a href="/{name}">файл</a>'.encode()
    try:
        found = {"chaz": excel([{"D": "название"}, {"D": f'{long} "СКЛАД",ООО "СКЛАД"', "G": "1", "N": "Отозвана"}, {"D": f'{long} "СКЛАД",ООО "СКЛАД"', "G": "1", "N": "Действует (продлена)"},
                                {"D": f'{long} "ХЭНДИМЕНС",ООО "ХДМ"', "G": "2", "N": "Истекла"}, {"D": f"{long.lower()} «Сфера» ООО «Сфера»", "G": "3", "N": "Действует (приостановлена)"}])}
        got = rows("RU", found)
        check("файл России", got == {"СКЛАД": ["1", "", "valid"], "ХЭНДИМЕНС / ХДМ": ["2", "", "revoked"], "Сфера": ["3", "", "paused"]}, got)
        check("файл России: неполный - это сбой, а не готовый список", rows("RU", found, 100) is None)
        got = rows("SK", {"13034": link("zoznam_ADZ_k_14.12.2026.xlsx"), "13025": link("zoznam_SZU.xlsx"), "ADZ_k": excel([], [{"F": "Názov", "G": "IČO"}, {"F": "Dobrá s.r.o.", "G": "36", "K": "Košice"}, {"F": "Zlá s.r.o.", "G": "37", "D": "06.10.2014"},
                          {"F": "Tichá s.r.o.", "G": "38", "C": "pozastavená činnosť 01.01.2020-01.01.2099"}, {"F": "Iná s.r.o.", "G": "39", "C": "pozastavená činnosť 01.01.2020-01.01.2021"}]),
                          "SZU": excel([], [{"A": "IČO", "B": "Názov"}, {"A": "40", "B": "Sprostredkovateľ"}, {"A": "36", "B": "Dobrá s.r.o."}])})
        check("файл Словакии", {k: v[2] for k, v in got.items()} == {"Dobrá s.r.o.": "valid", "Zlá s.r.o.": "revoked", "Tichá s.r.o.": "paused", "Iná s.r.o.": "valid", "Sprostredkovateľ": "agent"}, got)
        got = rows("LV", {"darbiekart": link("lv/media/11426/download"), "11426": excel([{"A": "N.p.k.", "B": "x"}, {"A": "1", "B": 'SIA "A"', "C": "4", "D": "Salnas iela 1, Rīga, LV-1021", "I": "99999"}, {"A": "2", "B": 'SIA "B"', "C": "5", "D": "Rīga", "I": "40000"}, {"A": "3", "B": 'SIA "C"', "C": "6", "D": "Rīga", "I": "30.04.2099."}, {"A": "4", "B": 'SIA "D"', "C": "7", "D": "Rīga", "I": "30.04.2020."}])})
        check("файл Латвии", got == {'SIA "A"': ["4", "Rīga", "valid"], 'SIA "B"': ["5", "Rīga", "revoked"], 'SIA "C"': ["6", "Rīga", "valid"], 'SIA "D"': ["7", "Rīga", "revoked"]}, got)
        got = rows("HR", {"apzp": "<tr><th>Rb</th></tr><tr><td>1.</td><td> A d.o.o.</td><td>ZAGREB, Ulica 1</td><td></td></tr><tr><td>2.</td><td>B d.o.o.</td><td>SPLIT</td><td>U stečaju</td></tr>".encode()})
        check("страница Хорватии", got == {"A d.o.o.": ["", "Zagreb", "valid"], "B d.o.o.": ["", "Split", "bankrupt"]}, got)
        got = rows("RS", {"sektor": link("Регистар Агенција за привремено запошљавање.xlsx"), "xlsx": excel([{"F": "СТАЊЕ НА ДАН: 14.12.2026"}, {"B": "Agencija za privremeno zapošljavanje DEKRA DOO BEOGRAD", "C": "Матични број: 20798033, ПИБ: 1", "D": "Датум истека дозволе: 27.02.2099. године"},
                          {"B": "OLD DOO", "C": "Матични број: 5", "D": "Датум истека дозволе: 27.02.2020. године"}], [{"B": "назив"}, {"B": "AT AFRICA LINK DOO Beograd"}, {"B": "АГЕНЦИЈА ЗА ПРИВРЕМЕНО ЗАПОШЉАВАЊЕ ЊЕГОШ ДОО Београд"}])})
        check("файл Сербии", got == {"DEKRA": ["20798033", "", "valid"], "OLD": ["5", "", "revoked"], "AT AFRICA LINK": ["", "", "zakaz"], "NjEGOŠ": ["", "", "zakaz"]}, got)
        got = rows("RO", {"registrul-national": link("Date-activi-la30-09-2026.xlsx"), "30-09": excel([{"B": "A SRL", "E": "1", "C": "SECTOR 2, BUCUREŞTI", "F": "MEDIERE A MUNCII"}, {"B": "B SRL", "E": "2", "F": "INFORMARE"}])})
        check("файл Румынии", got == {"A SRL": ["1", "Bucureşti", "valid"]}, got)
        page, table = b"fn_fileDataDown('15068777', 'uddi:1', '')", "연도,소재지,사업장명\n2026,경기도 안산시 상록구,하나인력\n2026,서울특별시 금천구,(주)하나인력\n2026,부산광역시 북구,Crimson Jobs\n"
        pages = lambda extra: {"fileData.do": page, "selectFile": '{"atchFileId": "F1", "fileDetailSn": "1", "name": "현황_20261031"}'.encode(), "fileDownload": (table + "".join(f"2026,경기도 평택시,가나{i}\n" for i in range(extra))).encode("cp949")}
        got = rows("KR", pages(5000))
        check("файл Кореи", (got["하나인력"], got["Crimson Jobs"]) == (["Хана инрёк", "Ансан, Сеул", "korea", 2], ["", "Пусан", "korea", 1]), got and got["하나인력"])
        check("файл Кореи: неполный - это сбой", rows("KR", pages(5)) is None)
        page = lambda extra: ("processVerleiher(" + json.dumps([{"name1": "Bau", "name2": "GmbH & Co. KG", "name3": "", "ort": o, "staat": c} for o, c in (("Dresden I", "Deutschland"), ("Berlin, Mitte", "Deutschland"), ("Riga", "Lettland"))]
                                                              + [{"name1": f"F{i}", "name2": "", "name3": "", "ort": "Bonn", "staat": "Deutschland"} for i in range(extra)]) + ");").encode()
        got = rows("DE", {"gesamt": page(5000)})
        check("файл Германии", got["Bau GmbH & Co. KG"] == ["", "Dresden, Berlin, Riga 🇱🇻", "listed"], got["Bau GmbH & Co. KG"])
        check("файл Германии: неполный - это сбой", rows("DE", {"gesamt": page(5)}) is None)
        page = lambda extra: "".join(f"<loc>https://mohre.gov.ae/en/services/approved-services-centers-new1/{x}</loc>" for x in ("al-noor-domestic-workers-services-llcsp", "copy-top-businessmen-services", *(f"n{i}-domestic-workers-services-center" for i in range(extra)))).encode()
        got = rows("AE", {"sitemap": page(80)})
        check("карта сайта ОАЭ", len(got) == 81 and got["Al Noor Domestic Workers Services"][1].endswith("/al-noor-domestic-workers-services-llcsp"), list(got)[:3])
        check("карта сайта ОАЭ: неполная - это сбой", rows("AE", {"sitemap": page(5)}) is None)
        check("нет ссылки на файл - это сбой", rows("LV", {"darbiekart": b"<html></html>"}) is None)
    finally:
        registry.get, registry.full = get, full


def korea():
    """Корейский список на корейском: точно ищем по-корейски, русскими и латинскими буквами на слух."""
    registers()
    many = "하나인력 (Хана инрёк), Ансан, Сеул, Пусан, агентств с таким названием 40, спросите адрес"
    for name in ("하나인력", "하나 인력", "(주)하나인력"):
        text = bot.registry_report(name, ["KR"])
        check(f"Корея: {name} найдено точно", "есть в официальном реестре Кореи" in text and many in text and "E-9" in text, text)
    for name in ("Хана инрёк", "хана инрек", "Hana Inryeok", "Чоынгонсоль инрек"):
        text = bot.registry_report(name, bot.registry.AUTO)
        check(f"Корея: {name} похоже на слух", "В реестре Кореи есть похожие названия" in text and "есть в официальном" not in text and "E-9" in text, text)
    text = bot.find_agency("하나인력")
    check("Корея: корейское название ищем только в Корее", "есть в официальном реестре Кореи" in text and "остальных" not in text and "Норвег" not in text, text)
    for lang in ("ru", "tj"):
        chat = next(_chat)
        bot._lang[chat] = lang
        bot.ask_model = lambda *a, **k: "Приветствую. Пришлите мне текст объявления."  # так модель отвечала на самом деле
        text = say(f"{lang} корейское название без кнопки", chat, text="하나인력")["text"]
        check(f"{lang} корейское название без кнопки", "🇰🇷" in text and "E-9" in text, text)
    bot.ask_model = ASK
    check("корейское объявление - не название", not any(map(bot.korean_name, ("Требуются рабочие, 하나인력", "시급 12000원 공장", "하나인력 정상이에요?"))) and bot.korean_name("(주)하나 인력"))
    text = bot.find_agency("없는인력")
    check("Корея: не нашли, другие страны не называем", "нет в официальном реестре Кореи" in text and "Норвег" not in text, text)
    text = bot.registry_report("Crimson Jobs", bot.registry.AUTO)
    check("Корея: название латиницей", "есть в официальном реестре Кореи" in text and "Crimson Jobs, Сеул" in text, text)
    text = bot.registry_report("Мир работы", ["KR"], agency=True)
    check("Корея: русское название не найдено, просим корейское", "нет в" not in text and "по-корейски" in text, text)
    text = bot.registry_report("없는인력", ["KR"], agency=True)
    check("Корея: корейского названия нет в списке", "нет в официальном реестре Кореи" in text and bot.registry.KR_PAGE in text, text)
    text = bot.registry_report("하나인력", ["KR"], tajik=True)
    check("Корея на таджикском", "бо ин ном 40 агентӣ ҳаст" in text and "E-9" in text, text)
    bot.judge = lambda ad: "1 | С | Нормально | понятно\nАГЕНТСТВО | Самсунг | KR"
    text = say("Корея: прямой работодатель", text="Завод Самсунг ищет сварщика в Корее. Зарплата 2 млн вон в месяц, договор, работодатель напрямую.")["text"]
    check("Корея: завод в списке агентств не ищем", "реестр" not in text, text)
    bot.judge = JUDGE


def greeting():
    """Приветствие короткое, а подробности о данных лежат в /privacy."""
    ready = bot.pdf_ready
    for lang, words, chat in (("ru", bot.ru, next(_chat)), ("tj", tj, next(_chat))):
        bot._lang[chat] = lang
        for on in (True, False):
            bot.pdf_ready = lambda on=on: on
            text = say(f"{lang} приветствие, договоры {on}", chat, text="/start")["text"]
            check(f"{lang} приветствие, договоры {on}", text.startswith("Салом!") and len(text.split("🇹🇯")[0]) < 480 and "/privacy" in text and ("PDF" in text) == on and "{" not in text, (len(text), text))
            check(f"{lang} кнопка проверки, договоры {on}", ("PDF" in say(f"{lang} кнопка проверки {on}", chat, text=tj.BTN["check"] if lang == "tj" else bot.BTN_CHECK)["text"]) == on)
        text = say(f"{lang} /privacy", chat, text="/privacy")["text"]
        check(f"{lang} /privacy", text == words.PRIVACY and "/forget" in text and "7 " in text, text)
    bot.pdf_ready = ready


def second_chance():
    """Ночью Россия и ОАЭ не скачались: бот пробует сам, когда человек спросил, а большие списки ждут ночи."""
    slow, bot.SLOW = bot.SLOW, REAL_SLOW
    registers()
    try:
        text = bot.registry_report("Надёжные люди", ["RU"])
        check("Россия: копии нет, бот скачал сам", "есть в официальном реестре России" in text, text)
        text = bot.registry_report("Maids.cc Domestic Workers Services", ["AE"])
        check("ОАЭ: копии нет, бот скачал сам", "🇦🇪" in text and "не отвечает" not in text, text)
        spare, day = bot.spare_copy, bot.stats.day
        bot.spare_copy = REAL_SPARE
        name, bot.stats.day = json.loads((bot.DATA / "registry_ru.json").read_text(encoding="utf-8"))["rows"][0][0].split(" / ")[0], lambda shift=0: "2027-01-05"
        registers(RU=None)
        text = bot.registry_report(name, ["RU"])
        check("Россия: сайт не ответил, есть копия в проекте", "есть в официальном реестре России" in text and "искал по копии от 26.12.2026" in text, text)
        bot.stats.day = lambda shift=0: "2027-02-05"
        registers(RU=None)
        text = bot.registry_report(name, ["RU"])
        check("Россия: копии в проекте больше месяца не верим", "сейчас не отвечает" in text and "по копии" not in text, text)
        bot.spare_copy, bot.stats.day = spare, day
        registers()
        text = bot.registry_report("Olden Personal", ["DE"])
        check("Германия ждёт ночного обновления", "сейчас не отвечает" in text, text)
    finally:
        bot.SLOW = slow


def countries():
    """Поиск сразу во всех странах, страна в запросе и кнопка, если ничего не нашли."""
    registers()
    find = lambda name: bot.find_agency(name)
    for name in ("Olden Job Польша", "Olden Job, Польша", "Olden Job в Польше", "Польша Olden Job", "агентство Olden Job"):
        check(f"страна в запросе: {name}", "«Olden Job» есть в официальном реестре Польши" in find(name) and "другой страны" not in find(name), find(name))
    text = find("Olden Job Чехия")
    check("нашли в другой стране", text.startswith("В реестре Чехии такого названия нет, но оно есть в реестре другой страны.") and "реестре Польши" in text, text)
    check("страна в самом названии", "«Randstad Deutschland» есть в официальном реестре Германии" in find("Randstad Deutschland"), find("Randstad Deutschland"))
    check("ОАЭ: центр домашних работников", "домашних работников" in find("Maids.cc Domestic Workers Services") and "mohre.gov.ae/en/services/approved-services-centers-new1/" in find("Maids.cc Domestic Workers Services"))
    text = bot.registry_report("Nobody", ["DE"], agency=True)
    check("Германия: объясняем, кто в списке", "просто подбирает работу" in text and bot.registry.PAGE["DE"] in text, text)
    force = [bot.ASK_AGENCY, bot.tj.ASK_AGENCY]
    for lang, question, name, button, words in (("ru", force[0], "Nobody", "pick::ru", "Это ещё не значит обман"), ("ru", force[0], "Nobody Польша", "rules:PL:ru", "Это ещё не значит обман"), ("ru", force[0], "Nobody Китай", "rules:CN:ru", "Открытого списка"),
                                                ("ru", force[0], "Nobody Турция", None, "Открытого списка"), ("tj", force[1], "Nobody", "pick::tj", "маънои фиребро надорад"), ("tj", force[1], "Nobody Полша", "rules:PL:tj", "маънои фиребро надорад")):
        p = say(f"{lang} не нашли: {name}", text=name, reply_to_message={"text": question})
        got = [b["callback_data"] for row in p["reply_markup"].get("inline_keyboard", []) for b in row]
        check(f"{lang} не нашли: {name}: кнопка", got == ([button] if button else []) and words in p["text"] and "«Nobody»" in p["text"], (got, p["text"]))
    p = say("нашли: кнопки выбора страны нет", text="Olden Job", reply_to_message={"text": force[0]})
    check("нашли: кнопки выбора страны нет", "inline_keyboard" not in p["reply_markup"], p)
    for lang, keys in (("ru", bot.COUNTRIES), ("tj", bot.COUNTRIES_TJ)):
        sent.clear()
        bot.press({"id": "1", "data": f"pick::{lang}", "message": {"chat": {"id": 7, "type": "private"}, "message_id": 1}})
        check(f"{lang} кнопка «Выбрать страну» открывает страны", sent and sent[-1].get("reply_markup") == keys, sent)


def registers(**rows):
    """Подставные реестры. None - сайт реестра не отвечает."""
    def load(found):
        def f():
            if found is None:
                raise OSError
            return "2026-12-24", found
        f.cache_clear = lambda: None
        return f
    bot._rows.clear()
    bot.registry.LOAD = {c: load(rows.get(c, ROWS[c])) for c in bot.registry.AUTO}


def agencies():
    """Поиск фирмы: нашлась, похожая, не нашлась, реестр не отвечает, старая копия."""
    def ask(lang, name, **rows):
        registers(**rows)
        chat = next(_chat)
        bot._lang[chat] = lang
        return say(f"{lang} фирма {name} {[c for c, v in rows.items() if v is None]}", chat, text="/agency " + name)["text"]
    check("найдено", "🇵🇱 «Olden Job» есть в официальном реестре Польши\n- OLDEN JOB SP. Z O.O., Gdańsk, № 34180, работает с иностранцами" in ask("ru", "Olden Job"))
    check("найдено русскими буквами", "есть в официальном реестре Польши" in ask("ru", "олден джоб"))
    check("виды виз в одной строке", "HOPS Labour Solutions Ltd, Ross-on-Wye, даёт визы Seasonal Worker, Skilled Worker" in ask("ru", "HOPS Labour Solutions"))
    for name in ("Stop Job", "Bad Crew", "Wait Crew", "Odd Crew"):
        check(f"агентству нельзя работать: {name}", "не имеет права отправлять" in ask("ru", name) and "ҳаққи ба кор фиристодани одамонро надорад" in ask("tj", name))
    check("заявка рассматривается: так и сказано", "заявка ещё рассматривается" in ask("ru", "Wait Crew") and "баррасӣ мешавад" in ask("tj", "Wait Crew"))
    check("не работает с иностранцами", ask("ru", "Local Job").count("иностранцами") == 1 and "Гражданам Таджикистана оно не подходит" in ask("ru", "Local Job"))
    check("похожее - это не найдено", "Точного совпадения с «Orange» нет." in ask("ru", "Orange") and "есть похожие названия" in ask("ru", "Orange") and "есть в официальном" not in ask("ru", "Orange"))
    text = ask("ru", "prace vsem")
    check("Чехия: находим и без местных букв", "🇨🇿 «prace vsem» есть в официальном реестре Чехии\n- Práce Všem s.r.o., № 24269166, разрешение действует" in text, text)
    text = ask("ru", "Jan Novak")
    check("Чехия: без номера нет пустого места", "- Jan Novák, разрешение действует" in text, text)
    text = ask("tj", "Siauliu Darbas UAB")
    check("Литва: находим и без местных букв", "🇱🇹" in text and "№ 306010666, метавонад коргаронро ба ширкатҳои дигар фиристад" in text, text)
    text = ask("ru", "Надежные люди")
    check("Россия: русское название и буква ё", "🇷🇺 «Надежные люди» есть в официальном реестре России" in text and "№ 9715399358, разрешение действует" in text, text)
    for name, ru, tajik in (("Старый склад", "Без аккредитации эта фирма не может", "Бе иҷозати Роструд"), ("Тихий склад", "ПРИОСТАНОВЛЕНА", "БОЗДОШТА"), ("AT Africa Link", "ЗАПРЕЩЕНА", "МАНЪ"), ("Stari Posao", "БАНКРОТСТВО", "МУФЛИС")):
        check(f"новые страны, предупреждаем: {name}", ru in ask("ru", name) and tajik in ask("tj", name), ask("ru", name))
    for name, country in (("Trenkwalder", "Словакии"), ("7drive", "Латвии"), ("3ida employment", "Хорватии"), ("Dekra Outsourcing", "Сербии"), ("Work Force", "Румынии")):
        check(f"новые страны, нашли: {name}", f"есть в официальном реестре {country}" in ask("ru", name), ask("ru", name))
    text = ask("ru", "Дилшод Тревел")
    check("не найдено", text.startswith("«Дилшод Тревел» нет в реестрах 14 стран. Это ещё не значит обман.\n\nПроверьте") and "Минтруде" in text and "латиницей" in text and text.endswith("Выберите страну агентства, я покажу, как его проверить."), text)
    text = ask("ru", "Nobody", NO=None, PL=None)
    check("не ответил - это не «не найдено»", text.startswith("«Nobody» нет в реестрах 12 стран. Это ещё не значит обман.\n\nРеестры Польши и Норвегии сейчас не отвечают"), text)
    check("не ответил: даём ссылки, где искать самому", all(bot.registry.PAGE[c] in text for c in ("NO", "PL")) and bot.registry.PAGE["UK"] not in text and "Godkjent" in text, text)
    text = ask("ru", "Olden Job", NO=None)
    check("уже нашли в другой стране: лишних ссылок нет", "Реестр Норвегии сейчас не отвечает" in text and "https://" not in text, text)
    text = ask("tj", "Nobody", **dict.fromkeys(bot.registry.AUTO))
    check("не ответил ни один", "ҳоло ҷавоб намедиҳанд" in text and "нест." not in text and all(x in text for x in bot.registry.PAGE.values()), text)

    registers()
    for lang, country, agency in itertools.product(("ru", "tj"), ("NO", "PL"), ("Bad Crew", "Wait Crew", "Odd Crew", "Stop Job", "Local Job", "Nord Crew", "Olden Job")):
        bot.judge = lambda ad, a=agency, c=country: f"1 | С | Нормально | понятно\nАГЕНТСТВО | {a} | {c}"
        text = say(f"{lang} {country} {agency}", text=AD[lang])["text"]
        banned = (country, agency) not in (("NO", "Nord Crew"), ("PL", "Olden Job"))  # остальным нельзя работать, или в этой стране их нет в реестре
        check(f"{lang} {country} {agency}: с запретом на работу зелёного нет", text.startswith("🟡" if banned else "🟢"), text)
        check(f"{lang} {country} {agency}: совет не повторяется", text.count("сайт") <= (2 if "нест" in text or "нет в" in text else 1) or banned, text)
    bot.judge = JUDGE

    ads = {"ru": "Агентство {} приглашает на склад в {}. Зарплата 1500 евро в месяц, жильё есть, договор до выезда.", "direct": "Завод {} ищет сварщика в {}. Зарплата 150000 рублей в месяц, договор, работодатель напрямую."}
    for agency, place, code, kind, start, words in (("Старый склад", "Москве", "RU", "ru", "🟡", "Роструда"), ("Надёжные люди", "Москве", "RU", "ru", "🟢", "есть в официальном реестре России"), ("Stari Posao", "Хорватии", "нет", "ru", "🟡", "банкротство"),
                                                    ("Trenkwalder", "Словакии", "нет", "ru", "🟢", "есть в официальном реестре Словакии"), ("Уралмаш", "Екатеринбурге", "RU", "direct", "🟢", ""),
                                                    ("Старый склад", "Екатеринбурге", "RU", "direct", "🟢", "")):
        bot.judge = lambda ad, a=agency, c=code: f"1 | С | Нормально | понятно\nАГЕНТСТВО | {a} | {c}"
        text = say(f"новые страны в объявлении: {agency}", text=ads[kind].format(agency, place))["text"]
        check(f"новые страны в объявлении: {agency}", text.startswith(start) and words in text and (kind != "direct" or "реестр" not in text), text)
    bot.judge = JUDGE

    base, real, was, day = {}, bot.stats.run, bot.stats.database, bot.stats.day

    def redis(commands, timeout=4):
        out = []
        for name, key, *rest in commands:
            if name == "SET":
                out.append(None if "NX" in rest and key in base else "OK")
                base[key] = base[key] if "NX" in rest and key in base else rest[0]
            elif name == "MGET":
                out.append([base.get(k) for k in (key, *rest)])
            elif name == "DEL":
                out.append([base.pop(k, None) for k in (key, *rest)] and 1)
            else:
                out.append(base.get(key) if name == "GET" else [] if name == "HGETALL" else 0)
        return out
    bot.stats.database, bot.stats.run = lambda: ("https://x", "T"), redis
    os.environ["OWNER_ID"] = "77"
    try:
        bot.stats.day = lambda shift=0: "2026-12-24"
        ask("ru", "Olden Job")
        check("копии сохранены", {k for k in base if k.startswith("sw:reg") and k.count(":") == 2} == {"sw:reg:" + c for c in bot.registry.AUTO if c != "UK"}, list(base))
        check("копия за сегодня: сайт не нужен", "есть в официальном реестре Польши" in ask("ru", "Olden Job", PL=None) and "копии" not in ask("ru", "Olden Job", PL=None))
        bot.stats.day = lambda shift=0: "2027-01-10"
        text = ask("ru", "Olden Job", PL=None)
        check("старая копия: сказано, от какого числа", "есть в официальном реестре Польши" in text and "искал по копии от 24.12.2026" in text, text)
        check("старая копия на таджикском", "нусхаи 24.12.2026" in ask("tj", "Olden Job", PL=None))
        bot.stats.day = lambda shift=0: "2027-01-24"
        text = ask("ru", "Olden Job", PL=None)
        check("копии больше месяца не верим", "есть в официальном реестре Польши" not in text and "Реестр Польши сейчас не отвечает" in text, text)

        base.clear()
        sleep, bot.time.sleep = bot.time.sleep, lambda seconds: None
        told = []
        for date in ("2027-02-01", "2027-02-02", "2027-02-03", "2027-02-04", "2027-02-05"):
            bot.stats.day = lambda shift=0, date=date: date
            registers(PL=None)
            base.pop("sw:reg:try", None)
            sent.clear()
            lines = bot.refresh_registries()
            told.append([p["text"] for p in sent])
            check(f"обновление {date}: все реестры скачаны, один молчит", [("записей" in x) for x in lines] == [c != "PL" for c in bot.registry.AUTO], lines)
        check("владельцу написали один раз, на третий день", [len(t) for t in told] == [0, 0, 0, 1, 0], told)
        check("обновлять чаще раза в час нельзя", bot.refresh_registries() == ["Реестры уже проверялись меньше часа назад."])
        check("статистика: даты реестров", "🇳🇴 скачан 05.02.2027" in bot.stats.report(77) and "🇵🇱 ещё не скачан, не отвечает с 01.02.2027" in bot.stats.report(77), bot.stats.report(77))
        registers()
        base.pop("sw:reg:try")
        bot.refresh_registries()
        flaky = iter((OSError, OSError, None))  # два отказа, потом ответ

        def sometimes():
            error = next(flaky)
            if error:
                raise error
            return "2026-12-24", ROWS["NO"]
        sometimes.cache_clear = lambda: None
        bot.registry.LOAD["NO"] = sometimes
        check("реестр отвечает через раз: пробуем ещё", bot.download_registry("NO")[1] == ROWS["NO"])
        bot.time.sleep = sleep
        check("реестр ожил: отметка снята", "🇵🇱 скачан 05.02.2027\n" in bot.stats.report(77), bot.stats.report(77))
    finally:
        bot.stats.run, bot.stats.database, bot.stats.day = real, was, day
        del os.environ["OWNER_ID"]
        bot._rows.clear()


STORIES = {
    "ru": ("Здравствуйте. Мы приехали сюда два месяца назад вместе с братом, работаем на стройке, живём в вагончике. ",
           {"БЕДА": ("хозяин забрал мой паспорт", "у нас отобрали телефоны", "нас не выпускают с объекта", "нам угрожают", "хозяин забрал паспорт и не отдаёт"),
            "ЗАРПЛАТА": ("хозяин не платит зарплату", "нам не заплатили за работу", "зарплату не дают"),
            "ОБМАНУЛИ": ("я заплатил 500 долларов и они пропали", "меня обманули"),
            "ПАСПОРТ": ("я отправил им фото паспорта",)}),
    "tj": ("Салом. Мо ду моҳ пеш бо бародарам ба ин ҷо омадем, дар сохтмон кор мекунем, дар вагон зиндагӣ мекунем. ",
           {"БЕДА": ("корфармо паспортамро гирифт", "маро намегузорад, ки равам"), "ЗАРПЛАТА": ("маошамро намедиҳанд",),
            "ОБМАНУЛИ": ("ман 300 доллар фиристодам",), "ПАСПОРТ": ("паспортамро фиристодам",)}),
}
LANDS = {"Работа в Лаосе. Учитель английского языка в школе": None, "Омӯзгори забони англисӣ": None, "нужен корейский язык": None, "забони кореягӣ лозим": None,
         "Звонить Герман Петрович": None, "забони олмонӣ": None, "выполнять указания мастера": None, "Норвежский язык не нужен": None,
         "ферма в Англии": "UK", "Ба Англия": "UK", "Сезонка в Великобритании": "UK", "завод в Корее": "KR", "Ба Кореяи Ҷанубӣ": "KR", "Казань, пекарь": "RU", "работа в Германии": "DE",
         "Ба Олмон": "DE", "завод в Чехии": "CZ", "Прага, склад": "CZ", "Ба Чехия": "CZ", "склад в Литве": "LT", "Вильнюс, водитель": "LT", "завод в Китае": "CN", "склад в Словакии": "SK", "Рига, водитель": "LV", "Стройка в Хорватии": "HR", "завод в Сербии": "RS", "Ба Руминия": "RO", "стройка в Румынии": "RO", "Ба Чин": "CN", "магазин у метро Китай-город": None,
         "ищем китаянку-переводчицу": None, "рыбзавод, Норвегия": "NO", "Дар Норвежа": "NO", "склад в Польше": "PL", "Ба Полша": "PL", "отель, Дубай": "AE"}
NOT_YET = {"мы ещё не заплатили, просят 500 долларов": "ПУЛ", "я не заплатил им, что делать": None, "я ещё не отправил деньги": None, "фирмы заплатили за билет": None,
           "я не отправил им паспорт": None, "я пока не перевёл 300 долларов": None, "мы уже заплатили агентству": "ОБМАНУЛИ", "я вчера перевёл им 300 долларов": "ОБМАНУЛИ",
           "я отправил им паспорт": "ПАСПОРТ", "хозяин нам не заплатил": "ЗАРПЛАТА"}
ABOUT_OTHERS = (  # статья и реклама: никто не пишет, что беда у него
    "Осторожно, мошенники. Полиция Душанбе задержала посредника, который обещал рабочие визы в Европу. По данным следствия, с людей просят 500 долларов предоплаты и пропадают. "
    "Министерство советует проверять лицензию агентства и не переводить деньги на карту частного лица, даже если показывают договор и печать.",
    "Строительная компания в Казани приглашает каменщиков. Другие фирмы вам не заплатили зарплату? У нас выплаты каждую неделю, договор, жильё, питание. "
    "Смена 11 часов, опыт от года, спецодежда бесплатно. Звоните, расскажем подробнее, поможем с патентом и билетами до места.",
)
NORMAL = (  # обычные условия: на них нельзя показывать как на опасные
    "Зарплата 2000 евро до вычета налогов", "Без вычетов из зарплаты", "Ничего не удерживаем из зарплаты", "Удерживается налог 13% с зарплаты",
    "Работодатель оплатит 400 евро за визу", "Компания возмещает 400 евро за визу", "Визу за 400 евро оплачивает фирма", "Виза 100 евро за счёт компании", "Мы оплачиваем визу и билет, до 500 евро",
    "Работа в Лаосе, учитель английского языка в школе, 1500 долларов", "Повар в отель, Камбоджа, 1200 долларов", "Предоплата 50% от зарплаты 15 числа", "Аванс 200 евро через неделю",
    "Без предоплаты", "Предоплата не нужна", "Оформление бесплатно, 2500 евро", "Рабочая виза, зарплата 2500 евро", "Медосмотр 120 злотых", "Оплата за коммунальные услуги 15 злотых в день", "Стоимость услуг ЖКХ 200 злотых",
    "Продавец, работа с наличными", "Требуются уборщицы от 1500 евро", "Требуется курьер на велосипеде, 80 000 руб", "Своих сотрудников ценим", "Документы и паспорт не удерживаем", "Не задерживаем зарплату", "Паспорт остаётся у вас",
    "Корфармо барои виза 400 евро медиҳад", "Помощник бьюти-мастера, 60 000 руб", "Бесплатное трудоустройство", "Мы не работаем по полной предоплате")
CAREFUL = (("За оформление 300 евро с первой зарплаты", "деньги"), ("Проживание 250 злотых вычитается из зарплаты", "вычет"), ("Виза в счёт зарплаты", "вычет"), ("Барои виза 300 евро аз маоши аввал мегиранд", "деньги"),
           ("Предоплата за жильё 150 евро", "деньги"), ("виза 400 евро предоплата", "деньги"), ("Стоимость услуг 300 евро", "деньги"), ("Виза и документы под ключ 500 евро", "деньги"), ("Трудоустройство платное", "деньги"),
           ("Барои ҳуҷҷат 500 евро", "деньги"), ("Регистрационный взнос до собеседования", "деньги"), ("Забирать конверты у людей", "курьер"), ("Оформить карту на себя", "курьер"), ("Контракт, списание долгов", "армия"),
           ("Оператор чата в Камбодже", "центры"), ("Ставить лайки, 100 долларов в день", "задания"), ("Поможем после депортации, снимем запрет на въезд", "запрет"))


def lengths():
    """Крик о помощи узнаётся в сообщении любой длины и в любом его месте, с моделью и без неё. Обычное объявление - не беда."""
    def dead(*a, **k):
        raise bot.LimitError("Языковая модель: ошибка 429")
    for alive in (True, False):
        bot.ask_model = (lambda *a, **k: "Здравствуйте, чем помочь?") if alive else dead
        for kind, lines in PHRASES.items():
            for text in lines.split("\n"):
                check(f"фраза {kind}: {text}", bot.in_trouble(text) == kind, simple.trouble(text))
        check("выкуп - это не долг по зарплате", simple.refine("БЕДА", "требуют деньги за мою свободу") == "БЕДА" and simple.refine("БЕДА", "не платят деньги") == "ЗАРПЛАТА")
        for text, code in LANDS.items():
            check(f"страна: {text}", simple.country(text) == code, simple.country(text))
        for text, kind in NOT_YET.items():
            check(f"ещё не случилось: {text}", simple.trouble(text) == kind, simple.trouble(text))
        for text in ABOUT_OTHERS:
            check(f"не беда самого человека: {text[:40]}", simple.trouble(text) is None, simple.trouble(text))
        for lang, (story, kinds) in STORIES.items():
            for kind, phrases in kinds.items():
                want = tj.ANSWERS[bot.TROUBLE_TJ[kind]][1] if lang == "tj" else bot.READY[kind]
                for phrase, size, place in itertools.product(phrases, (0, 199, 200, 201, 350, 600, 1500, 3500), ("в начале", "в середине", "в конце")):
                    rest = (story * 40)[:max(0, size - len(phrase) - 4)]
                    cut = {"в начале": 0, "в середине": rest.find(". ", len(rest) // 2) + 2, "в конце": len(rest)}[place]
                    text = f"{rest[:cut]} {phrase}. {rest[cut:]}".strip()
                    chat = next(_chat)
                    bot._lang[chat] = lang
                    p = say(f"{lang} «{phrase}» {len(text)} знаков, {place}", chat, text=text)
                    check(f"{lang} «{phrase}» {len(text)} знаков, {place}, модель {'есть' if alive else 'нет'}", p["text"] == want, p["text"][:80])
    for text in (*NORMAL, *(NORMAL[0] + ". " + x + ". Склад в Польше, 2500 евро, жильё, договор, график 5/2. " * 6 for x in NORMAL)):
        check(f"не беда: {text[:60]}", bot.in_trouble(text) is None, bot.in_trouble(text))
        check(f"обычное условие: {text[:60]}", simple.signs(text) == [], simple.signs(text))
    for phrase, code in CAREFUL:
        for text in (phrase, f"Склад в Польше, 2500 евро. {phrase}. Жильё рядом, договор.", f"Склад в Польше\n2500 евро\n{phrase}\nЖильё"):
            found = simple.signs(text)
            check(f"стоит спросить: {text[:60]}", len(found) == 1 and found[0][0] == code and found[0][1] in phrase, found)
    text = say("без модели: фраза и совет", text="Склад в Польше, 2500 евро. Предоплата за жильё 150 евро. Компания оплатит визу 400 евро.")["text"]
    check("без модели: нет обвинения", text.startswith(bot.ru.ATTENTION + "\nВ объявлении написано «Предоплата за жильё 150 евро».") and "визу" not in text and not re.search("[🔴🟡🟢]|обман", text), text)
    bot.ask_model = ASK


def no_models():
    """Ни одна модель не отвечает: бот отвечает на то, что понятно по словам, и никогда не говорит «всё хорошо»."""
    def dead(*a, **k):
        raise bot.LimitError("Языковая модель: ошибка 429")
    bot.ask_model = dead
    registers()
    for lang, text, want in (
            ("ru", "привет", bot.SMALL_TALK["ПРИВЕТ"]), ("ru", "👍", bot.SMALL_TALK["ХОРОШО"]), ("tj", "Рахмат", tj.SMALL_TALK["СПАСИБО"]), ("tj", "Салом", tj.SMALL_TALK["ПРИВЕТ"]),
            ("ru", "хозяин забрал паспорт", bot.READY["БЕДА"]), ("ru", "хозяин не платит зарплату 2 месяца", bot.READY["ЗАРПЛАТА"]), ("ru", "я отправил им фото паспорта в вотсап что делать", bot.READY["ПАСПОРТ"]),
            ("tj", "Маошамро намедиҳанд", tj.ANSWERS["МУЗД"][1]), ("tj", "паспортамро фиристодам", tj.ANSWERS["ПАСПОРТ"][1]), ("tj", "300 доллар фиристодам", tj.ANSWERS["ФИРЕБ"][1]),
            ("ru", "с меня просят 200 долларов за визу, это обман?", bot.MONEY), ("tj", "Барои виза 300 доллар мепурсанд", tj.ANSWERS["ПУЛ"][1]),
            ("ru", "Склад в Польше, 2500 евро, виза 400 евро предоплата", bot.ru.CAREFUL["деньги"]), ("tj", "Ба Олмон коргар лозим, 3000 евро, барои ҳуҷҷат 500 евро", tj.CAREFUL["деньги"]),
            ("ru", "Курьер в Москве, 15000 руб в день, забирать конверты у людей", bot.ru.CAREFUL["курьер"]), ("ru", AD["ru"], bot.ru.NOT_CHECKED), ("tj", AD["tj"], tj.NOT_CHECKED),
            ("ru", "Olden Job нормальная фирма?", "есть в официальном реестре Польши"), ("ru", "агентство Дилшод Тревел надёжное?", "«Дилшод Тревел» нет в реестрах"), ("tj", "Ширкати Olden Job боэътимод аст?", "феҳристи расмии Полша ҳаст"),
            ("ru", "хочу поехать в корею работать", "По программе EPS"), ("ru", "а патент нужен?", "Для работы нужен патент"), ("tj", "Ба Корея рафтан мехоҳам", "EPS"),
            ("ru", "какая профессия лучше?", bot.ru.OFFLINE), ("tj", "Кадом касб беҳтар аст?", tj.OFFLINE)):
        chat = next(_chat)
        bot._lang[chat] = lang
        p = say(f"без моделей: {text}", chat, text=text)
        check(f"без моделей: {text}", want in p["text"], p["text"])
        check(f"без моделей, оценки нет: {text}", not re.search("[🟢🟡🔴]", p["text"]) and "Помогло" not in str(p["reply_markup"]))
    bot.open_link = lambda link: ("hh.ru", AD["ru"])
    check("без моделей: ссылка", say("без моделей: ссылка", text="https://hh.ru/vacancy/1")["text"].endswith(bot.ru.NOT_CHECKED + " " + bot.ru.URGENT))
    bot.ask_model, bot.open_link = ASK, OPEN


def confirmed():
    """Кадровое агентство без записи в реестре зелёным не бывает. Завода это не касается: в реестре агентств его и не должно быть."""
    texts = {"ru": ("Кадровое агентство набирает людей на склад, 2500 евро в месяц, жильё, договор.", "Рыбзавод, прямой работодатель, без агентств. 2500 евро в месяц, жильё, договор."),
             "tj": ("Агентии кадрӣ барои анбор коргар мегирад. Моҳе 2500 евро, хобгоҳ ҳаст, шартнома.", "Ба заводи моҳӣ коргар лозим аст. Моҳе 2500 евро, хобгоҳ ҳаст, шартнома.")}
    known = {"PL": "Olden Job", "NO": "Nord Crew", "CZ": "Práce Všem"}
    for lang, country, verdict, down, found in itertools.product(texts, known, bot.TITLES, (False, True), (False, True)):
        registers(**({country: None} if down else {}))
        name = known[country] if found else "Nobody"
        bot.judge = lambda ad: f"1 | Склад | {verdict} | зарплата указана\nАГЕНТСТВО | {name} | {country}\nКОДЫ | МАОШ"
        note, page = (tj if lang == "tj" else bot.ru).UNCONFIRMED, bot.registry.PAGE[country]
        unknown = verdict != "Подозрительно" and (down or not found)
        title = f"{lang} {country} {verdict}, реестр {'молчит' if down else 'отвечает'}, {name}"
        text = say(title + ", агентство", text=texts[lang][0])["text"]
        check(title + ": предупреждение", (text.count(note) == 1) == unknown and (page in text or not unknown), text)
        check(title + ": зелёного нет", not (unknown and "🟢" in text) and (unknown or verdict != "Нормально" or text.startswith("🟢")), text)
        if not found:  # по названию Olden Job и Nord Crew видно, что это агентства
            text = say(title + ", завод", text=texts[lang][1])["text"]
            check(title + ": завода не касается", note not in text and (verdict != "Нормально" or text.startswith("🟢")), text)
    registers()
    bot.judge = JUDGE


def gaps():
    """В настоящих реестрах бывают неполные записи. Из-за одной такой строки нельзя потерять весь реестр."""
    was, real = registry.get, dict(REAL_LOAD)
    norway = {"metadata": {"datoTidGenerert": "2026-12-24T05:00"}, "data": [{"navn": None}, {"navn": "Tom AS"}, {"navn": " Nord AS ", "organisasjonsnummer": 9, "godkjenningsstatus": "Godkjent",
                                                                                                                "forretningsadresse": None}]}
    poland = {"lista": [{"nazwaAgencji": None}, {"nazwaAgencji": "Pusta"}, {"nazwaAgencji": "Praca", "nrWRejestrze": 5, "miejscowosc": None}]}
    try:
        czechia = {"polozky": [{"nazev": None, "povoleni": []}, {"nazev": "Stará", "povoleni": [{"platnostDo": "2020-01-01"}]}, {"nazev": "Nová", "ico": None, "povoleni": [{"platnostDo": None}]}]}
        for country, data, names in (("NO", norway, ["Tom AS", "Nord AS"]), ("PL", poland, ["Pusta", "Praca"]), ("CZ", czechia, ["Nová"])):
            registry.get = lambda *a, data=data, **k: json.dumps(data).encode()
            real[country].cache_clear()
            rows = real[country]()[1]
            check(f"{country}: неполные записи не мешают", [x[0] for x in rows] == names, rows)
            check(f"{country}: запись без статуса - не одобрено", country != "NO" or registry.problem("NO", rows[0]) == "stopped")
            check(f"{country}: неполная запись показывается", all(registry.describe(country, [x]) for x in rows))
            real[country].cache_clear()
    finally:
        registry.get = was


def lithuania():
    """Литовский список разбит на страницы: программа листает их и проверяет, что собрала всё."""
    def page(number, last, total, names):
        rows = "".join(f'<tr class="rgRow"><td>Vilniaus</td><td>30{n}</td><td>{n}</td><td>g. 1</td></tr>' for n in names)
        links = "".join(f'<a href="javascript:__doPostBack(&#39;go{n}&#39;,&#39;&#39;)"><span>{n}</span></a>' for n in range(1, last + 1))
        return f'<input type="hidden" name="__VIEWSTATE" id="x" value="v{number}" />{rows}{links} Puslapis {number} iš {last}, viso įrašų {total}'
    asked = []

    class Site:
        addheaders = []

        def open(self, url, data=None, timeout=0):
            asked.append((data or b"").decode())
            return io.BytesIO(answers[len(asked) - 1].encode())
    was, registry.urllib.request.build_opener = registry.urllib.request.build_opener, lambda *a: Site()
    load = REAL_LOAD["LT"]
    try:
        answers = [page(1, 2, 3, ["UAB „A“", "&quot;UAB „B“&quot;"]), page(2, 2, 3, ["MB C"])]
        load.cache_clear()
        rows = load(pause=0)[1]
        check("Литва: собраны обе страницы", [x[0] for x in rows] == ["UAB „A“", "UAB „B“", "MB C"], rows)
        check("Литва: вторая страница открыта кнопкой", "__VIEWSTATE=v1" in asked[1] and "__EVENTTARGET=go2" in asked[1], asked)
        for name, broken in (("не хватает строк", [page(1, 1, 9, ["UAB „A“"])]), ("страница не перелистнулась", [page(1, 2, 3, ["A"]), page(1, 2, 3, ["A"])])):
            answers = broken
            asked.clear()
            load.cache_clear()
            try:
                load(pause=0)
                failed = False
            except OSError:
                failed = True
            check(f"Литва: {name} - это сбой, а не готовый список", failed)
    finally:
        registry.urllib.request.build_opener = was
        load.cache_clear()
    files()
    korea()
    greeting()
    second_chance()
    countries()
    registers()
    calls, slow = [], bot.registry.LOAD["LT"]
    bot.registry.LOAD["LT"] = lambda: calls.append(1) or slow()
    bot.registry.LOAD["LT"].cache_clear = lambda: None
    bot.SLOW = ("LT",)
    check("Литва: пока копии нет, человек не ждёт минуту", bot.registry_rows("LT")[1] is None and not calls)
    bot.SLOW = ()
    registers()


def over_limit():
    """Человек исчерпал сообщения за час. Просьба о помощи всё равно проходит, остальное ждёт."""
    was, bot.ask_model = bot.ask_model, None  # модель здесь спрашивать нельзя
    registers()
    for lang, help_, other, want, wait in (
            ("ru", "Работодатель забрал паспорт и не выпускает меня", "какая работа есть в Корее?", bot.READY["БЕДА"], bot.ru.TOO_MANY),
            ("tj", "корфармо паспортамро гирифт", "Дар Корея чӣ кор ҳаст?", tj.ANSWERS["БАЛО"][1], tj.TOO_MANY)):
        chat = next(_chat)
        bot._lang[chat] = lang
        while bot.allowed(chat):
            pass
        link = " https://hh.ru/vacancy/1"
        photo = [{"file_id": "x", "file_size": 10}]
        check(f"{lang} лимит: обычный вопрос ждёт", say(f"{lang} лимит, вопрос", chat, text=other)["text"] == wait)
        check(f"{lang} лимит: фото ждёт", say(f"{lang} лимит, фото", chat, photo=photo)["text"] == wait)
        for name, message in (("текст", {"text": help_}), ("со ссылкой", {"text": help_ + link}), ("подпись к фото", {"photo": photo, "caption": help_})):
            text = say(f"{lang} лимит, беда {name}", chat, **message)["text"]
            check(f"{lang} лимит: беда проходит, {name}", text == want, text)
    bot.open_link = None  # короткая беда со ссылкой: страницу открывать не нужно
    check("беда в одно слово со ссылкой", say("беда и ссылка", text="Угрожают https://hh.ru/vacancy/1")["text"] == bot.READY["БЕДА"])
    bot.ask_model, bot.open_link = was, OPEN


GOOD = "1 | Склад | Подозрительно | паспорт остаётся у работодателя\nАГЕНТСТВО | нет | PL\nКОДЫ | ШИНОСНОМА"


def models():
    """Модель ответила пусто, не по формату или лишнее."""
    bot.stats.recall, bot.stats.remember = lambda key: (None, 0), lambda key, answer, *a, **k: answer
    os.environ["GEMINI_PAID_KEY"] = "G"
    for n, broken in enumerate((None, "", "Не могу помочь", "1 | Склад", "КОДЫ | ПУЛ", {"ошибка": 1})):
        bot.post_json = lambda url, payload, *a, broken=broken, **k: \
            {"choices": [{"message": {"content": broken}}]} if "gemini" in payload["model"] else {"choices": [{"message": {"content": GOOD}}]}
        bot._paused.clear()
        for lang in ("ru", "tj"):
            p = say(f"{lang} Gemini ответил {broken!r}", text=f"{AD[lang]}, {n} смены")
            check(f"{lang} Gemini ответил {broken!r}: спросили запасную", p["text"].startswith("🔴"), p["text"][:80])
    del os.environ["GEMINI_PAID_KEY"]
    bot.judge = lambda ad: GOOD
    registers()
    chat = "привет, расскажи про работу"
    for answer, want in (("ОБЪЯВЛЕНИЕ", "🔴"), ("**ОБЪЯВЛЕНИЕ**", "🔴"), ("Ответ\nОБЪЯВЛЕНИЕ", "🔴"), ("ОБЪЯВЛЕНИЕ - это вакансия", "🔴"), ("БЕДА.", bot.ru.HOTLINE),
                         ("Вариант\nБЕДА", bot.ru.HOTLINE), ("ОБМАНУЛИ", "банк"), ("АГЕНТСТВО | Olden Job", "olden job"), ("АГЕНТСТВО: Olden Job", "olden job"),
                         ("АГЕНТСТВО | нет", bot.ASK_AGENCY), ("Привет! Чем помочь?", "Привет")):
        bot.ask_model = lambda *a, answer=answer, **k: answer
        check(f"разговор {answer!r}", want.lower() in say(f"разговор {answer!r}", text=chat)["text"].lower(), want)
    bot.ask_model, bot.judge = ASK, JUDGE


def meaning():
    """Причины, язык и содержимое снимка определяются верно."""
    for reason, code in (("нет отзывов о компании", "СУПОРИШ"), ("просят сделать тестовое задание", "СУПОРИШ"), ("контракт с агентством не показывают", "АРТИШ"), ("завод Simmental", "КУРЕР")):
        check(f"не {code}: {reason}", code not in bot.guess_codes([reason]))
    for reason, code in (("платят за отзывы", "СУПОРИШ"), ("оплачиваемые задания с пополнением баланса", "СУПОРИШ"), ("контракт с Минобороны", "АРТИШ"), ("просят sim-карту на своё имя", "КУРЕР"), ("просят 200 евро за визу", "ПУЛ")):
        check(f"{code}: {reason}", code in bot.guess_codes([reason]))
    for text, want in (("хозяин забрал паспорт", "БЕДА"), ("Паспортамро корфармо гирифт", "БЕДА"), ("паспорт забрали и не отдают", "БЕДА"), ("нас не выпускают", "БЕДА"), ("хозяин не платит зарплату 2 месяца", "ЗАРПЛАТА"), ("нам не заплатили за работу", "ЗАРПЛАТА"), ("хозяин не платит и забрал паспорт", "БЕДА"), ("зарплату не дают", "ЗАРПЛАТА"),
                       ("я отправил им фото паспорта в вотсап что делать", "ПАСПОРТ"), ("фото паспорта отправила, что теперь?", "ПАСПОРТ"), ("я отправил паспорт и 200 долларов", "ОБМАНУЛИ"), ("паспортамро фиристодам", "ПАСПОРТ"),
                       ("Эълонро фиристодам, бинед", None), ("нужно ли отправлять паспорт?", None), ("за визу не платите", None),
                       ("Маошамро намедиҳанд", "ЗАРПЛАТА"), ("я отправил 500 долларов за визу", "ОБМАНУЛИ"), ("Ман 300 доллар фиристодам", "ОБМАНУЛИ"), ("меня обманули", "ОБМАНУЛИ"),
                       ("Склад в Польше, 2500 евро, жильё", None), ("не платите вперёд?", None), ("какие документы забрать с собой?", None), ("я отправил резюме, что дальше?", None),
                       ("нужен ли загранпаспорт?", None), ("Требуется водитель, зарплату не задерживаем, паспорт обязателен", None), ("можно ли держать деньги в банке?", None)):
        got = bot.in_trouble(text)
        check(f"беда: {text}", got == want, got)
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
    check("справки без разорванных строк", "\n  " not in "".join(bot.COUNTRY_INFO.values()))
    for kind, text, want in (("БЕДА", "второй месяц без зарплаты сижу", "ЗАРПЛАТА"), ("БЕДА", "нас держат силой и не платят", "БЕДА"), ("БЕДА", "второй месяц работаем, денег нет, хозяин говорит потом", "ЗАРПЛАТА"), ("БЕДА", "не дают уехать, требуют деньги", "БЕДА"), ("БЕДА", "заставляют работать без денег", "БЕДА"), ("БЕДА", "брат пропал на стройке", "БЕДА"), ("ОБМАНУЛИ", "они получили мой паспорт и пропали", "ПАСПОРТ"), ("ОБМАНУЛИ", "взяли паспорт и деньги и пропали", "ОБМАНУЛИ")):
        check(f"беду уточнили: {text}", simple.refine(kind, text) == want)
    for agency, lang in itertools.product(("нет", "Хлебозавод"), ("ru", "tj")):
        bot.judge = lambda ad, agency=agency: f"1 | С | Нормально | зарплата указана; уточните, кто работодатель\nАГЕНТСТВО | {agency} | RU"
        text = say(f"{lang} зелёный, работодатель {agency}", text=AD[lang])["text"]
        texts = tj if lang == "tj" else bot
        check(f"{lang} зелёный, работодатель {agency}: совет подходит", (texts.ADVICE_NOBODY in text, texts.ADVICE["Нормально"] in text) == (agency == "нет", agency != "нет"), text)
        check(f"{lang} зелёный, работодатель {agency}: без повтора", lang == "tj" or ("Кто работодатель" in text) == (agency != "нет"), text)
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
    bot.SLOW = ()  # подставной реестр отвечает сразу; отдельно это проверяет lithuania()
    bot.stats.count = bot.stats.vote = lambda *a, **k: None
    log, sys.stderr = sys.stderr, open(os.devnull, "w", encoding="utf-8")
    try:
        for part in (twins, menus, verdicts, troubles, agencies, lengths, no_models, confirmed, gaps, lithuania, over_limit, models, meaning):
            part()
    finally:
        sys.stderr = log
    print(f"Проверок: {count}. Сбоев: {len(bad)}")
    return not bad


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
