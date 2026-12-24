"""SafeWork: проверка работодателя или агентства по официальным реестрам.

Автоматически (скрипт сам скачивает официальный реестр):
  NO  Норвегия        - реестр кадровых агентств Arbeidstilsynet
  PL  Польша          - реестр агентств занятости KRAZ
  UK  Великобритания  - реестр работодателей-спонсоров виз (Home Office)

Подсказки, как проверить вручную (у этих стран нет открытого реестра для скрипта
или проверка устроена иначе):
  TJ Таджикистан, KR Корея, RU Россия, DE Германия, AE ОАЭ

Примеры:
  python check_registry.py "Olden Job"                # все автоматические реестры
  python check_registry.py "R2A Bemanning" --country NO
  python check_registry.py --info KR                  # правила проверки для Кореи
  python check_registry.py --info all
"""
import argparse
import csv
import functools
import io
import json
import re
import socket
import time
import urllib.parse
import urllib.request

UA = {"User-Agent": "SafeWork/1.0 (https://github.com/SaidZ21/SafeWork)"}

# Слова, которые не помогают при поиске названия: правовые формы компаний.
LEGAL_FORMS = [
    "SPÓŁKA Z OGRANICZONĄ ODPOWIEDZIALNOŚCIĄ", "SPOLKA Z OGRANICZONA ODPOWIEDZIALNOSCIA",
    "SP Z O O", "SP ZOO", "SPÓŁKA AKCYJNA", "LIMITED", "LTD", "PLC", "LLP",
    "ASA", "AS", "NUF", "AB", "GMBH", "OOO", "ООО",
]


def norm(name):
    s = name.upper().replace(".", " ")
    s = re.sub(r"[^\wÆØÅĄĆĘŁŃÓŚŹŻ ]", " ", s)
    s = " " + re.sub(r"\s+", " ", s) + " "
    for form in LEGAL_FORMS:
        s = s.replace(" " + form + " ", " ")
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
        [x["navn"].strip(), str(x["organisasjonsnummer"]), (x.get("forretningsadresse") or {}).get("poststed") or "",
         x["godkjenningsstatus"]] for x in reg["data"]]


@functools.lru_cache(None)
def load_poland():
    body = json.dumps({"stronicowanie": {"strona": 0, "rozmiarStrony": 20000}}).encode()
    rows = json.loads(get(PL_API, body, {"Content-Type": "application/json"}))["lista"]
    return time.strftime("%Y-%m-%d"), [
        [x["nazwaAgencji"].strip(), str(x["nrWRejestrze"]), x["miejscowosc"] or "", x.get("uslugiDlaCudzoziemcow") or "",
         "zakaz" if x.get("zakazProwDzialalnosci") else "zawieszona" if x.get("zawieszenie") == "tak" else ""] for x in rows]


@functools.lru_cache(None)
def load_uk():
    page = json.loads(get(UK_PAGE))
    csv_url = next(a["url"] for a in page["details"]["attachments"] if a["url"].endswith(".csv"))
    rows = csv.DictReader(io.StringIO(get(csv_url).decode("utf-8-sig", "replace")))
    return page["public_updated_at"][:10], [
        [x["Organisation Name"].strip(), x["Town/City"].strip(), x["Route"].strip(), x["Type & Rating"].strip()] for x in rows]


LOAD = {"NO": load_norway, "PL": load_poland, "UK": load_uk}
AUTO = list(LOAD)


# ---------- Поиск ----------

def search(name, rows):
    """(точные совпадения, похожие). «Olden Job sp. z o.o.» для «Olden Job» точное, «Big Olden Job» похожее."""
    key = norm(name)
    if not key:
        return [], []
    hint = max(key.split(), key=len)  # быстрый отбор: в британском реестре больше 140 тысяч строк
    hits = [x for x in rows if hint in x[0].upper() and match(name, x[0])]
    exact = [x for x in hits if any(norm(part) == key for part in re.split(r"\bt/a\b|\btrading as\b", x[0], flags=re.I))]
    return exact, sorted((x for x in hits if x not in exact), key=lambda x: (not norm(x[0]).startswith(key), len(x[0])))


WORDS = {"Godkjent": "одобрено", "Ikke godkjent": "НЕ одобрено", "tak": "работает с иностранцами", "nie": "с иностранцами не работает",
         "zakaz": "деятельность ЗАПРЕЩЕНА", "zawieszona": "деятельность ПРИОСТАНОВЛЕНА", "visa": "даёт визы"}


def allowed(country, row):
    """Может ли агентство сейчас работать: строка в реестре есть и у тех, кому это запретили."""
    return row[3] != "Ikke godkjent" if country == "NO" else not row[4] if country == "PL" else True


