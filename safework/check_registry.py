"""SafeWork: проверка работодателя или агентства по официальным реестрам.

Автоматически (скрипт сам скачивает официальный реестр):
  NO  Норвегия        - реестр кадровых агентств Arbeidstilsynet
  PL  Польша          - реестр агентств занятости KRAZ
  UK  Великобритания  - реестр работодателей-спонсоров виз (Home Office)
  CZ  Чехия           - реестр агентств занятости Министерства труда
  LT  Литва           - список компаний временного трудоустройства (инспекция труда VDI)
  RU  Россия          - реестр аккредитованных агентств занятости Роструда
  SK  Словакия        - агентства и посредники из списков ÚPSVaR
  LV  Латвия          - агентства с лицензией NVA
  HR  Хорватия        - агентства из списка Министерства труда
  RS  Сербия          - агентства временного трудоустройства из реестра Министерства труда
  RO  Румыния         - посредники из реестра ANOFM
  KR  Корея           - платные агентства занятости из списка Министерства труда
  DE  Германия        - фирмы с разрешением отправлять работников в другие компании (Bundesagentur für Arbeit)
  AE  ОАЭ             - центры по найму домашних работников, одобренные MoHRE

Подсказки, как проверить вручную (у этих стран нет открытого реестра для скрипта
или проверка устроена иначе):
  TJ Таджикистан, CN Китай

Примеры:
  python -m safework.check_registry "Olden Job"                # все автоматические реестры
  python -m safework.check_registry "R2A Bemanning" --country NO
  python -m safework.check_registry --info KR                  # правила проверки для Кореи
  python -m safework.check_registry --info all
"""
import argparse
import csv
import datetime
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
import zipfile
from xml.etree import ElementTree

UA = {"User-Agent": "SafeWork/1.0 (https://github.com/SaidZ21/SafeWork)"}

# Слова, которые не помогают при поиске названия: правовые формы компаний.
LEGAL_FORMS = [
    "SPÓŁKA Z OGRANICZONĄ ODPOWIEDZIALNOŚCIĄ", "SPOLKA Z OGRANICZONA ODPOWIEDZIALNOSCIA",
    "SP Z O O", "SP ZOO", "SPÓŁKA AKCYJNA", "LIMITED", "LTD", "PLC", "LLP",
    "ASA", "AS", "NUF", "AB", "GMBH", "OOO", "ООО",
    "SPOL S R O", "S R O", "SRO", "A S", "UZDAROJI AKCINE BENDROVE", "MAZOJI BENDRIJA", "UAB", "MB", "VSI",
    "ОБЩЕСТВО С ОГРАНИЧЕННОЙ ОТВЕТСТВЕННОСТЬЮ", "АКЦИОНЕРНОЕ ОБЩЕСТВО", "ЧАСТНОЕ АГЕНТСТВО ЗАНЯТОСТИ", "ЧАЗ", "ПАО", "ЗАО", "АО",
    "SABIEDRĪBA AR IEROBEŽOTU ATBILDĪBU", "SIA", "ZA PRIVREMENO ZAPOŠLJAVANJE", "J D O O", "D O O", "DOO", "S R L", "SRL", "S C",
    "주식회사", "유한회사", "주",
    "UG HAFTUNGSBESCHRÄNKT", "CO KGAA", "CO KG", "CO OHG", "MBH", "AG", "KG", "UG", "E K", "LLC", "L L C",
]
PLAIN = {c: unicodedata.normalize("NFKD", chr(c))[0] for c in range(0xC0, 0x250) if unicodedata.decomposition(chr(c))}
PLAIN.update(str.maketrans({"Ł": "L", "ł": "l", "Ø": "O", "ø": "o", "Đ": "D", "đ": "d", "Æ": "AE", "æ": "ae", "ß": "ss", "Ё": "Е", "ё": "е"}))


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
        site = urllib.parse.urlsplit(url)
        socket.create_connection((site.hostname, 443 if site.scheme == "https" else 80), timeout=5).close()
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


# ---------- Реестры, которые страны выкладывают файлом Excel или одной страницей ----------

