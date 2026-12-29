"""Сравнивает ответы модели с эталонной разметкой и считает точность.

Запуск:
    python results/evaluate.py results/labels/labels.csv results/answers/model_answers.txt

labels.csv — эталонная разметка (сделана с помощью ИИ-ассистента, см. README): колонки «№» и «Ваша оценка».
model_answers.txt — ответ модели, по строке на объявление:
«номер | вердикт | признаки» или «номер | начало названия | вердикт | признаки».

Вердикт модели: Подозрительно, Нормально или (с версии 4) Проверить.
«Проверить» считается предупреждением: человек не откликнется, не уточнив детали.
Поэтому для подозрительного объявления это не пропуск, а для нормального —
не ложное обвинение, а лишняя проверка. Оба случая показаны отдельно.
"""
import csv
import re
import sys

SUS, CHECK, OK = "Подозрительно", "Проверить", "Нормально"


def norm(v):
    v = (v or "").strip().lower()
    if v.startswith("подозр"):
        return SUS
    if v.startswith("провер"):
        return CHECK
    if v.startswith("норм"):
        return OK
    return None


def load_labels(path):
    labels = {}
    with open(path, encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            n = (row.get("№") or "").strip()
            lab = norm(row.get("Ваша оценка"))
            if n and lab in (SUS, OK):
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


def share(a, b):
    return f"{a} из {b} ({a / b:.0%})" if b else "—"


def main(labels_path, model_path):
    labels, model = load_labels(labels_path), load_model(model_path)
    common = sorted(set(labels) & set(model))
    missing = sorted(set(labels) - set(model))

    def count(lab, verdict):
        return sum(labels[n] == lab and model[n][0] == verdict for n in common)

    sus_total = sum(labels[n] == SUS for n in common)
    ok_total = sum(labels[n] == OK for n in common)
    caught, checked, missed = count(SUS, SUS), count(SUS, CHECK), count(SUS, OK)
    accused, extra_check, ok_ok = count(OK, SUS), count(OK, CHECK), count(OK, OK)
    total = len(common)

    print(f"Сравнено объявлений: {total}" + (f" (нет ответа модели: {missing})" if missing else ""))
    print(f"Совпало с эталоном: {share(caught + ok_ok, total)}")
    print(f"Подозрительные пойманы: {share(caught, sus_total)}")
    print(f"Нормальные ложно обвинены: {share(accused, ok_total)}")
    if checked or extra_check:
        print("\nС учётом вердикта «Проверить»:")
        print(f"Подозрительные с предупреждением (Подозрительно или Проверить): "
              f"{share(caught + checked, sus_total)}")
        print(f"Подозрительные пропущены (вердикт «Нормально»): {share(missed, sus_total)}")
        print(f"Нормальные отправлены на проверку («Проверить»): {share(extra_check, ok_total)}")

    print("\nРасхождения:")
    for n in common:
        if labels[n] != model[n][0]:
            print(f"  №{n}: эталон — {labels[n]}, модель — {model[n][0]} ({model[n][1]})")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
