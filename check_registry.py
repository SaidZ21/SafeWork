"""SafeWork: проверка работодателя или агентства по официальным реестрам.

Автоматически (скрипт сам скачивает официальный реестр):
  NO  Норвегия        - реестр кадровых агентств Arbeidstilsynet
  PL  Польша          - реестр агентств занятости KRAZ
  UK  Великобритания  - реестр работодателей-спонсоров виз (Home Office)

Подсказки, как проверить вручную (у этих стран нет открытого реестра для скрипта
или проверка устроена иначе):
  TJ Таджикистан, KR Корея, RU Россия, DE Германия, IL Израиль, AE ОАЭ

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
import sys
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
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read()


# ---------- Норвегия ----------

NO_API = "https://data.arbeidstilsynet.no/bemanningsforetaksregisteret2/api/virksomheter"
NO_STATUS = {"Godkjent": "одобрено", "Ikke godkjent": "НЕ одобрено"}


@functools.lru_cache(None)
def load_norway():
    return json.loads(get(NO_API))


def check_norway(name):
    reg = load_norway()
    hits = [x for x in reg["data"] if match(name, x["navn"])]
    head = (f"Норвегия, реестр кадровых агентств Arbeidstilsynet "
            f"({len(reg['data'])} записей, данные от {reg['metadata']['datoTidGenerert'][:10]})")
    if not hits:
        return head, ["не найдено"]
    lines = []
    for x in hits[:5]:
        city = (x.get("forretningsadresse") or {}).get("poststed", "")
        status = NO_STATUS.get(x["godkjenningsstatus"], x["godkjenningsstatus"])
        lines.append(f"{x['navn']} (орг. № {x['organisasjonsnummer']}, {city}) - {status}")
    return head, lines


# ---------- Польша ----------

PL_API = "https://stor.praca.gov.pl/api/kraz/lista"


@functools.lru_cache(None)
def load_poland():
    body = json.dumps({"stronicowanie": {"strona": 0, "rozmiarStrony": 20000}}).encode()
    return json.loads(get(PL_API, body, {"Content-Type": "application/json"}))["lista"]


def check_poland(name):
    agencies = load_poland()
    hits = [x for x in agencies if match(name, x["nazwaAgencji"])]
    head = f"Польша, реестр агентств занятости KRAZ ({len(agencies)} записей)"
    if not hits:
        return head, ["не найдено"]
    lines = []
    for x in hits[:5]:
        flags = []
        if x.get("zawieszenie") == "tak":
            flags.append("деятельность ПРИОСТАНОВЛЕНА")
        if x.get("zakazProwDzialalnosci"):
            flags.append("ЗАПРЕТ на деятельность")
        foreigners = {"tak": "да", "nie": "нет"}.get(x.get("uslugiDlaCudzoziemcow"), "не указано")
        lines.append(f"{x['nazwaAgencji'].strip()} (№ {x['nrWRejestrze']} от {x['dataWpisu']}, "
                     f"{x['miejscowosc']}; работает с иностранцами: {foreigners}"
                     + (", " + ", ".join(flags) if flags else "") + ")")
    return head, lines


# ---------- Великобритания ----------

UK_PAGE = "https://www.gov.uk/api/content/government/publications/register-of-licensed-sponsors-workers"


@functools.lru_cache(None)
def load_uk():
    page = json.loads(get(UK_PAGE))
    csv_url = next(a["url"] for a in page["details"]["attachments"] if a["url"].endswith(".csv"))
    rows = list(csv.DictReader(io.StringIO(get(csv_url).decode("utf-8-sig", "replace"))))
    return page, rows


def check_uk(name):
    page, rows = load_uk()
    hits = [r for r in rows if match(name, r["Organisation Name"])]
    head = (f"Великобритания, реестр спонсоров рабочих виз ({len(rows)} записей, "
            f"обновлён {page['public_updated_at'][:10]})")
    if not hits:
        return head, ["не найдено. Без записи в реестре работодатель не может оформить рабочую "
                      "визу; если найдено не то, ищите по юридическому названию (Ltd, Limited)"]
    return head, [f"{r['Organisation Name']} ({r['Town/City'].strip()}) - {r['Route'].strip()}, "
                  f"{r['Type & Rating']}" for r in hits[:8]]


AUTO = {"NO": check_norway, "PL": check_poland, "UK": check_uk}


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
    "IL": """Израиль
- Работодатель иностранцев должен иметь разрешение Управления по делам населения
  и иммиграции (PIBA); рабочая виза - B/1.
- PIBA публикует списки лицензированных компаний:
  стройка: https://www.gov.il/BlobFolder/policy/authorized_corp_constructions/he/construction-list-2026.pdf
  сельское хозяйство: https://www.gov.il/BlobFolder/policy/agriculture_private_offices/he/agriculture-bureaus-list-en.pdf
- Попросите у компании регистрационный номер (ח.פ., 9 цифр) и найдите его в списке.""",
    "AE": """ОАЭ
- Министерство MoHRE выдаёт лицензии рекрутинговым агентствам только гражданам ОАЭ.
- Соискатель не должен платить агентству: оплату по закону несёт работодатель.
- Проверка агентства: https://www.mohre.gov.ae или телефон 600590000.""",
    "UK": """Великобритания
- Работодатель, который даёт рабочую визу, должен быть в реестре спонсоров
  (скрипт проверяет автоматически).
- Сезонные визы (ферма, птицефабрика) оформляют только операторы со статусом
  Seasonal Worker в этом реестре. Они не просят денег за визу и не присылают
  предложения через WhatsApp или Telegram.
- Посредники в сельском хозяйстве и пищевой промышленности должны иметь лицензию GLAA:
  https://www.gla.gov.uk""",
    "PL": """Польша
- Агентство занятости обязано быть в реестре KRAZ (скрипт проверяет автоматически):
  https://stor.praca.gov.pl/portal/#/kraz""",
    "NO": """Норвегия
- Кадровое агентство (bemanningsforetak) обязано быть в реестре Arbeidstilsynet
  (скрипт проверяет автоматически). Компанию можно найти и в https://www.brreg.no""",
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
    p.add_argument("--info", help="правила проверки: TJ, KR, RU, DE, IL, AE, UK, PL, NO или all")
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

    countries = [a.country.upper()] if a.country else list(AUTO)
    for name in a.names:
        print(f"=== {name}")
        for c in countries:
            try:
                head, lines = AUTO[c](name)
            except KeyError:
                print(f"{c}: автоматической проверки нет, см. --info {c}")
                continue
            except Exception as e:  # сеть, сайт реестра недоступен
                print(f"{c}: реестр недоступен ({e.__class__.__name__}: {e})")
                continue
            print(head)
            for line in lines:
                print("  " + line)
        print()
    print(NOTE)


if __name__ == "__main__":
    main()
