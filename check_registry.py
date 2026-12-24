"""SafeWork: проверка работодателя или агентства по официальным реестрам.

Автоматически (скрипт сам скачивает официальный реестр):
  NO  Норвегия        - реестр кадровых агентств Arbeidstilsynet
  PL  Польша          - реестр агентств занятости KRAZ
  UK  Великобритания  - реестр работодателей-спонсоров виз (Home Office)
  CZ  Чехия           - реестр агентств занятости Министерства труда
  LT  Литва           - список компаний временного трудоустройства (инспекция труда VDI)

Подсказки, как проверить вручную (у этих стран нет открытого реестра для скрипта
или проверка устроена иначе):
  TJ Таджикистан, KR Корея, RU Россия, DE Германия, AE ОАЭ, CN Китай

Примеры:
  python check_registry.py "Olden Job"                # все автоматические реестры
  python check_registry.py "R2A Bemanning" --country NO
  python check_registry.py --info KR                  # правила проверки для Кореи
  python check_registry.py --info all
"""
import argparse
import csv
import functools
import html
import http.cookiejar
import io
import json
import re
import socket
import time
import unicodedata
import urllib.parse
import urllib.request

UA = {"User-Agent": "SafeWork/1.0 (https://github.com/SaidZ21/SafeWork)"}

# Слова, которые не помогают при поиске названия: правовые формы компаний.
LEGAL_FORMS = [
    "SPÓŁKA Z OGRANICZONĄ ODPOWIEDZIALNOŚCIĄ", "SPOLKA Z OGRANICZONA ODPOWIEDZIALNOSCIA",
    "SP Z O O", "SP ZOO", "SPÓŁKA AKCYJNA", "LIMITED", "LTD", "PLC", "LLP",
    "ASA", "AS", "NUF", "AB", "GMBH", "OOO", "ООО",
    "SPOL S R O", "S R O", "SRO", "A S", "UZDAROJI AKCINE BENDROVE", "MAZOJI BENDRIJA", "UAB", "MB", "VSI",
]
PLAIN = {c: unicodedata.normalize("NFKD", chr(c))[0] for c in range(0xC0, 0x250) if unicodedata.decomposition(chr(c))}
PLAIN.update(str.maketrans({"Ł": "L", "ł": "l", "Ø": "O", "ø": "o", "Đ": "D", "đ": "d", "Æ": "AE", "æ": "ae", "ß": "ss"}))


def plain(name):
    """«Šiaulių» -> «Siauliu»: люди пишут названия без местных букв."""
    return name if name.isascii() else name.translate(PLAIN)


def norm(name):
    s = plain(name).upper().replace(".", " ")
    s = re.sub(r"[^\w ]", " ", s)
    s = " " + re.sub(r"\s+", " ", s) + " "
    for form in LEGAL_FORMS:
        s = s.replace(" " + plain(form) + " ", " ")
    return re.sub(r"\s+", " ", s).strip()


def match(name, candidate):
    """Название совпадает целыми словами: "Olden Job" не найдёт "Golden Jobs"."""
    key = norm(name)
    return bool(key) and re.search(r"(^| )" + re.escape(key) + r"( |$)", norm(candidate)) is not None


def get(url, data=None, headers=None):
    h = dict(UA, **(headers or {}))
    req = urllib.request.Request(url, data=data, headers=h)
    if not urllib.request.getproxies():  # сайт лежит: узнаём об этом за секунды, а не за две минуты
        socket.create_connection((urllib.parse.urlsplit(url).hostname, 443), timeout=5).close()
    with urllib.request.urlopen(req, timeout=40) as r:
        return r.read()


# ---------- Загрузка: (дата данных, строки), в строке только то, что нужно для ответа ----------

NO_API = "https://data.arbeidstilsynet.no/bemanningsforetaksregisteret2/api/virksomheter"
PL_API = "https://stor.praca.gov.pl/api/kraz/lista"
UK_PAGE = "https://www.gov.uk/api/content/government/publications/register-of-licensed-sponsors-workers"


@functools.lru_cache(None)
def load_norway():
    reg = json.loads(get(NO_API))
    return reg["metadata"]["datoTidGenerert"][:10], [
        [x["navn"].strip(), str(x.get("organisasjonsnummer") or ""), (x.get("forretningsadresse") or {}).get("poststed") or "",
         x.get("godkjenningsstatus") or ""] for x in reg["data"] if x.get("navn")]  # бывают записи без названия


