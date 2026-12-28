"""Учит свою модель на вакансиях из проверок бота. На самого бота это не влияет.

Как проходит каждая новая проверка:
1. Модель сначала угадывает вакансии, на которых ещё не училась. Так она каждый раз сдаёт новый экзамен.
2. Тот же экзамен сдаёт кандидат, то есть версия, обученная после прошлой проверки. Он становится новой версией,
   только если пропустил обмана не больше, зря предупредил не чаще и хотя бы в одном стал лучше.
3. На всех вакансиях, вместе с новыми, учится следующий кандидат. Он ждёт следующей проверки.

Учится модель на оценках разметчиков, а не на ответах бота. Спорные вакансии в учёбу и в счёт не идут.
Сообщения людей, которые пользуются ботом, сюда не попадают никогда: только открытые вакансии.

python model/learn.py новые.csv   добавить проверку, нужны столбцы: ссылка, разметка 1, разметка 2
python model/learn.py --replay    пройти всю историю заново
"""
import csv
import gzip
import hashlib
import json
import re
import sys
from collections import Counter
from datetime import date
from pathlib import Path

import own_model

DATA, TEXTS = own_model.FOLDER, own_model.ROOT / "texts"  # тексты вакансий чужие, поэтому лежат только на компьютере, в git их нет
RUNS, JOURNAL, LEARNED, WAITS = DATA / "runs.csv", own_model.ROOT / "journal.csv", DATA / "learned.json.gz", DATA / "candidate.json.gz"
FIELDS = ["проверка", "ссылка", "разметка 1", "разметка 2", "бот", "отпечаток"]
COLUMNS = ["проверка", "вакансий", "опасных", "обычных", "нашла обман", "зря предупредила", "кандидат нашёл", "кандидат зря", "решение", "училась на"]
BAD, FINE = "Подозрительно", "Нормально"


