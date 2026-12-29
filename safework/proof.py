"""Доказательство для 🔴. Модель иногда называет опасной честную вакансию, поэтому после 🔴 ей задают второй вопрос: какой это признак
и какими словами он написан в объявлении. Код проверяет, что такие слова там есть. Без доказательства остаётся 🟡 с вопросом."""
import re
from pathlib import Path

from . import simple

PROMPT = Path(__file__).resolve().parent.parent / "prompts" / "prompt_proof.md"
LINE = "ДОКАЗАТЕЛЬСТВО"
SIGNS = {  # номер в prompt_proof.md -> (что увидит человек, метка для таджикского ответа)
    1: ("Просят деньги за работу или оформление", "ПУЛ"),
    2: ("Паспорт или документы остаются не у вас", "ШИНОСНОМА"),
    3: ("Долг, штраф за уход или работа без оплаты", "ҚАРЗ"),
    4: ("Не дают свободно уйти или связаться с близкими", "ОЗОДӢ"),
    5: ("Зовут работать без договора или нужной визы", "БЕҲУҶҶАТ"),
    6: ("Обещают визу или въезд в обход правил", "САРҲАД"),
    7: ("Нужно вложить свои деньги", "МАБЛАҒ"),
    8: ("Лёгкие деньги за простые задания в интернете", "СУПОРИШ"),
    9: ("Обещают большой доход, а что за работа, не ясно", "ДАРОМАД"),
    10: ("Знакомства, работа для взрослых или развлечение гостей", "АНКЕТА"),
    11: ("Платят за каждого приведённого человека", "ОДАМ"),
    12: ("Связано с военной службой или зоной боёв", "АРТИШ"),
    13: ("Похоже на перевозку людей, чужих денег или посылок", "БОР"),
    14: ("Оплата слишком высокая для такой работы", "ДАРОМАД"),
    15: ("Известная компания, а почта личная", "НОМ"),
}
RICH = {9: 2500, 14: 4000}  # с какой суммы в месяц доход считается слишком большим
US = re.compile(r"\bСША\b|\bUSA?\b|\bв\s+Америке\b|Нью-?\s?Йорк|Лос-?\s?Анджелес|Чикаго|Майами|Калифорни|Флорид", re.I)  # там и за простую работу платят больше
ABOUT = {  # о чём обязательно должна быть цитата, иначе модель привела не ту фразу
    2: re.compile(r"паспорт|докум|\bдок(?:и|ов|ам)\b|\bзагран|\bксив|виз|карт|\bвнж\b|шиноснома|ҳуҷҷат|passport|document|permit", re.I),
    11: re.compile(r"\d|плат|бонус|деньг|процент|вознагражд|служб|контракт|военн|пул|pay|\$|€|₽", re.I),
}
# известная компания для признака 15: без такого названия почта на бесплатном сервисе - обычное дело для маленькой фирмы
BRAND = re.compile(r"amazon|амазон|nestl|нестле|\bdhl\b|\bups\b|fedex|\bikea|икеа|\blidl|лидл|kaufland|\bbmw\b|бмв|mercedes|мерседес|volkswagen|фольксваген|\baudi\b|porsche|tesla|тесла|samsung|самсунг|hyundai|х[её]ндай|\blg\b"
                   r"|coca|кока|pepsi|пепси|mcdonald|макдональд|starbucks|старбакс|marriott|марриотт|hilton|хилтон|hyatt|хаятт|emirates|\bzara\b|h&m|adidas|адидас|\bnike\b|siemens|сименс|bosch|\bбош\b|apple|google|яндекс|yandex|\bozon|озон\b|wildberries|вайлдберриз"
                   r"|газпром|сбер|роснефт|лукойл|магнит\b|пят[её]рочк|milka|милка|ferrero|lindt|philips|unilever|procter|airbus|boeing|walmart|carrefour|decathlon|tesco|costco", re.I)
PAPERS = re.compile(r"виз|договор|докум|оформ|шартнома|раводид|visa|contract|cash", re.I)
WAGE = re.compile(r"зарплат|\bзп\b|з/п|оклад|маош|\d\s*(?:€|₽|руб\w*|евро)?\s*(?:/|в)\s*(?:недел|месяц|мес\b|час|день|смен)", re.I)
# слова о плате, которых не бывает в обычной фразе про зарплату
FEE = re.compile(r"услуг|стоимост|стоит|взнос|сбор|депозит|залог|задат|предоплат|комисси|оформл|\bвиз|приглашени|удерж|вычет|вычит|\bс\s+(?:\w+\s+)?(?:зарплат|зп)|\bиз\s+(?:\w+\s+)?(?:зарплат|зп)|заплат|\bплат[ия]т|оплати|перевед|внес|\bотда|платн|половин|забира|снима|сним[еу]|себе\b"
                 r"|мегирем|месупор|медиҳед|нигоҳ\s+медор|пардохт", re.I)
