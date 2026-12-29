"""Узнаёт, на каком языке пишет человек: на таджикском (в том числе без букв ғ, ӣ, қ, ӯ, ҳ, ҷ) или на русском."""
import re

TJ_SURE = {"аст", "барои", "мехохам", "мекунам", "мепурсанд", "мегуянд", "медиханд", "боэътимод", "бовар",
           "ташаккур", "чихел", "хориҷа", "агентии", "ширкати", "намедиханд", "кардан", "гирифт", "гирифтанд", "корфармо", "корфармоям",
           "паспортамро", "мекуни", "мекунед", "мекунанд", "намедихад", "намедихам", "маошам", "маошаш", "фиристодам", "намегузорад", "намегузоранд", "мехохад"}
TJ_WORDS = {"ман", "маро", "шумо", "нест", "хаст", "кунам", "чи", "хел", "дорам", "рахмат", "кор", "пул", "ин", "кучо", "хуб",
            "лозим", "хона", "забон", "ройгон", "дар", "аз", "моҳе", "ба", "ва", "бояд", "чанд", "маош", "фиреб", "коргар", "эълон", "рузе", "мохе", "шуд", "салом"}


def tajik_words(text):
    """(все слова, сколько из них точно таджикские)"""
    words = re.findall(r"[а-яёғӣқӯҳҷ]+", text.lower())
    return words, sum(w in TJ_SURE | TJ_WORDS or re.search("[ғӣқӯҳҷ]", w) is not None for w in words)


def tajik_share(text):
    words, hits = tajik_words(text)
    return hits / max(len(words), 1)


def is_tajik(text):
    low = text.lower()
    if len(tajik_words(text)[0]) >= 20 and tajik_share(text) < 0.08:  # длинный русский текст: таджикской может быть только своя строка человека
        return any(hits >= 2 and hits / len(words) >= 0.3 for words, hits in map(tajik_words, low.split("\n")))
    words = set(re.findall(r"[а-яёъ]+", low))
    special = re.findall(r"[а-яёъғӣқӯҳҷ]*[ғӣқӯҳҷ][а-яёъғӣқӯҳҷ]*", text, re.I)
    if re.search("[әөұүіһңў]", low):  # казахский или узбекский
        return False
    if special and (len(special) > 1 or special[0][0].islower() or len(re.findall(r"\w+", text)) < 3 or (TJ_SURE | TJ_WORDS) & words):
        return True  # одно слово с большой буквы в русском тексте - скорее название города
    return bool(TJ_SURE & words) or len(TJ_WORDS & words) >= 2