def describe(country, rows, words=WORDS, most=3):
    """Строки реестра словами, не больше most. Британский реестр даёт строку на каждый вид визы, они собираются в одну."""
    out = {}
    for x in rows:
        if country == "UK":
            out.setdefault((x[0], x[1]), []).append(x[2])
        elif country == "NO":
            out[x[0], x[1]] = [x[2], "№ " + x[1], words.get(x[3], x[3])]
        else:
            out[x[0], x[1]] = [x[2], "№ " + x[1], words.get(x[3], ""), words.get(x[4], "")]
    lines = []
    for (title, second), rest in list(out.items())[:most]:
        if country == "UK":
            rest = [second, words["visa"] + " " + ", ".join(dict.fromkeys(rest))]
        lines.append(", ".join(x for x in [title, *rest] if x))
    return lines


# ---------- Правила проверки по странам ----------

INFO = {
    "TJ": """Таджикистан
- Агентства, которые трудоустраивают граждан за рубежом, обязаны иметь лицензию
  Министерства труда, миграции и занятости населения.
- Открытого реестра лицензий на сайте mehnat.tj нет. Попросите у агентства номер
  лицензии и сверьте его: +992 37 250 32-32, info@mehnat.tj.""",
    "KR": """Корея (виза E-9, программа EPS)
- Таджикистан участвует в EPS. Набор идёт через государство: в Таджикистане его ведёт
  Агентство по трудоустройству за рубежом при Минтруде (EPS-центр в Душанбе),
  в Корее - государственная служба HRD Korea.
- Частное агентство или человек в Telegram, который обещает работу в Корее по EPS
  за деньги, - признак мошенничества.
- Официальный сайт программы: https://www.eps.go.kr""",
    "RU": """Россия
- Гражданам Таджикистана виза не нужна. Для работы нужен патент.
- Документы на патент подают в МВД в течение 30 дней после въезда:
  https://онлайнинспекция.рф/reminder/243
- Цель въезда должна быть «работа». Её указывают до поездки в заявлении о въезде,
  в приложении ruID.
- Частные агентства, которые направляют работников к другим компаниям
  (предоставление персонала), должны быть в реестре аккредитованных частных агентств
  занятости Роструда: https://rostrud.gov.ru/rostrud/deyatelnost/?CAT_ID=6919
- Существование компании, её ИНН и руководителя можно проверить в ЕГРЮЛ:
  https://egrul.nalog.ru""",
    "DE": """Германия
- Общего открытого реестра лицензий нет.
- Частному посреднику по трудоустройству лицензия не нужна, но закон запрещает брать
  предоплату: платить можно только после подписания трудового договора, не больше
  2000 евро вместе с НДС (§ 296 SGB III).
- Агентство, которое сдаёт работников в аренду другим компаниям (Zeitarbeit), должно
  иметь разрешение Агентства по труду (Erlaubnis zur Arbeitnehmerüberlassung).
  Попросите копию и уточните в Bundesagentur für Arbeit.
- Существование компании: https://www.handelsregister.de""",
    "AE": """ОАЭ
- Министерство MoHRE выдаёт лицензии рекрутинговым агентствам только гражданам ОАЭ.
- Соискатель не должен платить агентству: оплату по закону несёт работодатель.
- Проверка агентства: https://www.mohre.gov.ae или телефон 600590000.""",
    "UK": """Великобритания
- Работодатель, который даёт рабочую визу, должен быть в реестре спонсоров.
- Сезонные визы (ферма, птицефабрика) оформляют только операторы со статусом
  Seasonal Worker в этом реестре. Они не просят денег за визу и не присылают
  предложения через WhatsApp или Telegram.
- Посредники в сельском хозяйстве и пищевой промышленности должны иметь лицензию GLAA:
  https://www.gla.gov.uk""",
    "PL": """Польша
- Агентство занятости обязано быть в реестре KRAZ:
  https://stor.praca.gov.pl/portal/#/kraz""",
    "NO": """Норвегия
- Кадровое агентство (bemanningsforetak) обязано быть в реестре Arbeidstilsynet. Компанию можно найти и в https://www.brreg.no""",
}

NOTE = """Важно:
- Реестр подтверждает, что агентство существует, но не то, что объявление от него.
  Мошенники называются именами настоящих компаний. Сверьте телефон и почту из
  объявления с официальным сайтом компании.
- В реестры агентств входят только посредники. Прямой работодатель (завод, отель)
  в них быть не должен."""


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("names", nargs="*", help="название компании или агентства")
    p.add_argument("--country", help="NO, PL или UK (по умолчанию - все три)")
    p.add_argument("--info", help="правила проверки: TJ, KR, RU, DE, AE, UK, PL, NO или all")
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