RU_FILE = "https://rostrud.gov.ru/upload/odata/chaz.xlsx"
SK_PAGE = "https://www.upsvr.gov.sk/sluzby-zamestnanosti/nestatne-sluzby-zamestnanosti/agentury-docasneho-zamestnavania.html?page_id=13034"
SK_PAGE2 = "https://www.upsvr.gov.sk/sluzby-zamestnanosti/nestatne-sluzby-zamestnanosti/sprostredkovanie-zamestnania-za-uhradu.html?page_id=13025"
LV_PAGE = "https://www.nva.gov.lv/lv/darbiekartosanas-pakalpojumi"
HR_PAGE = "http://apzp.mrms.hr/Home/Agencije"
RS_PAGE = "https://www.minrzs.gov.rs/sr/registri/sektor-za-rad-i-zaposljavanje"
RO_PAGE = "https://www.anofm.ro/registrul-national-al-furnizorilor-de-servicii-de-ocupare-acreditati/"
XML = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def excel(data):
    """Листы файла .xlsx: в каждом список строк {буква столбца: текст}."""
    book = zipfile.ZipFile(io.BytesIO(data))
    read = lambda name: ElementTree.fromstring(book.read(name))
    words = ["".join(t.text or "" for t in s.iter(XML + "t")) for s in read("xl/sharedStrings.xml")]
    files = {r.get("Id"): r.get("Target") for r in read("xl/_rels/workbook.xml.rels")}
    out = []
    for sheet in read("xl/workbook.xml").iter(XML + "sheet"):
        target = files[next(v for k, v in sheet.attrib.items() if k.endswith("}id"))]
        rows = []
        for row in read("xl/" + target.removeprefix("/xl/")).iter(XML + "row"):
            cells = {}
            for c in row.iter(XML + "c"):
                value = c.find(XML + "v")
                text = "".join(t.text or "" for t in c.iter(XML + "t")) if value is None else words[int(value.text)] if c.get("t") == "s" else value.text
                if text and text.strip():
                    cells[re.match("[A-Z]+", c.get("r")).group()] = " ".join(text.split())
            rows.append(cells)
        out.append(rows)
    return out


def file_link(page, words):
    """Адрес файла на странице реестра: имя файла меняется при каждом обновлении."""
    text = get(page).decode("utf-8", "replace")
    links = [html.unescape(x) for x in re.findall(r'href="([^"]+)"', text)]
    found = next((x for x in links if re.search(words, urllib.parse.unquote(x), re.I)), None)
    if not found:
        raise OSError("на странице реестра нет файла")
    return urllib.parse.quote(urllib.parse.urljoin(page, found), safe=":/?&=%+")


def day_in(text):
    """«…k_14.12.2026_1.xlsx» -> 2026-12-14. Если даты нет, сегодня."""
    found = re.findall(r"(\d\d)[.-](\d\d)[.-](20\d\d)", text)
    return "-".join(reversed(found[-1])) if found else time.strftime("%Y-%m-%d")


def full(rows, least):
    """Одна строка на фирму, самая хорошая из её записей. Если строк подозрительно мало, файл изменился и верить ему нельзя."""
    best, order = {}, ("valid", "agent", "bankrupt", "paused", "revoked", "zakaz")
    for x in rows:
        key = x[1] or norm(x[0])
        if key not in best or order.index(x[3]) < order.index(best[key][3]):
            best[key] = x
    if len(best) < least:
        raise OSError("реестр пришёл не целиком")
    return list(best.values())


RU_FORM = r"\b(?:ООО|ПАО|НАО|ЗАО|ОАО|АО)\b"


def russian_name(text):
    """«ОБЩЕСТВО С ОГРАНИЧЕННОЙ ОТВЕТСТВЕННОСТЬЮ "ХЭНДИМЕНС",ООО "ХДМ"» -> «ХЭНДИМЕНС / ХДМ»."""
    text = re.sub(r"(?:общество с ограниченной ответственностью|(?:публичное |закрытое |открытое )?акционерное общество)", "ООО", text, flags=re.I)
    names = [n for n in (" ".join(re.sub(r"[\"«»“”]", " ", part).split()).strip(" ,") for part in re.split(RU_FORM, text, flags=re.I)) if n]
    out = []
    for n in names:
        if norm(n) not in map(norm, out):
            out.append(n)
    return " / ".join(out[:2])


