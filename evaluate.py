"""Сравнивает ответы модели с ручной разметкой и считает точность.

Запуск:
    python evaluate.py data/labels.csv data/model_answers.txt

labels.csv — разметка человека (выгрузка таблицы): колонки «№» и «Ваша оценка».
model_answers.txt — ответ модели, по строке на объявление:
«номер | вердикт | признаки» или «номер | начало названия | вердикт | признаки».
"""
import csv
import re
import sys

SUS, OK = "Подозрительно", "Нормально"


def norm(v):
    v = (v or "").strip().lower()
    if v.startswith("подозр"):
        return SUS
    if v.startswith("норм"):
        return OK
    return None


def load_labels(path):
    labels = {}
    with open(path, encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            n = (row.get("№") or "").strip()
            lab = norm(row.get("Ваша оценка"))
            if n and lab:
                labels[int(float(n))] = lab
    return labels


def load_model(path):
    answers = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            # «номер | вердикт | признаки» или «номер | название | вердикт | признаки»
            parts = [p.strip() for p in line.strip().rstrip("\\").split("|")]
            if len(parts) < 2 or not re.fullmatch(r"\d+", parts[0]):
                continue
            for i, p in enumerate(parts[1:], start=1):
                if norm(p):
                    answers[int(parts[0])] = (norm(p), " | ".join(parts[i + 1:]))
                    break
    return answers


def main(labels_path, model_path):
    labels, model = load_labels(labels_path), load_model(model_path)
    common = sorted(set(labels) & set(model))
    missing = sorted(set(labels) - set(model))

    tp = sum(labels[n] == SUS and model[n][0] == SUS for n in common)  # пойманы
    fn = sum(labels[n] == SUS and model[n][0] == OK for n in common)   # пропущены
    fp = sum(labels[n] == OK and model[n][0] == SUS for n in common)   # ложная тревога
    tn = sum(labels[n] == OK and model[n][0] == OK for n in common)

    total = len(common)
    print(f"Сравнено объявлений: {total}" + (f" (нет ответа модели: {missing})" if missing else ""))
    print(f"Совпало с эталоном: {tp + tn} из {total} ({(tp + tn) / total:.0%})")
    if tp + fn:
        print(f"Подозрительные пойманы: {tp} из {tp + fn} ({tp / (tp + fn):.0%})")
    if fp + tn:
        print(f"Нормальные ложно обвинены: {fp} из {fp + tn} ({fp / (fp + tn):.0%})")
    print("\nРасхождения:")
    for n in common:
        if labels[n] != model[n][0]:
            print(f"  №{n}: эталон — {labels[n]}, модель — {model[n][0]} ({model[n][1]})")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