def read(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def write(path, rows, fields):
    with open(path, "w", encoding="utf-8", newline="") as f:
        out = csv.DictWriter(f, fields, lineterminator="\n")
        out.writeheader()
        out.writerows(rows)


def save(path, weights):
    with open(path, "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as f:  # без даты внутри: одинаковые веса дают одинаковый файл
        f.write(json.dumps(weights, ensure_ascii=False, separators=(",", ":")).encode())


def mark(text):
    """Отпечаток текста: по нему видно, что объявление не изменили после разметки."""
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def text_of(row):
    """Текст вакансии: сохранённый или заново прочитанный по ссылке. None, если пост удалён или изменён."""
    saved = TEXTS / f"{hashlib.sha256(row['ссылка'].encode()).hexdigest()[:16]}.txt"
    if saved.exists():
        text = saved.read_text(encoding="utf-8")
    else:
        import links
        try:
            text = links.read_link(row["ссылка"])
        except Exception as e:
            print(f"не открылась {row['ссылка']}: {e.__class__.__name__}", file=sys.stderr)
            return None
        TEXTS.mkdir(exist_ok=True)
        saved.write_text(text, encoding="utf-8")
    if row.get("отпечаток") and mark(text) != row["отпечаток"]:
        return None
    return text


def label(row):
    """1 - обман, 0 - обычная, None - разметчики не сошлись или не хватает данных."""
    marks = {row[k] for k in ("разметка 1", "разметка 2") if row.get(k)}
    return 1 if marks == {BAD} else 0 if marks == {FINE} else None


def shingles(text):
    words = re.findall(r"\w+", own_model.clean(text))
    return set(zip(words, words[1:], words[2:]))


def prepare(rows):
    """Вакансии с текстом и оценками неизменных частей модели."""
    items = []
    for row in rows:
        answer = label(row)
        text = text_of(row) if answer is not None else None
        parts = own_model.basis(text) if text else None
        if parts:
            items.append({"text": text, "answer": answer, "parts": parts, "words": shingles(text)})
    return items


def fresh(items, seen):
    """Без вакансий, которые почти повторяют уже виденные: на них экзамен был бы подсказкой."""
    out = []
    for item in items:
        if not any(item["words"] and len(item["words"] & old["words"]) > .5 * len(item["words"] | old["words"]) for old in seen + out):
            out.append(item)
    return out


def names(texts):
    """Имена, города и страны: слова, которые почти всегда пишут с большой буквы. Модель должна узнавать обман, а не людей и места."""
    big, small = Counter(), Counter()
    for text in texts:
        for word in re.findall(r"[А-ЯЁа-яё][а-яё-]{2,}", text):
            (big if word[0].isupper() else small)[word.lower().replace("ё", "е")] += 1
    return {w for w, n in big.items() if n >= 9 * small[w]}


def teach(items):
    """Веса слов и фраз, выученные на этих вакансиях, или None, если примеров обмана слишком мало."""
    answers = [x["answer"] for x in items]
    if sum(answers) < 5 or len(set(answers)) < 2:
        return None
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_union
    texts = [own_model.clean(x["text"]) for x in items]
    skip = names(x["text"] for x in items)
    latin = re.compile(r"[a-z_]", re.I)  # почта, ники и названия фирм
    features = make_union(TfidfVectorizer(analyzer=lambda t: [p for p in own_model.phrases(t) if not latin.search(p) and not skip & set(p.split())], min_df=3, sublinear_tf=True),
                          TfidfVectorizer(analyzer=lambda t: own_model.pieces(" ".join(w for w in t.split() if not latin.search(w) and w.strip(".,:;!?()«»-") not in skip)), min_df=5, sublinear_tf=True))
    table = features.fit_transform(texts)
    judge = LogisticRegression(C=10, class_weight="balanced", max_iter=3000).fit(table, answers)
    weights, start = {"bias": round(float(judge.intercept_[0]), 4)}, 0
    for name, (_, part) in zip(("word", "char"), features.transformer_list):
        found = part.get_feature_names_out()
        weights[name] = {p: [round(float(i), 3), round(float(w), 3)] for p, i, w in zip(found, part.idf_, judge.coef_[0][start:start + len(found)])}
        start += len(found)
    return weights


def exam(items, learned):
    """(нашла обман, предупредила зря)"""
    warned = [x["answer"] for x in items if own_model.chance(x["text"], learned or {}, x["parts"]) >= own_model.SOME]
    return sum(warned), len(warned) - sum(warned)


def better(new, old):
    """Кандидат принят: нигде не хуже и хотя бы в одном лучше."""
    return new[0] >= old[0] and new[1] <= old[1] and new != old


def step(name, items, seen, current, waits):
    """Одна проверка: экзамен, решение, учёба. Возвращает (строка журнала, текущая версия, новый кандидат)."""
    new = fresh(items, seen)
    danger = sum(x["answer"] for x in new)
    old = exam(new, current)
    try_new = exam(new, waits) if waits else None
    taken = bool(try_new and better(try_new, old))
    row = dict(zip(COLUMNS, [name, len(new), danger, len(new) - danger, *old, *(try_new or ("", "")), "нет кандидата" if not try_new else "принят" if taken else "отклонён", len(seen) + len(items)]))
    return row, waits if taken else current, teach(seen + items)


def main(path):
    rows = read(RUNS) if RUNS.exists() else []
    if path == "--replay":
        journal, seen, current, waits = [], [], None, None
        for name in dict.fromkeys(r["проверка"] for r in rows):
            items = prepare([r for r in rows if r["проверка"] == name])
            row, current, waits = step(name, items, seen, current, waits)
            seen += items
            journal.append(row)
            print(row)
    else:
        today, known = f"{date.today():%d.%m.%Y}", {r["ссылка"] for r in rows}
        name = f"{today}, {len({r['проверка'] for r in rows if r['проверка'].startswith(today)}) + 1}"  # за день проверок бывает несколько
        added = [{**dict.fromkeys(FIELDS, ""), **{k: v for k, v in r.items() if k in FIELDS}, "проверка": name} for r in read(path) if r["ссылка"] not in known]
        for r in added:
            text = text_of(r)
            r["отпечаток"] = mark(text) if text else ""
        journal = read(JOURNAL) if JOURNAL.exists() else []
        row, current, waits = step(name, prepare(added), prepare(rows), *(own_model.read_weights(p) if p.exists() else None for p in (LEARNED, WAITS)))
        journal.append(row)
        print(row)
        write(RUNS, rows + added, FIELDS)
    write(JOURNAL, journal, COLUMNS)
    for where, weights in ((LEARNED, current), (WAITS, waits)):
        if weights:
            save(where, weights)
        else:
            where.unlink(missing_ok=True)  # иначе следующая проверка взяла бы версию из прошлой истории


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
