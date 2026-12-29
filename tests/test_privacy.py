"""Личные данные не уходят обычным моделям: номера в разных форматах, договор в подписи к фото и длинный договор по частям.
Все имена и номера придуманы. Без ключей и интернета.

Запуск из корня репозитория: python tests/test_privacy.py
"""
import os
import re
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
for name in [n for n in os.environ if n.endswith(("KV_REST_API_URL", "REDIS_REST_URL"))]:
    del os.environ[name]
os.environ.update(TELEGRAM_TOKEN="T", GEMINI_PAID_KEY="G")
from safework import bot  # noqa: E402

SECRET = """Паспорт РТ A12345678
Номер паспорта: A 123 45 67
паспорт гражданина Республики Таджикистан A1234567
паспорт А 1234567
Паспорт: 400123456
Загранпаспорт № 401 234 567
паспорт серия A номер 12345678
Паспорт серии АБ №1234567
паспорт
A12345678
Шиносномаи ҶТ A12345678
Мой номер A01234567
Passport No. AA1234567
паспорт 45 12 345678
паспорт 4512 345678
паспорт 4512 № 345678
Телефон 90 12 34 567
WhatsApp 93 500 1234
Ватсап 935001234
вацап 93-500-12-34
93 500 12 34
93-500-12-34
(93) 500-12-34
900 12 34 56
звоните 900123456
98 888 88 88
992 93 500 12 34
00992 93 500 12 34
+7 (999) 123-45-67
8 999 123 45 67
8-999-123-45-67
8(999)1234567
+48 500 123 456
500 123 456
тел: 500.123.456
+82 10-1234-5678
010-1234-5678
010-12345678
Занг занед 92 777 0011
Каримов Али Саидович
Рахимова Нигина Рустамзода
карта 5058 2700 1234 5678
карта 5058270012345678""".split("\n")
KEEP = """зарплата 30 000 - 50 000 рублей
зарплата 30 000 50 000 руб
от 100 000 до 195 000 рублей
100 000 - 200 000 в месяц
2 500 000 сум
12 000 000 сум
150 000 000 вон
2 300 000 - 2 800 000 вон
доход 120 000 160 000
график 08:00-17:00
8-00 17-00
с 08.00 до 20.00
смена 12 часов, 26 дней
с 22.12.2026 по 10.01.2027
22 12 2026
160-200 часов
5000-5500 €
возраст 18-55
ставка 28,50 zł
зарплата 1500-1800-2000 евро
4200 4500 евро
от 25 до 45 лет, 170 см
10 500 вон
105 000 000 вон в год
Паспорт должен действовать минимум 6 месяцев
паспорт нужен, зарплата 60 000 рублей
Паспорт, зарплата 120 000 160 000
загранпаспорт, оклад 100000 рублей
ООО Ромашка Плюс Сервис
Требуются Операторы Складов
Звоните с 8 до 17, зарплата 60 000 рублей
Телефон обязателен, оклад 100 000 рублей
пишите, ставка 2 500 000 вон
звоните! 250000 рублей
11 000 000 - 13 000 000 сум
вагон 40 000 кг 20 000 кг
§24, F-4, H-2, G-1
1980-2005 г.р.
рост 160 170 180
200 300 400 евро
ул. Ленина 25 100 200""".split("\n")
AD = "Требуются грузчики на склад в Казань. Зарплата 60 000 рублей в месяц, график 5/2, жильё бесплатно."
CONTRACT = """ТРУДОВОЙ ДОГОВОР
Работодатель ООО Пример и Работник Каримов Али, Паспорт РТ A12345678, заключили договор.
1. Предмет договора. Работник принимается на работу грузчиком.
2. Срок договора 1 год. 3. Заработная плата 60 000 рублей.
4. Обязанности сторон. 5. Адреса и подписи сторон."""
MIDDLE = "Премия выдаётся по решению руководителя. Каримов Али получает спецодежду под подпись и бережёт её. " * 8  # примет договора здесь нет

bad = 0


def check(name, got, want):
    global bad
    if got != want:
        bad += 1
        print(f"СБОЙ {name}: {got!r}, а нужно {want!r}")


for text in SECRET:
    text = text.replace("⏎", "\n")
    hidden = bot.hide_personal(text)
    check(f"скрыто: {text}", bool(re.search(r"\d{3}|\d\D{0,2}\d\D{0,2}\d", hidden)) or "Карим" in hidden or "Рахим" in hidden, False)
for text in KEEP:
    check(f"не тронуто: {text}", bot.hide_personal(text), text)
for long in ("1 " * 2000, "паспорт A 1 " * 300, "тел " * 1000, "(12) " * 800, "Аб " * 1300, "а" * 4000):
    began = time.time()
    bot.hide_personal(long)
    check(f"не зависает: {long[:12]}", time.time() - began < 1, True)

sent = []
bot.telegram = lambda *a, **k: {}
bot.read_photos = lambda photos: [(AD, None) for _ in photos]


def ask_model(prompt, *a, **k):
    sent.append(str(prompt))
    return "1 | Требуются грузчики на | Нормально | ставка названа; работа понятна\nАГЕНТСТВО | нет | RU\nКОДЫ | нет"


bot.ask_model = ask_model
for chat, tajik in ((1, False), (2, True)):
    bot._lang[chat] = "tj" if tajik else "ru"
    texts = bot.tj if tajik else bot.ru
    answer, _ = bot.reply_to_photos(["f"], CONTRACT, chat)
    check(f"договор в подписи не ушёл модели, tj={tajik}", any("Каримов" in s or "12345678" in s for s in sent), False)
    check(f"вакансия с фото проверена, tj={tajik}", texts.TITLES["Нормально"] in answer and texts.CAPTION_CONTRACT in answer, True)
    sent.clear()
    bot._checked.clear()
    answer, _ = bot.reply_to_photos(["f"], "С меня просят 200 евро за визу", chat)
    check(f"обычная подпись идёт в проверку, tj={tajik}", "200 евро" in "".join(sent), True)
    sent.clear()
    bot._checked.clear()
    first = (CONTRACT + "\n" + "Работник обязан соблюдать порядок. " * 200)[:4096]
    for part in (first, MIDDLE):  # так Telegram режет длинное сообщение
        answer, text = bot.answer_text(part, chat, tajik)
        bot.remember(chat, text, answer)
        check(f"часть договора не ушла модели, tj={tajik}", (sent, answer[:20] in (texts.CONTRACT_TEXT[:20], texts.CONTRACT_PHOTO_OFF[:20])), ([], True))
    bot._checked.clear()
    bot.answer_text(AD, chat, tajik)
    check(f"вакансия после договора проверяется, tj={tajik}", len(sent), 1)
    sent.clear()
    bot._checked.clear()

for number in "45 08 № 123 456", "4508 № 123456", "45 08 123 456", "12-34-567-890":  # цифры пишут группами
    if re.search(r"\d", bot.hide_personal(f"Паспорт: {number}")):
        print(f"НЕТ  номер паспорта виден: {number}")
        bad += 1

print(f"Сбоев: {bad}")
sys.exit(bool(bad))