@functools.lru_cache(None)
def load_russia():
    """Реестр аккредитованных агентств Роструда. Отозванные тоже нужны: о них бот предупреждает."""
    state = lambda s: "paused" if "приостан" in s else "valid" if s.startswith("действует") else "revoked"
    rows = [[russian_name(x["D"]), x.get("G", ""), "", state(x.get("N", "").lower())] for x in excel(get(RU_FILE))[0][1:] if x.get("D")]
    return time.strftime("%Y-%m-%d"), full([x for x in rows if x[0]], 1000)


@functools.lru_cache(None)
def load_slovakia():
    """Агентства временного трудоустройства и посредники. Это два разных списка одного ведомства."""
    link, today, rows = file_link(SK_PAGE, r"zoznam_ADZ.*\.xlsx"), time.strftime("%Y%m%d"), []
    for x in excel(get(link))[1]:
        if not x.get("F") or not x.get("G", "").replace(" ", "").isdigit():
            continue
        stop = re.findall(r"pozastav[^\d]*(\d\d)\.(\d\d)\.(\d{4})\s*-\s*(\d\d)\.(\d\d)\.(\d{4})", x.get("C", ""), re.I)
        paused = any(a[2] + a[1] + a[0] <= today <= a[5] + a[4] + a[3] for a in stop)
        rows.append([x["F"], x["G"].replace(" ", ""), x.get("K", ""), "revoked" if x.get("D") or x.get("E") else "paused" if paused else "valid"])
    rows = full(rows, 300)
    known = {x[1] for x in rows if x[3] == "valid"}
    agents = [[x["B"], x["A"], "", "agent"] for x in excel(get(file_link(SK_PAGE2, r"zoznam_SZU.*\.xlsx")))[1] if x.get("B") and x.get("A", "").isdigit()]
    return day_in(link), full([x for x in rows if x[3] != "agent"] + [x for x in agents if x[1] not in known], 1000)


@functools.lru_cache(None)
def load_latvia():
    """Лицензии Государственного агентства занятости NVA. Срок в файле записан или датой, или числом дней."""
    today, rows = datetime.date.today(), []
    for x in excel(get(file_link(LV_PAGE, r"/media/11426/")))[0]:
        if x.get("A", "").isdigit() and x.get("B"):
            days, date = re.fullmatch(r"(\d{5})(?:\.0)?", x.get("I", "")), re.search(r"(\d\d)\.(\d\d)\.(\d{4})", x.get("I", ""))
            until = datetime.date(1899, 12, 30) + datetime.timedelta(int(days.group(1))) if days else datetime.date(*map(int, reversed(date.groups()))) if date else today
            city = [p.strip() for p in x.get("D", "").split(",") if not re.search(r"LV\W?\d", p)]
            rows.append([x["B"], x.get("C", ""), city[-1] if city else "", "valid" if until >= today else "revoked"])
    return today.isoformat(), full(rows, 100)


