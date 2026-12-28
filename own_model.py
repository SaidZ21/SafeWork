"""Своя лёгкая модель: насколько объявление похоже на обман. Работает на сервере бота, без ключей и без интернета.

Это среднее двух оценок: по словам и фразам (веса в weights.json.gz) и маленькой нейросети (net.onnx).
Нужна, только когда не отвечает Gemini. Обучена на русском, поэтому другие языки не оценивает.
Библиотеки из requirements.txt необязательны: без них, без файлов модели или при любом сбое chance возвращает None,
и бот работает так, как работал без своей модели. Выключить её можно переменной OWN_MODEL=off.
"""
import gzip
import json
import math
import os
import re
import sys
import threading
from collections import Counter
from pathlib import Path

from language import is_tajik

FOLDER = Path(__file__).resolve().parent / "data" / "own_model"
HIGH, SOME = 0.8, 0.4       # пороги выбраны на 132 объявлениях, проверены на других 130
SHORT = 40                  # в более коротком тексте слишком мало слов для оценки
WINDOW, PARTS = 256, 5      # длинный текст сеть читает частями и берёт самую опасную
PHONE = re.compile(r"\+?\d[\d\s()\-]{8,}\d")
LINK = re.compile(r"https?://\S+|@\w+")

_lock = threading.Lock()
_ready = None               # None - ещё не загружали, False - загрузить не вышло, иначе (веса, словарь, сеть)


def load():
    """Загружает модель при первой надобности: пока отвечает Gemini, бот не тратит на неё время и память."""
    global _ready
    with _lock:
        if _ready is None:
            try:
                import numpy
                import onnxruntime
                from tokenizers import Tokenizer
                with gzip.open(FOLDER / "weights.json.gz", "rt", encoding="utf-8") as f:
                    weights = json.load(f)
                words = Tokenizer.from_file(str(FOLDER / "tokenizer.json"))
                words.no_truncation()
                net = onnxruntime.InferenceSession(str(FOLDER / "net.onnx"), providers=["CPUExecutionProvider"])
                _ready = weights, words, net, numpy
            except Exception as e:
                print(f"своя модель не загрузилась: {e.__class__.__name__}", file=sys.stderr)
                _ready = False
    return _ready


def russian(text):
    """Оценивать можно только русский текст достаточной длины."""
    cyrillic, latin, other = (len(re.findall(letters, text, re.I)) for letters in ("[а-яё]", "[a-z]", "[әөұүіһңўїє]"))
    return cyrillic >= SHORT and cyrillic >= latin and other <= cyrillic / 100 and not is_tajik(text)  # пара чужих букв бывает в названии канала


def clean(text):
    text = PHONE.sub(" ", LINK.sub(" ", text.lower().replace("ё", "е")))
    text = re.sub(r"(?<=\d)[ .,](?=\d{3}\b)", "", text)
    text = re.sub(r"\d+", lambda m: m[0] if len(m[0]) < 3 else m[0][0] + "x" * (len(m[0]) - 1), text)
    return re.sub(r"\s+", " ", text)


def phrases(text):
    words = re.findall(r"[\w-]+|[€$]", text)
    return [" ".join(words[i:i + n]) for n in (1, 2, 3) for i in range(len(words) - n + 1)]


def pieces(text):
    out = []
    for word in text.split():
        word = f" {word} "
        for n in (3, 4, 5):
            out += [word[i:i + n] for i in range(max(1, len(word) - n + 1))]
            if len(word) <= n:
                break
    return out


def by_words(text, weights):
    text, score = clean(text), weights["bias"]
    for table, parts in ((weights["word"], phrases(text)), (weights["char"], pieces(text))):
        found = [((1 + math.log(n)) * table[p][0], table[p][1]) for p, n in Counter(parts).items() if p in table]
        length = math.sqrt(sum(a * a for a, _ in found)) or 1
        score += sum(a * b for a, b in found) / length
    return 1 / (1 + math.exp(-score))


def by_net(text, words, net, numpy):
    text = PHONE.sub(" ", LINK.sub(" ", text))
    ids = words.encode(re.sub(r"[^\S\n]+", " ", text).strip()).ids
    first, last, body, worst = ids[0], ids[-1], ids[1:-1], 0.0
    for i in list(range(0, max(1, len(body)), WINDOW - 60))[:PARTS]:
        part = numpy.array([[first, *body[i:i + WINDOW - 2], last]], dtype=numpy.int64)
        calm, fraud = net.run(None, {"input_ids": part, "attention_mask": numpy.ones_like(part)})[0][0]
        worst = max(worst, 1 / (1 + math.exp(float(calm - fraud))))
    return worst


def chance(text):
    """Вероятность обмана от 0 до 1 или None, если оценить нельзя."""
    if os.environ.get("OWN_MODEL", "").strip().lower() == "off" or not russian(text):
        return None
    ready = load()
    if not ready:
        return None
    try:
        weights, words, net, numpy = ready
        return (by_words(text, weights) + by_net(text, words, net, numpy)) / 2
    except Exception as e:
        print(f"своя модель не ответила: {e.__class__.__name__}", file=sys.stderr)
        return None


def verdict(text):
    """«Подозрительно», «Проверить» или None. «Нормально» не бывает: одной этой проверки для 🟢 мало."""
    p = chance(text)
    return None if p is None or p < SOME else "Подозрительно" if p >= HIGH else "Проверить"
