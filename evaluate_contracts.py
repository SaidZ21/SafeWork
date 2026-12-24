"""Проверяет чтение договоров на придуманных образцах из data/contracts: нашёл ли бот всё опасное и не придумал ли лишнего.

Запуск (нужен GEMINI_API_KEY в окружении или в .env):
    python evaluate_contracts.py 3 data/contracts/answers.json     - каждый договор по 3 раза

Правильные ответы лежат в expected.csv, они записаны до первого запуска. Имена и компании в образцах придуманы.
"""
import csv
import json
import sys
import time
from pathlib import Path

import bot
import contract

FOLDER = Path(__file__).resolve().parent / "data" / "contracts"


def names(text):
    return set(text.split())


def attempt(work, wait=20):
    for i in range(4):
        try:
            return work()
        except bot.PhotoError:
            time.sleep(wait * (i + 1))
    return None


def main(times, out):
    bot.load_env()
    usage, ask = [], bot.gemini

    def counted(model, method, *a):
        answer = ask(model, method, *a)
        if "usageMetadata" in answer:
            u = answer["usageMetadata"]
            usage.append((model, u.get("promptTokenCount", 0), u.get("candidatesTokenCount", 0) + u.get("thoughtsTokenCount", 0)))
        return answer

    bot.gemini = counted
    results, errors = [], 0
    with open(FOLDER / "expected.csv", encoding="utf-8-sig") as f:
        cases = list(csv.DictReader(f))
    for case in cases:
        pdf = (FOLDER / f"{case['№']}.pdf").read_bytes()
        for n in range(times):
            data = attempt(lambda pdf=pdf: bot.read_contract(pdf))
            wrong = []
            if not data:
                wrong = ["нет ответа"]
            else:
                want, got = names(case["Риски"]), {r["code"] for r in data["risks"]}
                missing = {f for f in contract.NEEDED if data["facts"] and not data["facts"][f]} if data["kind"] in contract.CONTRACTS[:2] else set()
                wrong += [f"вид {data['kind']}"] if data["kind"] != case["Вид"] else []
                wrong += [f"ПРОПУЩЕНО {c}" for c in sorted(want - got)] + [f"лишнее {c}" for c in sorted(got - want)]
                wrong += [f"не хватает {f}" for f in sorted(missing ^ names(case["Не хватает"]))]
            found = None
            if data and case["Вакансия"] and n == 0:
                done, found = bot.compare(data, case["Вакансия"])
                how = {name: way for name, _, _, way in found or ()}
                if not done or (found is None) != (case["Та же работа"] == "ДРУГАЯ"):
                    wrong.append("сравнение: не та работа или нет ответа")
                wrong += [f"сравнение: {w} не отличается" for w in names(case["Должно отличаться"]) if how.get(w) in (None, "same")]
                wrong += [f"сравнение: {w} {how.get(w)}" for w in names(case["Должно совпасть"]) if how.get(w) != "same"]
            errors += bool(wrong)
            print(f"{case['№']}, раз {n + 1}: {'; '.join(wrong) or 'верно'}", flush=True)
            results.append({"№": case["№"], "ответ": data, "сравнение": found, "ошибки": wrong})
            time.sleep(5)  # лимит бесплатного тарифа
    print(f"\nПроверок: {len(results)}, с ошибками: {errors}")
    if usage:
        print("Токенов в среднем: вход", sum(u[1] for u in usage) // len(usage), "выход", sum(u[2] for u in usage) // len(usage), "модели", sorted({u[0] for u in usage}))
    Path(out).write_text(json.dumps({"results": results, "usage": usage}, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(int(sys.argv[1]), sys.argv[2])