OWN_WAY = re.compile(r"расход\w*[^.\n]{0,20}(?:перел[её]т|билет|дорог|виз)", re.I)  # билет и визу человек часто оплачивает сам, это не плата посреднику
SKILLED = re.compile(r"электрик|столяр|сварщ|водител|инженер|врач|программист|механик|техник|прораб|бухгалтер|каменщ|монтажник|маляр|плиточник|бригадир", re.I)
HUGE = re.compile(r"(?<![\d.,])[1-9]\d{1,2}[ .]?\d{3}\s*(?:€|\$|евро|eur|usd|доллар\w*)(?!\s*(?:/|в|за)\s*год)|[€$]\s?[1-9]\d{1,2}[ .]?\d{3}(?!\d|\s*(?:/|в|за)\s*год)", re.I)  # от 10 000 в месяц не платят и мастеру
EASY = re.compile(r"без\s+опыта|опыт\w*\s+(?:не\s|необяз)|удал[её]н|онлайн", re.I)


def number_of(text):
    """«1 500», «900,00», «4.300» -> число."""
    return float(re.sub(r"\D", "", re.sub(r"[.,]\d{1,2}$", "", re.sub(r"[^\d.,]", "", text).strip(".,"))) or 0)


def question(ad):
    return PROMPT.read_text(encoding="utf-8").replace("{ad}", ad)


def plain(text):
    return re.sub(r"[^a-zа-яё0-9ғӣқӯҳҷ]+", "", text.lower().replace("ё", "е"))


def is_real(quote, ad):
    """Есть ли такие слова в объявлении. Модель иногда меняет окончание или порядок слов, поэтому хватает трёх четвертей слов."""
    whole = plain(ad)
    if len(plain(quote)) >= (3 if re.search(r"\d", quote) else 5) and all(plain(x) in whole for x in re.split(r"…|\.{3}", quote)):
        return True
    words = [w[:5] for w in re.findall(r"[a-zа-яё0-9ғӣқӯҳҷ]{4,}", quote.lower())]
    return len(words) >= 3 and sum(w in ad.lower() for w in words) >= .75 * len(words)


def exact(quote, ad):
    """Фраза так, как она стоит в объявлении. Если модель её пересказала, берём самое похожее место из текста."""
    if all(plain(x) in plain(ad) for x in re.split(r"…|\.{3}", quote)):
        return quote
    words = {w[:5] for w in re.findall(r"[a-zа-яё0-9ғӣқӯҳҷ]{4,}", quote.lower())}
    parts = [p.strip(" -–—•,") for p in re.split(r"(?<=[.!?;])\s+|\n", ad) if p.strip()]
    best = max(parts, key=lambda p: (sum(w in p.lower() for w in words), -len(p)))
    return best if len(best) <= 160 else best[:160].rsplit(" ", 1)[0] + "…"


def copied(quotes, number):
    """Цитата взята не из объявления, а из описания признака в вопросе."""
    sign = re.search(rf"^{number}\. (.+)$", PROMPT.read_text(encoding="utf-8"), re.M)
    return bool(quotes and sign) and all(len(plain(q)) >= 12 and plain(q) in plain(sign[1]) for q in quotes)


def clean(answer):
    """Модель прямо ответила, что признаков обмана нет."""
    lines = [x.strip(" *`|") for x in answer.splitlines() if x.strip()]
    return bool(lines) and re.match(r"НЕТ\b", lines[0]) is not None and not re.search(r"\bДА\b", answer)


