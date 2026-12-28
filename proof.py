"""Доказательство для 🔴. Модель иногда называет опасной честную вакансию, поэтому после 🔴 ей задают второй вопрос: какой это признак
и какими словами он написан в объявлении. Код проверяет, что такие слова там есть. Без доказательства остаётся 🟡 с вопросом."""
import re
from pathlib import Path

import simple

PROMPT = Path(__file__).resolve().parent / "prompt_proof.md"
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
SKILLED = re.compile(r"электрик|столяр|сварщ|водител|инженер|врач|программист|механик|техник|прораб|бухгалтер|каменщ|монтажник|маляр|плиточник|бригадир", re.I)
EASY = re.compile(r"без\s+опыта|опыт\w*\s+(?:не\s|необяз)|удал[её]н|онлайн", re.I)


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
    if not real or len(real) < len([q for q in quotes if q]) / 2:
        return "НЕТ", "", ""  # таких слов в объявлении нет: модель их придумала
    if number == 12 and not simple.WAR.search(ad):
        return "НЕТ", "", ""  # полицейский или военный билет для приёма на работу - не военная служба
    if number == 15 and not re.search(r"[a-zа-яё]{3}", re.sub(r"\[?\bпочта\b.*|\S*@\S*|gmail\S*|\w+\.(?:ru|com)", "", " ".join(real), flags=re.I), re.I):
        return "НЕТ", "", ""  # почта есть, а какая компания известная, модель не показала
    if number == 14 and SKILLED.search(ad) and not EASY.search(ad):
        return "НЕТ", "", ""  # опытный мастер столько и получает
    if number in RICH:
        sums = [float(re.sub(r"\D", "", n)) for n in re.findall(r"\d[\d .,]*(?=\s*(?:[-–—]|€|\$|евро|eur|usd|доллар))|(?<=[€$])\s?\d[\d .,]*", ad, re.I) if re.sub(r"\D", "", n)]
        if sums and max(s for s in sums if s < 100000 or s == min(sums)) < RICH[number]:
            return "НЕТ", "", ""
    return "ДА", number, " … ".join(real[:2])[:200]


def line(found):
    """Строка, которая хранится вместе с оценкой."""
    return "\n" + " | ".join([LINE, *map(str, found)])


def read(answer):
    """Доказательство из сохранённой оценки или None."""
    m = re.search(rf"^{LINE} \| (ДА|НЕТ) \| ([^|\n]*) \| ?(.*)$", answer, re.M)
    return m and (m[1], int(m[2]) if m[1] == "ДА" else m[2].strip(), m[3].strip())
