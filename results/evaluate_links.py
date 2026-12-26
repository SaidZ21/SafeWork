"""Проверяет бота на новых объявлениях: читает каждое по ссылке и спрашивает ту же модель, что отвечает в боте.

Запуск (нужен GEMINI_API_KEY в окружении или в .env):
    python results/evaluate_links.py data/labels_new.csv data/bot_answers_new.txt
    python results/evaluate.py data/labels_new.csv data/bot_answers_new.txt

Тексты объявлений не сохраняются: в файл попадают только номер, вердикт и причины.
"""
import csv
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import bot
import links


def main(labels, out):
    bot.load_env()
    queue = [m for m in bot.models() if "googleapis" in m[0]][:1] or bot.models()[:1]
    print("Модель:", queue[0][2])
    with open(labels, encoding="utf-8-sig") as f, open(out, "w", encoding="utf-8") as result:
        for row in csv.DictReader(f):
            line = f"{row['№']} | не проверено"
            for attempt in range(5):
                try:
                    ad = links.read_link(row["Ссылка"])
                    verdict, reasons, _, _ = bot.parse_answer(bot.ask_model(bot.build_prompt(ad, codes=True), queue, temperature=0))
                    if verdict == "Нормально" and bot.free_mail(ad):
                        verdict, reasons = "Проверить", ["почта на бесплатном сервисе"]
                    line = f"{row['№']} | {verdict} | {'; '.join(reasons)}"
                    break
                except (bot.BotError, links.LinkError) as e:
                    print(f"№{row['№']}: {e}", file=sys.stderr)
                    time.sleep(15 * (attempt + 1))
            print(line, flush=True)
            result.write(line + "\n")
            time.sleep(5)  # лимит бесплатного тарифа


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(*sys.argv[1:])