@functools.lru_cache(None)
def load_croatia():
    rows = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", get(HR_PAGE).decode("utf-8", "replace"), re.S):
        x = [" ".join(html.unescape(re.sub("<[^>]+>", " ", td)).split()) for td in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
        if len(x) > 3 and x[1]:
            rows.append([x[1], "", x[2].split(",")[0].title(), "bankrupt" if "stečaj" in x[3] else "paused" if "mirovanj" in x[3] else "valid"])
    return time.strftime("%Y-%m-%d"), full(rows, 200)


@functools.lru_cache(None)
def load_serbia():
    """Агентства временного трудоустройства. На втором листе фирмы, которым эту работу запретили."""
    active, banned = excel(get(file_link(RS_PAGE, r"привремено.*\.xlsx")))[:2]
    today, rows = time.strftime("%Y-%m-%d"), []
    for x in active[1:]:
        if x.get("B") and x.get("C"):
            number = re.search(r"Матични број:?\s*(\d+)", x["C"])
            until = re.findall(r"истека[^:]*:\s*(\d\d)\.(\d\d)\.(\d{4})", x.get("D", ""))
            over = until and "-".join(reversed(until[-1])) < today or re.search("одузет|укинут|престан", x.get("E", ""), re.I)
            rows.append([serbian_name(x["B"]), number.group(1) if number else "", "", "revoked" if over else "valid"])
    rows += [[serbian_name(x["B"]), "", "", "zakaz"] for x in banned[1:] if x.get("B")]
    return day_in(active[0].get("F", "")), full(rows, 50)


SERBIAN = dict(zip("АБВГДЂЕЖЗИЈКЛЉМНЊОПРСТЋУФХЦЧЏШабвгдђежзијклљмнњопрстћуфхцчџш",
                   "A B V G D Đ E Ž Z I J K L Lj M N Nj O P R S T Ć U F H C Č Dž Š a b v g d đ e ž z i j k l lj m n nj o p r s t ć u f h c č dž š".split()))


def serbian_name(text):
    """«Agencija za privremeno zapošljavanje DEKRA OUTSOURCING DOO BEOGRAD» -> «DEKRA OUTSOURCING». Кириллица переводится в латиницу."""
    text = "".join(SERBIAN.get(c, c) for c in text)
    text = re.sub(r"agencija za (?:privremeno )?zapo[sš]ljavanje", " ", text, flags=re.I)
    parts = [" ".join(p.split()).strip(" -,") for p in re.split(r"\bd\.?\s?o\.?\s?o\b\.?", text, flags=re.I)]
    return next((p for p in parts if p), text.strip())


@functools.lru_cache(None)
def load_romania():
    """Фирмы, которым разрешено посредничество в трудоустройстве. В файле есть и те, кто только консультирует, они не нужны."""
    link = file_link(RO_PAGE, r"activi.*\.xlsx")
    rows = [[x["B"], x.get("E", ""), x.get("C", "").split(",")[-1].strip().title(), "valid"] for x in excel(get(link))[0] if "MEDIERE" in x.get("F", "") and x.get("B")]
    return day_in(link), full(rows, 200)


KR_PAGE = "https://www.data.go.kr/data/15068777/fileData.do"
KR_SITE = "https://www.data.go.kr"


@functools.lru_cache(None)
def load_korea():
    """Платные агентства занятости, которые зарегистрированы в Корее. В списке только название и место, обновляется он раз в год.
    Одинаковых названий много, поэтому все места одного названия собраны в одну строку."""
    number = re.search(r"fn_fileDataDown\('15068777', '([^']+)'", get(KR_PAGE).decode("utf-8", "replace")).group(1)
    info = json.loads(get(f"{KR_SITE}/tcs/dss/selectFileDataDownload.do?publicDataPk=15068777&publicDataDetailPk={number}"))
    text = get(f"{KR_SITE}/cmm/cmm/fileDownload.do?atchFileId={info['atchFileId']}&fileDetailSn={info.get('fileDetailSn') or 1}").decode("cp949", "replace")
    day = re.search(r"_(20\d\d)(\d\d)(\d\d)", json.dumps(info, ensure_ascii=False))
    names = {}
    for x in list(csv.reader(io.StringIO(text)))[1:]:
        if len(x) > 2 and x[2].strip():
            name = " ".join(re.sub(r"\(주\)|㈜|주식회사|유한회사", " ", x[2]).split())  # это корейское «ООО»
            names.setdefault(name or x[2].strip(), []).append(korean_city(x[1]))
    if len(names) < 5000:  # сейчас в списке почти 13 тысяч названий
        raise OSError("список пришёл не целиком")
    rows = [[name, korean_letters(name).capitalize() if HANGUL.search(name) else "", ", ".join(list(dict.fromkeys(cities))[:3]), "korea", len(cities)] for name, cities in names.items()]
    return "-".join(day.groups()) if day else time.strftime("%Y-%m-%d"), rows


HANGUL = re.compile("[가-힣]")
FIRST = "к к н т т р м п п с с  ч ч чх кх тх пх х".split(" ")  # с чего начинается слог
MIDDLE = "а э я е о е ё е о ва вэ ве ё у во ве ви ю ы ый и".split()
LAST = ["", *"к к к н н н т ль к м ль ль ль ль ль м п п т т н т т к т п т".split()]
VOICED = {0: "г", 3: "д", 7: "б", 12: "дж"}  # между гласными эти звуки звонкие


def korean_letters(text):
    """«하나인력» -> «хана инрёк»: примерно так корейские названия пишут по-русски."""
    out, end = "", ""
    for c in text.replace("서울", "сеул").replace("인력", " инрёк"):
        code = ord(c) - 0xAC00
        if not 0 <= code < 11172:
            out, end = out + c, ""
            continue
        start, last = code // 588, LAST[code % 28]
        first = VOICED[start] if start in VOICED and end and end not in "ктп" else FIRST[start]
        if end == "ль" and first in ("", "р"):
            out, first = (out[:-2], "р") if not first else (out[:-1], "л")
        out += first + MIDDLE[code % 588 // 28] + last
        end = last or "а"
    return " ".join(out.split())


def korean_city(place):
    """«경기도 안산시 상록구» -> «Ансан», «서울특별시 금천구» -> «Сеул»."""
    words = place.split() or [""]
    word = words[0] if len(words) == 1 or re.search("(?:특별|광역|자치)시$", words[0]) else words[1]
    return korean_letters(re.sub("(?:특별자치시|통합특별시|특별시|광역시|시|군|구)$", "", word) or word).capitalize()


SOUNDS = [x.split(":") for x in ("yeo:о eo:о eu:у ae:е ya:а yo:о yu:у ye:е oo:у ee:и ch:ч kh:к ph:п th:т sh:с ng:н дж:ч чх:ч кх:к пх:п тх:т "
                                 "a:а b:п c:к d:т e:е f:п g:к h:х i:и j:ч k:к l:р m:м n:н o:о p:п r:р s:с t:т u:у v: w: y:и z:с "
                                 "г:к д:т б:п ж:ч з:с ш:с щ:с ц:с л:р ё:о ю:у я:а э:е ы:у й: в: ь: ъ:").split()]


def by_ear(text):
    """Название на слух: «Хана инрёк», «Hana Inryeok» и «하나인력» дают одно и то же."""
    text = re.sub("ин[рл]ек", "инрёк", korean_letters(text).lower().replace("seoul", "сеул"))
    for a, b in SOUNDS:
        text = text.replace(a, b)
    return re.sub(r"(.)\1+", r"\1", re.sub("[^а-я]", "", text))


DE_PAGE = "https://spitzenverbaende.arbeitsagentur.de/"
AE_PAGE = "https://mohre.gov.ae/en/services/approved-services-centers/domestic-workers-services-centers"
ABROAD = {"Polen": "🇵🇱", "Litauen": "🇱🇹", "Österreich": "🇦🇹", "Frankreich": "🇫🇷", "Slowakei": "🇸🇰", "Ungarn": "🇭🇺", "Tschechien": "🇨🇿", "Kroatien": "🇭🇷",
          "Rumänien": "🇷🇴", "Lettland": "🇱🇻", "Niederlande": "🇳🇱", "Slowenien": "🇸🇮", "Bulgarien": "🇧🇬", "Estland": "🇪🇪"}


@functools.lru_cache(None)
def load_germany():
    """Все, у кого есть разрешение отправлять работников в другие компании. Список обновляется каждый день, филиалы одной фирмы собраны в одну строку."""
    text, names = get(DE_PAGE + "json/gesamt.json").decode("utf-8-sig", "replace"), {}
    for x in json.loads(text[text.index("["):text.rindex("]") + 1]):
        city = re.sub(r" [IVX]+$", "", x["ort"].split(",")[0]) + ("" if x["staat"] == "Deutschland" else " " + ABROAD.get(x["staat"], x["staat"]))
        names.setdefault(" ".join(" ".join((x["name1"], x["name2"], x["name3"])).split()), []).append(city)
    if len(names) < 5000:  # сейчас в списке больше 13 тысяч фирм
        raise OSError("список пришёл не целиком")
    return time.strftime("%Y-%m-%d"), [[name, "", ", ".join(list(dict.fromkeys(cities))[:3]), "listed"] for name, cities in names.items()]


@functools.lru_cache(None)
def load_emirates():
    """Центры по найму домашних работников. У каждого есть своя страница на сайте министерства, все они перечислены в карте сайта."""
    rows = []
    for link, slug in re.findall(r"<loc>(https://mohre\.gov\.ae/en/services/approved-services-centers-new1/([^<]+))</loc>", get("https://mohre.gov.ae/sitemap.xml").decode("utf-8-sig", "replace")):
        if re.search("domestic|tadbeer|maids|housekeeping|auxiliary-labor", slug):
            name = re.sub(r"-(?:llc.*|l-?l-?[cs]\b.*|l-c-c|sole-proprietorship.*|s-?p-?[cs]\b.*|o-?p-?c|one-person)$", "", re.sub(r"-[0-9a-f]{7,8}$", "", slug))
            rows.append([name.replace("-", " ").title(), "", link, "domestic"])
    if len(rows) < 60:  # сейчас их больше 130
        raise OSError("список пришёл не целиком")
    return time.strftime("%Y-%m-%d"), rows


# Страницы, где человек может поискать сам, если реестр не ответил боту
PAGE = {"NO": "https://www.arbeidstilsynet.no/bemanningsvirksomhet/", "PL": "https://stor.praca.gov.pl/portal/#/kraz",
        "UK": "https://www.gov.uk/government/publications/register-of-licensed-sponsors-workers",
        "CZ": "https://mpsv.gov.cz/hledani-agentur-prace", "LT": LT_PAGE,
        "RU": "https://rostrud.gov.ru/reyestr/akkreditatsiya-chastnykh-agentstv-zanyatosti/", "SK": SK_PAGE, "LV": LV_PAGE, "HR": HR_PAGE, "RS": RS_PAGE, "RO": RO_PAGE, "KR": KR_PAGE, "DE": DE_PAGE, "AE": AE_PAGE}
LOAD = {"RU": load_russia, "KR": load_korea, "DE": load_germany, "PL": load_poland, "LT": load_lithuania, "LV": load_latvia, "UK": load_uk,  # в этом порядке бот называет страны
        "CZ": load_czechia, "SK": load_slovakia, "RO": load_romania, "HR": load_croatia, "RS": load_serbia, "NO": load_norway, "AE": load_emirates}
AUTO = list(LOAD)


# ---------- Поиск ----------

def search(name, rows):
    """(точные совпадения, похожие). «Olden Job sp. z o.o.» для «Olden Job» точное, «Big Olden Job» похожее."""
    key = norm(name)
    if not key:
        return [], []
    hint = max(key.split(), key=len)  # быстрый отбор: в британском реестре больше 140 тысяч строк
    hits = [x for x in rows if hint in plain(x[0]).upper() and match(name, x[0])]
    exact = [x for x in hits if any(norm(part) == key for part in re.split(r"\bt/a\b|\btrading as\b| / ", x[0], flags=re.I))]
    return exact, sorted((x for x in hits if x not in exact), key=lambda x: (not norm(x[0]).startswith(key), len(x[0])))


def search_korea(name, rows):
    """По-корейски название ищется точно, русскими и латинскими буквами на слух. На слух совпадение может быть только похожим."""
    if HANGUL.search(name):
        key = norm(name).replace(" ", "")
        same = [(norm(x[0]).replace(" ", ""), x) for x in rows]
        return [x for n, x in same if n == key], [x for n, x in same if n != key and n.startswith(key) and len(key) > 1]
    exact, similar = search(name, rows)
    ear = by_ear(name)
    return exact, similar + [x for x in rows if len(ear) > 5 and x not in exact and x not in similar and by_ear(x[0]) == ear]


WORDS = {"Godkjent": "одобрено", "Ikke godkjent": "НЕ одобрено", "Søknad under behandling": "заявка ещё рассматривается, пока НЕ одобрено", "tak": "работает с иностранцами", "nie": "с иностранцами не работает",
         "zakaz": "деятельность ЗАПРЕЩЕНА", "zawieszona": "деятельность ПРИОСТАНОВЛЕНА", "visa": "даёт визы",
         "valid": "разрешение действует", "listed": "может отправлять работников в другие фирмы", "paused": "работа ПРИОСТАНОВЛЕНА", "revoked": "разрешение ОТОЗВАНО или закончилось",
         "bankrupt": "идёт БАНКРОТСТВО", "agent": "посредник, зарегистрирован",
         "domestic": "адрес и телефон есть по ссылке", "many": "агентств с таким названием {}, спросите адрес"}


def problem(country, row):
    """Почему через это агентство нельзя ехать, хотя в реестре оно есть: stopped, foreigners, lapsed, bankrupt или None.
    В Норвегии работать можно только с одобрением: «заявка рассматривается» и незнакомый статус тоже не годятся."""
    if country == "NO":
        return None if row[3].strip().lower() == "godkjent" else "stopped"
    if country == "PL":
        return "stopped" if row[4] else "foreigners" if row[3] == "nie" else None
    if row[3] in ("paused", "revoked", "zakaz"):
        return "lapsed" if country == "RU" else "stopped"  # в России без аккредитации нельзя только отправлять работников в другие компании
    return "bankrupt" if row[3] == "bankrupt" else None


def describe(country, rows, words=WORDS, most=3):
    """Строки реестра словами, не больше most. Британский реестр даёт строку на каждый вид визы, они собираются в одну."""
    out = {}
    for x in rows:
        if country == "UK":
            out.setdefault((x[0], x[1]), []).append(x[2])
        elif country == "KR":
            out[x[0], ""] = [x[2], words["many"].format(x[4]) if x[4] > 3 else ""]
        elif country == "NO":
            out[x[0], x[1]] = [x[2], "№ " + x[1], words.get(x[3], x[3])]
        else:
            out[x[0], x[1]] = [x[2], "№ " + x[1] if x[1] else "", *(words.get(w, "") for w in x[3:])]
    lines = []
    letters = {x[0]: x[1] for x in rows} if country == "KR" else {}
    for (title, second), rest in list(out.items())[:most]:
        title += f" ({letters[title]})" if letters.get(title) else ""
        if country == "UK":
            rest = [second, words["visa"] + " " + ", ".join(dict.fromkeys(rest))]
        lines.append(", ".join(x for x in [title, *rest] if x))
    return lines


# ---------- Правила проверки по странам ----------

CHECKED = "24.12.2026"  # когда справки ниже сверялись с источниками. Меняете справку - поменяйте дату
CHECKED_LATER = dict.fromkeys(("RU", "SK", "LV", "HR", "RS", "RO", "KR", "DE", "AE"), "26.12.2026")
INFO = {
    "TJ": """Таджикистан
- Агентству, которое отправляет людей на работу за границу, нужна лицензия Министерства труда,
  её выдаёт Миграционная служба.
- Открытого списка лицензий я не нашёл. Попросите у агентства номер лицензии
  и проверьте его в министерстве, +992 37 250 32-32 или info@mehnat.tj.""",
    "KR": """Корея
- По программе EPS (виза E-9) набирает только государство. В Таджикистане это Агентство
  по трудоустройству за рубежом при Министерстве труда.
- Нужно сдать экзамен по корейскому языку, EPS-TOPIK. В 2026 году он стоил 330 сомони,
  записывали людей от 18 до 39 лет.
- Если частное агентство или человек в Telegram обещает эту программу за деньги,
  это признак обмана.
- Агентства, которые ищут работу внутри Кореи, должны быть там зарегистрированы.
  Напишите мне название, лучше по-корейски, я проверю. Список там обновляют раз в год.""",
    "RU": """Россия
- Гражданам Таджикистана виза не нужна. Для работы нужен патент.
- Документы на патент подают в МВД в течение 30 дней после въезда.
- Цель въезда лучше сразу указать «работа». Её указывают до поездки в приложении ruID.
  Если приехали с другой целью, её можно изменить в заявлении на патент.
- Агентство, которое отправляет работников в другие компании, должно быть
  в реестре Роструда. Напишите мне название, я проверю.
  Сам реестр здесь https://rostrud.gov.ru/reyestr/akkreditatsiya-chastnykh-agentstv-zanyatosti/
- Компанию можно найти по названию или ИНН на https://egrul.nalog.ru""",
    "DE": """Германия
- Посреднику нельзя брать деньги вперёд. Платить можно, только когда трудовой договор
  уже заключён, и не больше 2000 евро.
- Агентству, которое отправляет работников в другие фирмы (Zeitarbeit), нужно разрешение
  Erlaubnis zur Arbeitnehmerüberlassung. Напишите мне название, я проверю.
  Сам список здесь https://spitzenverbaende.arbeitsagentur.de
- Компанию можно найти на https://www.handelsregister.de""",
    "AE": """ОАЭ
- Работник ничего не платит агентству, за подбор платит работодатель.
- Лицензию агентства проверяют в министерстве MoHRE, https://www.mohre.gov.ae
  или телефон 600590000.
- Нянь, горничных и других домашних работников могут набирать только центры, которые одобрил MoHRE.
  Напишите мне название, я проверю.""",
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
    "SK": """Словакия
- Агентству, которое отправляет работников в другие фирмы, нужно разрешение ведомства ÚPSVaR.
  Напишите мне название, я проверю.
- Брать деньги с работника агентство не может, за подбор платит работодатель.""",
    "LV": """Латвия
- Агентству нужна лицензия агентства занятости NVA, даже если оно работает бесплатно.
  Напишите мне название, я проверю.
- Сам список здесь https://www.nva.gov.lv/lv/darbiekartosanas-pakalpojumi""",
    "HR": """Хорватия
- Агентства внесены в список Министерства труда. Напишите мне название, я проверю.
  Сам список здесь http://apzp.mrms.hr/Home/Agencije
- Для работы нужно разрешение, dozvola za boravak i rad.""",
    "RS": """Сербия
- Агентству, которое отправляет работников в другие фирмы, нужно разрешение Министерства труда.
  Напишите мне название, я проверю.
- В том же реестре есть фирмы, которым эту работу запретили. О них я тоже предупрежу.""",
    "RO": """Румыния
- Посредники в трудоустройстве внесены в реестр агентства занятости ANOFM.
  Напишите мне название, я проверю.
- В этом реестре только посредники. Если фирмы там нет, попросите у неё номер разрешения.""",
}
SOURCE = {
    "TJ": "https://mehnat.tj",
    "KR": "https://www.eps.go.kr, https://asiaplus.news и список агентств " + KR_PAGE,
    "RU": "закон 115-ФЗ, статья 13.3, и https://онлайнинспекция.рф/reminder/243",
    "DE": "https://www.gesetze-im-internet.de/sgb_3/__296.html",
    "AE": "https://u.ae/en/information-and-services/jobs/Find-a-job/searching-for-a-job",
    "UK": "https://www.gov.uk/guidance/seasonal-work-on-farms-guidance-for-workers",
    "PL": "закон о рынке труда от 20.03.2025, статья 321",
    "NO": "https://www.arbeidstilsynet.no/godkjenninger/godkjente-bemanningsforetak/",
    "CZ": "закон 435/2004 о занятости, параграфы 58 и 89",
    "LT": "https://vdi.lrv.lt/lt/laikinasis-idarbinimas/ и закон о положении иностранцев, статья 44",
    "SK": SK_PAGE,
    "LV": LV_PAGE,
    "HR": "https://eures.europa.eu/living-and-working/living-and-working-conditions-europe/living-and-working-conditions-croatia_hr",
    "RS": RS_PAGE,
    "RO": RO_PAGE,
    "CN": "закон КНР о въезде и выезде, статьи 43, 62 и 80, и правила для агентств 2023 года, статьи 5 и 27",
}
INFO = {c: f"{text}\n\nПроверено {CHECKED_LATER.get(c, CHECKED)}. Источник {SOURCE[c]}" for c, text in INFO.items()}

NOTE = """Важно:
- Реестр подтверждает, что агентство существует, но не то, что объявление от него.
  Мошенники называются именами настоящих компаний. Сверьте телефон и почту из
  объявления с официальным сайтом компании.
- В реестры агентств входят только посредники. Прямой работодатель (завод, отель)
  в них быть не должен."""


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("names", nargs="*", help="название компании или агентства")
    p.add_argument("--country", help="код страны, например RU или PL (по умолчанию все)")
    p.add_argument("--info", help="правила проверки: код страны, например KR, или all")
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
            exact, similar = (search_korea if c == "KR" else search)(name, rows)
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