@functools.lru_cache(None)
def load_poland():
    body = json.dumps({"stronicowanie": {"strona": 0, "rozmiarStrony": 20000}}).encode()
    rows = json.loads(get(PL_API, body, {"Content-Type": "application/json"}))["lista"]
    return time.strftime("%Y-%m-%d"), [
        [x["nazwaAgencji"].strip(), str(x.get("nrWRejestrze") or ""), x.get("miejscowosc") or "", x.get("uslugiDlaCudzoziemcow") or "",
         "zakaz" if x.get("zakazProwDzialalnosci") else "zawieszona" if x.get("zawieszenie") == "tak" else ""] for x in rows if x.get("nazwaAgencji")]


@functools.lru_cache(None)
def load_uk():
    page = json.loads(get(UK_PAGE))
    csv_url = next(a["url"] for a in page["details"]["attachments"] if a["url"].endswith(".csv"))
    rows = csv.DictReader(io.StringIO(get(csv_url).decode("utf-8-sig", "replace")))
    return page["public_updated_at"][:10], [
        [x["Organisation Name"].strip(), x["Town/City"].strip(), x["Route"].strip(), x["Type & Rating"].strip()] for x in rows]


CZ_FILE = "https://data.mpsv.cz/od/soubory/agentury-prace/agentury-prace.json"
LT_PAGE = "https://www.vdi.lt/Forms/LD_imones.aspx"


@functools.lru_cache(None)
def load_czechia():
    """В файле только агентства с действующим разрешением. Отметка «иностранцам» есть лишь у старых разрешений, поэтому она не используется."""
    today = time.strftime("%Y-%m-%d")
    return today, [[x["nazev"].strip(), x.get("ico") or "", "", "valid"] for x in json.loads(get(CZ_FILE))["polozky"]
                   if x.get("nazev") and any((p.get("platnostDo") or "9999") >= today for p in x["povoleni"])]


