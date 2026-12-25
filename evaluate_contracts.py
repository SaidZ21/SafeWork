"""Проверяет чтение договоров и сравнение с вакансией на придуманных образцах из data/contracts.

Запуск (нужен OPENROUTER_API_KEY в окружении или в .env):
    python evaluate_contracts.py read 3 data/contracts/answers.json              - прочитать каждый договор 3 раза
    python evaluate_contracts.py compare 3 data/contracts/compare_answers.json   - сравнить каждую пару 3 раза

Правильные ответы лежат в expected.csv и compare.csv, они записаны до запуска. Имена и компании в образцах придуманы.
"""
import csv
import json
import sys
import time
from pathlib import Path

import bot
import contract

FOLDER = Path(__file__).resolve().parent / "data" / "contracts"
SAID = {"same": "СОВПАДАЕТ", "differs": "ОТЛИЧАЕТСЯ", "unclear": "НЕЯСНО", "absent": "НЕТ"}
PAUSE = 5  # лимит бесплатного тарифа


def table(name):
    with open(FOLDER / name, encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def attempt(work, wait=20):
    """work() возвращает ответ или None, если модель не ответила."""
    for i in range(4):
        try:
            found = work()
        except bot.PhotoError:
            found = None
        if found:
            return found
        time.sleep(wait * (i + 1))
    return None


def read(times):
    results = []
    for case in table("expected.csv"):
        pdf = (FOLDER / f"{case['№']}.pdf").read_bytes()
        for n in range(times):
            data, wrong = attempt(lambda pdf=pdf: bot.read_contract(pdf)), []
            if not data:
                wrong = ["нет ответа"]
            else:
                want, got = set(case["Риски"].split()), {r["code"] for r in data["risks"]}
                missing = {f for f in contract.NEEDED if not data["facts"][f]} if data["kind"] in contract.CONTRACTS[:2] else set()
                wrong += [f"вид {data['kind']}"] if data["kind"] != case["Вид"] else []
                wrong += [f"ПРОПУЩЕНО {c}" for c in sorted(want - got)] + [f"лишнее {c}" for c in sorted(got - want)]
                wrong += [f"не хватает {f}" for f in sorted(missing ^ set(case["Не хватает"].split()))]
            print(f"{case['№']}, раз {n + 1}: {'; '.join(wrong) or 'верно'}", flush=True)
            results.append({"№": case["№"], "ответ": data, "ошибки": wrong})
            time.sleep(PAUSE)
    return results


def compare(times):
    """Условия договоров берутся из answers.json: проверяется только сравнение, а не чтение."""
    contracts = {}
    for r in json.loads((FOLDER / "answers.json").read_text(encoding="utf-8"))["results"]:
        contracts.setdefault(r["№"], r["ответ"])
    results, count = [], {}
    for case in table("compare.csv"):
        want = dict(pair.split("=") for pair in case["Должно получиться"].split())
        for n in range(times):
            answer = attempt(lambda case=case: (lambda a: a if a[0] else None)(bot.compare(contracts[case["№ договора"]], case["Вакансия"])))
            found, wrong = answer[1] if answer else (), [] if answer else ["нет ответа"]
            if answer and (found is None) != (case["Та же работа"] == "НЕТ"):
                wrong.append("не понял, та же ли это работа")
            got = {name: SAID[how] for name, _, _, how in found or ()}
            for name, allowed in want.items() if answer and found is not None else ():
                said = got.get(name, "ничего не сказал")
                count[allowed, said] = count.get((allowed, said), 0) + 1
                if said not in allowed.split("/"):
                    wrong.append(f"{name}: {said} вместо {allowed}")
            wrong += [f"{name}: лишнее отличие" for name, said in got.items() if said == "ОТЛИЧАЕТСЯ" and name not in want]
            print(f"{case['№ договора']}, раз {n + 1}: {'; '.join(wrong) or 'верно'}", flush=True)
            results.append({"№": case["№ договора"], "сравнение": found, "ошибки": wrong})
            time.sleep(PAUSE - 1)
    print("\nДолжно быть -> бот сказал")
    for (allowed, said), number in sorted(count.items()):
        print(f"  {allowed} -> {said}: {number}")
    return results


if __name__ == "__main__":
    if len(sys.argv) != 4 or sys.argv[1] not in ("read", "compare"):
        sys.exit(__doc__)
    bot.load_env()
    done = {"read": read, "compare": compare}[sys.argv[1]](int(sys.argv[2]))
    print(f"\nПроверок: {len(done)}, с ошибками: {sum(bool(r['ошибки']) for r in done)}")
    Path(sys.argv[3]).write_text(json.dumps({"model": bot.CONTRACT_MODELS[0], "date": time.strftime("%Y-%m-%d"), "results": done},
                                            ensure_ascii=False, indent=1), encoding="utf-8")