def check(answer, ad):
    """Ответ на второй вопрос -> («ДА», номер, цитата), («НЕТ», вопрос, "") или None, если ответ не по формату."""
    line = next((x for x in answer.splitlines() if re.match(r"\W*(?:ДА|НЕТ)\b", x.strip(), re.I)), "")
    parts = [p.strip() for p in line.strip().strip("`*| ").split("|")]
    if parts[0].upper().strip("*. ") == "НЕТ":
        return "НЕТ", (parts[1] if len(parts) > 1 else "")[:200], ""
    number = re.search(r"\d+", parts[1]) if len(parts) > 2 else None
    if not number or int(number[0]) not in SIGNS:
        return None
    number = int(number[0])
    quotes = [q.strip(" «»\"'“”") for part in parts[2:] for q in part.split("~")]
    real = [q for q in quotes if is_real(q, ad)]
    if not real and number == 9 and EASY.search(ad):  # модель повторила признак вместо цитаты, а сумму и «без опыта» код видит сам
        real = [m[0].strip() for m in re.finditer(r"\d[\d .,]{0,24}(?:[-–—]\s{0,3}\d[\d .,]{0,24})?(?:€|\$|евро|доллар\w*)", ad, re.I) if number_of(re.split("[-–—]", m[0])[-1]) >= RICH[9]][:1]
        quotes = real
    if not real and copied(quotes, number):
        return None  # вместо фразы из объявления модель повторила сам признак. Это не ответ, поэтому 🔴 остаётся
    if not real or len(real) < len([q for q in quotes if q]) / 2:
        return "НЕТ", "", ""  # таких слов в объявлении нет: модель их придумала
    if number in ABOUT and not ABOUT[number].search(" ".join(real)):
        return "НЕТ", "", ""
    if number == 5 and all(WAGE.search(q) and not PAPERS.search(q) for q in real):
        return "НЕТ", "", ""  # фраза об оплате ничего не говорит о договоре и визе
    if number == 1 and (all(WAGE.search(q) and not FEE.search(q) for q in real) or OWN_WAY.search(" ".join(real)) and not re.search(r"услуг|агентств|посредник|менеджер|оформл", " ".join(real), re.I)):
        return "НЕТ", "", ""  # фраза о том, сколько и когда платят человеку, или о билете за свой счёт
    if number == 5 and all(re.search(r"\bпом(?:о[гщж]|ага)\w*", q, re.I) and not re.search(r"\bбез\b|g-?1|k-?eta|турист|на\s+месте|прибыти", q, re.I) for q in real):
        return "НЕТ", "", ""  # помощь с визой - это не работа без визы
    if number == 12 and not (simple.WAR.search(ad) and simple.WAR.search(" ".join(real))):
        return "НЕТ", "", ""  # полицейский или военный билет для приёма на работу - не военная служба
    if number == 15 and not BRAND.search(ad):
        return "НЕТ", "", ""
    if number == 15 and not re.search(r"[a-zа-яё]{3}", re.sub(r"\[?\bпочта\b.*|\S*@\S*|gmail\S*|\w+\.(?:ru|com)", "", " ".join(real), flags=re.I), re.I):
        return "НЕТ", "", ""  # почта есть, а какая компания известная, модель не показала
    if number == 14 and SKILLED.search(ad) and not EASY.search(ad) and not HUGE.search(ad):
        return "НЕТ", "", ""  # опытный мастер столько и получает
    if number == 9 and re.search(r"\bопыт\w*\s[^\n]{0,40}\bот\s+\d", ad, re.I) and not re.search(r"без\s+опыта|опыт\w*\s+(?:не\s|необяз)", ad, re.I):
        return "НЕТ", "", ""  # опыт требуют, значит, это не лёгкие деньги для новичка
    if number in RICH:
        sums = [number_of(n) for n in re.findall(r"\d[\d .,]{0,24}(?=\s{0,3}(?:[-–—]|€|\$|евро|eur|usd|доллар))|(?<=[€$])\s?\d[\d .,]{0,24}", ad, re.I) if number_of(n)]
        if sums and max(s for s in sums if s < 100000 or s == min(sums)) < (5000 if number == 14 and US.search(ad) and re.search(r"\$|\bUSD\b|доллар", ad, re.I) else RICH[number]):
            return "НЕТ", "", ""
    shown = list(dict.fromkeys(exact(q, ad).replace("|", " ").strip(" .") for q in real[:2]))
    return "ДА", number, " … ".join(shown)


def line(found):
    """Строка, которая хранится вместе с оценкой."""
    return "\n" + " | ".join([LINE, *map(str, found)])


def read(answer):
    """Доказательство из сохранённой оценки или None."""
    m = re.search(rf"^{LINE} \| (ДА|НЕТ) \| ([^|\n]*) \| ?(.*)$", answer, re.M)
    return m and (m[1], int(m[2]) if m[1] == "ДА" else m[2].strip(), m[3].strip())