@functools.lru_cache(None)
def load_lithuania(pause=0.3):
    """Список разбит на страницы по десять строк. Программа листает их так же, как человек, кнопками внизу, и не торопится."""
    site = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    site.addheaders = list(UA.items())
    rows, number, data = [], 1, None
    while True:
        with site.open(LT_PAGE, data, timeout=30) as r:
            page = r.read().decode("utf-8", "replace")
        for tr in re.findall(r'<tr class="rg(?:Alt)?Row".*?</tr>', page, re.S):
            cells = [" ".join(html.unescape(re.sub("<[^>]+>", " ", td)).split()) for td in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
            name = cells[2][1:-1] if re.fullmatch(r'"[^"]*"', cells[2]) else cells[2]
            rows.append([name, cells[1], "", "listed"])
        now, last, total = map(int, re.search(r"Puslapis (\d+) iš (\d+), viso įrašų (\d+)", page).groups())
        if now != number:
            raise OSError("страница не открылась")
        if now == last:
            break
        buttons = re.findall(r"__doPostBack\(&#39;([^&]+)&#39;,&#39;&#39;\)\"[^>]*>(.*?)</a>", page, re.S)
        names = [(re.sub("<[^>]+>", "", text), target) for target, text in buttons]
        number += 1
        target = dict(names).get(str(number)) or [t for text, t in names if text == "..."][-1]
        form = {html.unescape(k): html.unescape(v) for k, v in re.findall(r'<input type="hidden" name="([^"]+)"[^>]*? value="([^"]*)"', page)}
        data = urllib.parse.urlencode({**form, "__EVENTTARGET": target, "__EVENTARGUMENT": ""}).encode()
        time.sleep(pause)
    if len(rows) != total:
        raise OSError("список пришёл не целиком")
    return time.strftime("%Y-%m-%d"), rows


# Страницы, где человек может поискать сам, если реестр не ответил боту
PAGE = {"NO": "https://www.arbeidstilsynet.no/bemanningsvirksomhet/", "PL": "https://stor.praca.gov.pl/portal/#/kraz",
        "UK": "https://www.gov.uk/government/publications/register-of-licensed-sponsors-workers",
        "CZ": "https://mpsv.gov.cz/hledani-agentur-prace", "LT": LT_PAGE}
LOAD = {"NO": load_norway, "PL": load_poland, "UK": load_uk, "CZ": load_czechia, "LT": load_lithuania}
AUTO = list(LOAD)


# ---------- Поиск ----------

def search(name, rows):
    """(точные совпадения, похожие). «Olden Job sp. z o.o.» для «Olden Job» точное, «Big Olden Job» похожее."""
    key = norm(name)
    if not key:
        return [], []
    hint = max(key.split(), key=len)  # быстрый отбор: в британском реестре больше 140 тысяч строк
    hits = [x for x in rows if hint in plain(x[0]).upper() and match(name, x[0])]
    exact = [x for x in hits if any(norm(part) == key for part in re.split(r"\bt/a\b|\btrading as\b", x[0], flags=re.I))]
    return exact, sorted((x for x in hits if x not in exact), key=lambda x: (not norm(x[0]).startswith(key), len(x[0])))


WORDS = {"Godkjent": "одобрено", "Ikke godkjent": "НЕ одобрено", "Søknad under behandling": "заявка ещё рассматривается, пока НЕ одобрено", "tak": "работает с иностранцами", "nie": "с иностранцами не работает",
         "zakaz": "деятельность ЗАПРЕЩЕНА", "zawieszona": "деятельность ПРИОСТАНОВЛЕНА", "visa": "даёт визы",
         "valid": "разрешение действует", "listed": "может отправлять работников в другие фирмы"}


def problem(country, row):
    """Почему через это агентство нельзя ехать, хотя в реестре оно есть: stopped, foreigners или None.
    В Норвегии работать можно только с одобрением: «заявка рассматривается» и незнакомый статус тоже не годятся."""
    if country == "NO":
        return None if row[3].strip().lower() == "godkjent" else "stopped"
    if country == "PL":
        return "stopped" if row[4] else "foreigners" if row[3] == "nie" else None
    return None


def describe(country, rows, words=WORDS, most=3):
    """Строки реестра словами, не больше most. Британский реестр даёт строку на каждый вид визы, они собираются в одну."""
    out = {}
    for x in rows:
        if country == "UK":
            out.setdefault((x[0], x[1]), []).append(x[2])
        elif country == "NO":
            out[x[0], x[1]] = [x[2], "№ " + x[1], words.get(x[3], x[3])]
        else:
            out[x[0], x[1]] = [x[2], "№ " + x[1] if x[1] else "", *(words.get(w, "") for w in x[3:])]
    lines = []
    for (title, second), rest in list(out.items())[:most]:
        if country == "UK":
            rest = [second, words["visa"] + " " + ", ".join(dict.fromkeys(rest))]
        lines.append(", ".join(x for x in [title, *rest] if x))
    return lines


# ---------- Правила проверки по странам ----------

CHECKED = "24.12.2026"  # когда справки ниже сверялись с источниками. Меняете справку - поменяйте дату
INFO = {
    "TJ": """Таджикистан
- Агентству, которое отправляет людей на работу за границу, нужна лицензия Министерства труда,
  её выдаёт Миграционная служба.
- Открытого списка лицензий я не нашёл. Попросите у агентства номер лицензии
  и проверьте его в министерстве, +992 37 250 32-32 или info@mehnat.tj.""",
    "KR": """Корея
- По программе EPS (виза E-9) набирает только государство. В Таджикистане это Агентство
  по трудоустройству за рубежом при Министерстве труда.
- Нужно сдать экзамен по корейскому языку, EPS-TOPIK.
- Если частное агентство или человек в Telegram обещает эту программу за деньги,
  это признак обмана.""",
    "RU": """Россия
- Гражданам Таджикистана виза не нужна. Для работы нужен патент.
- Документы на патент подают в МВД в течение 30 дней после въезда.
- Цель въезда лучше сразу указать «работа». Её указывают до поездки в приложении ruID.
  Если приехали с другой целью, её можно изменить в заявлении на патент.
- Агентство, которое отправляет работников в другие компании, должно быть
  в реестре аккредитованных агентств Роструда https://rostrud.gov.ru
- Компанию можно найти по названию или ИНН на https://egrul.nalog.ru""",
    "DE": """Германия
- Посреднику нельзя брать деньги вперёд. Платить можно, только когда трудовой договор
  уже заключён, и не больше 2000 евро.
- Агентству, которое отправляет работников в другие фирмы (Zeitarbeit), нужно разрешение
  Erlaubnis zur Arbeitnehmerüberlassung. Попросите его копию.
- Компанию можно найти на https://www.handelsregister.de""",
    "AE": """ОАЭ
- Работник ничего не платит агентству, за подбор платит работодатель.
- Лицензию агентства проверяют в министерстве MoHRE, https://www.mohre.gov.ae
  или телефон 600590000.""",
    "UK": """Великобритания
- Работодатель, который даёт рабочую визу, должен быть в государственном реестре спонсоров.
  Напишите мне название, я проверю.
- Сезонные визы на фермы и птицефабрики оформляют только шесть операторов. Это AGRI-HR, Concordia,
  Fruitful Jobs, HOPS Labour Solutions, Pro-Force и RE Recruitment.
- Операторы не берут денег за место и не присылают предложения в WhatsApp и Telegram.
  Визовый сбор вы платите сами, на сайте gov.uk, а не посреднику.
- Посреднику на фермах и пищевых заводах нужна лицензия Fair Work Agency.""",
    "PL": """Польша
- Агентство должно быть в государственном реестре KRAZ. Напишите мне название, я проверю.
  Сам реестр здесь https://stor.praca.gov.pl/portal/#/kraz
- За поиск работы агентство не может брать с вас деньги.""",
    "NO": """Норвегия
- Кадровое агентство должно быть одобрено инспекцией труда Arbeidstilsynet.
  Напишите мне название, я проверю.
- Если заявка агентства ещё рассматривается, отправлять людей на работу ему пока нельзя.
- Компанию можно найти на https://www.brreg.no""",
    "CZ": """Чехия
- Агентство должно быть в реестре Министерства труда. Напишите мне название, я проверю.
  Сам реестр здесь https://mpsv.gov.cz/hledani-agentur-prace
- За поиск работы агентство не может брать деньги с вас. Вычитать их из зарплаты тоже нельзя.
- Для работы дольше трёх месяцев нужна карта работника, zaměstnanecká karta.""",
    "LT": """Литва
- Отправлять работников в другие фирмы может только компания из списка инспекции труда VDI.
  Напишите мне название, я проверю. Сам список здесь https://www.vdi.lt/Forms/LD_imones.aspx
- Для любой работы, кроме сезонной, нужен литовский вид на жительство, leidimas laikinai gyventi.
  Пока его не выдали, работать нельзя.
- С 1 ноября 2026 года его нельзя оформить на месте, если вы въехали в Литву по шенгенской визе.""",
    "CN": """Китай
- До поездки работодатель должен получить для вас разрешение, 外国人工作许可通知.
  С ним вы оформляете рабочую визу Z.
- По туристической или деловой визе работать нельзя. Штраф от 5000 до 20 000 юаней,
  могут выслать и закрыть въезд.
- Места для простых рабочих ограничены. Специалистам обычно нужны диплом и два года опыта.
- У посредника должна быть лицензия 人力资源服务许可证. Брать с вас залог он не может.
- Китайскую фирму можно найти на https://www.gsxt.gov.cn. За пределами Китая этот сайт
  открывается не всегда.""",
}
SOURCE = {
    "TJ": "https://mehnat.tj",
    "KR": "https://www.eps.go.kr",
    "RU": "закон 115-ФЗ, статья 13.3, и https://онлайнинспекция.рф/reminder/243",
    "DE": "https://www.gesetze-im-internet.de/sgb_3/__296.html",
    "AE": "https://u.ae/en/information-and-services/jobs/Find-a-job/searching-for-a-job",
    "UK": "https://www.gov.uk/guidance/seasonal-work-on-farms-guidance-for-workers",
    "PL": "закон о рынке труда от 20.03.2025, статья 321",
    "NO": "https://www.arbeidstilsynet.no/godkjenninger/godkjente-bemanningsforetak/",
    "CZ": "закон 435/2004 о занятости, параграфы 58 и 89",
    "LT": "https://vdi.lrv.lt/lt/laikinasis-idarbinimas/ и закон о положении иностранцев, статья 44",
    "CN": "закон КНР о въезде и выезде, статьи 43, 62 и 80, и правила для агентств 2023 года, статьи 5 и 27",
}
INFO = {c: f"{text}\n\nПроверено {CHECKED}. Источник {SOURCE[c]}" for c, text in INFO.items()}

NOTE = """Важно:
- Реестр подтверждает, что агентство существует, но не то, что объявление от него.
  Мошенники называются именами настоящих компаний. Сверьте телефон и почту из
  объявления с официальным сайтом компании.
- В реестры агентств входят только посредники. Прямой работодатель (завод, отель)
  в них быть не должен."""


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("names", nargs="*", help="название компании или агентства")
    p.add_argument("--country", help="NO, PL, UK, CZ или LT (по умолчанию все)")
    p.add_argument("--info", help="правила проверки: TJ, KR, RU, DE, AE, CN, UK, PL, NO, CZ, LT или all")
    a = p.parse_args()

    if a.info:
        codes = INFO if a.info.lower() == "all" else [a.info.upper()]
        for c in codes:
            print(INFO.get(c, f"нет данных для {c}"), end="\n\n")
        if not a.names:
            return
    if not a.names:
        p.print_help()
        return

    countries = [a.country.upper()] if a.country else AUTO
    for name in a.names:
        print(f"=== {name}")
        for c in countries:
            if c not in LOAD:
                print(f"{c}: автоматической проверки нет, см. --info {c}")
                continue
            try:
                date, rows = LOAD[c]()
            except Exception as e:  # сеть, сайт реестра недоступен
                print(f"{c}: реестр недоступен ({e.__class__.__name__}: {e})")
                continue
            exact, similar = search(name, rows)
            print(f"{c}: {len(rows)} записей, данные от {date}")
            for title, found in (("совпадает", exact), ("похоже", similar)):
                for line in describe(c, found, most=5):
                    print(f"  {title}: {line}")
            if not exact and not similar:
                print("  не найдено")
        print()
    print(NOTE)


if __name__ == "__main__":
    main()
