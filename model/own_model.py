"""Своя модель: насколько русское объявление о работе похоже на обман. Работает на обычном компьютере, без ключей и интернета.

Бот её не вызывает и о ней не знает. Модель смотрит те же вакансии, что и бот, во время проверок и учится на них (learn.py).

Оценка складывается из трёх частей:
- слова и фразы, выученные на полусинтетике (data/weights.json.gz), эта часть не меняется;
- маленькая нейросеть rubert-tiny2, дообученная на том же (data/net.onnx), тоже не меняется;
- слова и фразы, выученные на настоящих вакансиях (data/learned.json.gz). Эта часть учится после каждой проверки,
  и её доля в оценке самая большая.

Попробовать: pip install -r model/requirements.txt, потом python model/own_model.py "текст объявления"
"""
import gzip
import json
import math
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
from safework.language import is_tajik  # noqa: E402

FOLDER = ROOT / "data"
SOME, HIGH = 0.4, 0.8       # с какой оценки модель предупреждает и с какой почти уверена
SHORT = 40                  # в более коротком тексте слишком мало слов для оценки
WINDOW, PARTS = 256, 5      # длинный текст сеть читает частями и берёт самую опасную
PHONE = re.compile(r"\+?\d[\d\s()\-]{8,}\d")
LINK = re.compile(r"https?://\S+|@\w+")

_ready = None


def read_weights(path):
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return json.load(f)


def load():
    """(старые веса, словарь нейросети, нейросеть, numpy). Загружается один раз."""
    global _ready
    if _ready is None:
        import numpy
        import onnxruntime
        from tokenizers import Tokenizer
        words = Tokenizer.from_file(str(FOLDER / "tokenizer.json"))
        words.no_truncation()
        net = onnxruntime.InferenceSession(str(FOLDER / "net.onnx"), providers=["CPUExecutionProvider"])
        _ready = read_weights(FOLDER / "weights.json.gz"), words, net, numpy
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


def basis(text):
    """Две части, которые не меняются: (слова, нейросеть). None, если текст не русский или слишком короткий."""
    if not russian(text):
        return None
    weights, words, net, numpy = load()
    return by_words(text, weights), by_net(text, words, net, numpy)


def chance(text, learned=None, parts=None):
    """Насколько похоже на обман, от 0 до 1, или None. learned - выученная часть, без неё берётся сохранённая. parts - готовый ответ basis."""
    parts = parts or basis(text)
    if parts is None:
        return None
    if learned is None and (FOLDER / "learned.json.gz").exists():
        learned = read_weights(FOLDER / "learned.json.gz")
    calm = sum(parts) / len(parts)
    if not learned:
        return calm
    share = learned.get("share", 1 / 3)  # доля выученной части в оценке хранится вместе с её весами
    return (1 - share) * calm + share * by_words(text, learned)


if __name__ == "__main__":
    result = chance(" ".join(sys.argv[1:]))
    if result is None:
        print("Нужен русский текст хотя бы в пару предложений")
    else:
        print(f"Похоже на обман на {result:.0%}. " + ("Очень похоже" if result >= HIGH else "Стоит насторожиться" if result >= SOME else "Ничего подозрительного модель не видит"))
