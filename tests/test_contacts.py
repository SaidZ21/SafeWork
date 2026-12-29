"""Сверка контактов: чужой адрес не проходит за настоящий, а настоящий не называется чужим. Без ключей и интернета.

Запуск из корня репозитория: python tests/test_contacts.py
"""
import os
import sys
import time
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.update(TELEGRAM_TOKEN="T", GEMINI_PAID_KEY="G")
from safework import bot
from safework import contacts

JOB = "Сезонная работа на ферме в Великобритании, сбор ягод. 12,71 фунта в час, 40 часов в неделю, жильё 70 фунтов в неделю. "
CASES = (  # (объявление, что должна сказать сверка, меняет ли она 🟢 на 🟡)
    # настоящие адреса
    ("Оператор Fruitful Jobs, info@fruitfuljobs.com", ["own"], False),
    ("Оператор Fruitful Jobs, https://www.fruitfuljobs.com/seasonal-worker-scheme", ["own"], False),
    ("Оператор HOPS Labour Solutions, hello@hopsls.com", ["own"], False),
    ("HOPS, анкета на hopslaboursolutions.com.", ["own"], False),
    ("Pro-Force, enquiries@pro-force.co.uk", ["own"], False),
    ("AGRI-HR, https://agri-hr.bitrix24.site/", ["own"], False),
    ("Concordia, агент https://www.cspa.com.ua/uk/", ["agent"], False),
    ("Concordia, агент agroexchange.com.ua", ["agent"], False),
    ("RE Recruitment, KATE@REREcruitment.com", ["own"], False),
    # похожие
    ("Оператор Fruitful Jobs, info@fruitfuljob.com", ["like"], True),
    ("Пишите на info@fruitfullyjobs.com", ["like"], True),
    ("Fruitful Jobs, [почта на fruitful-jobs.org]", ["like"], True),
    ("Fruitful Jobs, info@fruitfuljоbs.com", ["like"], True),  # русская «о»
    ("Fruitful Jobs, https://fruitfuljobs.com.visa-uk.site/apply", ["like"], True),
    ("Fruitful Jobs, https://fruitfuljobs.com@visa-uk.site/apply", ["other"], True),
    ("HOPS, jobs@hops-ls.com", ["like"], True),
    ("Concordia, concordia-uk.com", ["like"], True),
    ("Pro-Force, info@proforce-visa.co.uk", ["like"], True),
    # чужие
    ("Оператор Concordia, пишите uk.farm.jobs@gmail.com", ["other"], True),
    ("Оператор Конкордия, анкета https://forms.gle/abc123", ["other"], True),
    ("AGRI-HR, saws@agri-hr.com или hr@uk-visa-farm.com", ["other", "own"], True),
    # адреса нет или он ничего не говорит
    ("Оператор AGRI-HR, регистрация на сайте компании", ["none"], False),
    ("AGRI-HR, список операторов https://www.gov.uk/guidance/seasonal-work-on-farms-guidance-for-workers", ["none"], False),
    ("AGRI-HR, новость на migration.tj", ["none"], False),
    ("Pro-Force, facebook.com/ProForceRecruitment", ["none"], False),
    ("Ферма Smith Farms, smithfarms.co.uk", [], False),
    ("Уборка в гостинице, hotel@concordia-hotel.co.uk", [], False),
    ("Операторы HOPS и Concordia, портал uk-farm.info", ["none", "none"], False),
)


OPEN = bot.open_link


def main():
    failed = 0

    def check(name, got, want):
        nonlocal failed
        if got != want:
            failed += 1
            print(f"СБОЙ {name}: {got}, а нужно {want}")

    bot.judge = lambda ad: "1 | Ферма | Нормально | указана зарплата\nАГЕНТСТВО | нет | UK\nКОДЫ | ДИГАР"
    for text, want, yellow in CASES:
        found = contacts.find(JOB + text, "UK")
        check(text, [what for _, what, _ in found], want)
        check(f"оценка для «{text}»", contacts.stricter(found), yellow)
        for ask, texts in ((bot.check_ad, bot.ru), (bot.check_ad_tj, bot.tj)):
            answer = ask(JOB + text)
            check(f"блок «{texts.CONTACTS}» для «{text}»", texts.CONTACTS in answer, bool(want))
            if yellow:
                check(f"🟢 исчез у «{text}»", answer[0], "🟡")
            check(f"имя ящика не видно в «{text}»", "@" in answer, False)
            check(f"в ответе нет пустых мест для «{text}»", "{" in answer or "None" in answer, False)
    # адреса и аккаунты, которые фирма сама назвала мошенническими
    for text in ("Пишите на info@fruitfulljobs.com", "Работа в Англии, info@FruitfulJobs.work", "Анкета https://fruitfuljobs.forms-flow.com/uk", "Ферма, пишите @fruitful_manager", "Запись https://t.me/fruitfuljobsuk",
                 "Запись t.me/FRUITFULJOBSHR", "osrodek-ru.com@mail.ru", "Виза через info@vfs.global-imigration.com"):
        for ask, texts in ((bot.check_ad, bot.ru), (bot.check_ad_tj, bot.tj)):
            answer = ask("Сбор ягод, 12 фунтов в час. " + text)
            check(f"🔴 у «{text}»", (answer[0], "fruitfuljobs.com" in answer), ("🔴", True))
    for text in ("Канал @fruitful_jobs_reviews", "Пишите @manager", "someone@mail.ru", "join_uk_job"):
        check(f"не тот аккаунт «{text}»", contacts.find("Работа. " + text, None), [])
    check("предупреждение о мошенниках не обвиняем", bot.check_ad(JOB + "Остерегайтесь мошенников, @join_uk_job и info@fruitfulljobs.com не наши контакты")[0], "🟡")
    # у настоящего агента Concordia почта на gmail
    real = JOB + "Concordia, Student Exchange Center, infoexchangecentre@gmail.com"
    check("почта агента", ([w for _, w, _ in contacts.find(real, "UK")], bot.check_ad(real)[0]), (["agent"], "🟢"))
    for ask in (bot.check_ad, bot.check_ad_tj):
        check("gmail не назван агентом", "infoexchangecentre@gmail.com" in ask(real) and "Student Exchange" not in ask(real).split("\n\n")[-1], True)
    check("модель знает, чья это почта", ("@gmail" in bot.build_prompt(real, codes=True), "сама Concordia" in bot.build_prompt(real, codes=True)), (False, True))
    check("в реестре ищем фирму, а не её агента", contacts.legal("Student Exchange Center", contacts.find(real, "UK")), "Concordia (UK) Ltd")
    check("чужое агентство не подменяем", contacts.legal("Olden Job", contacts.find(JOB + "Pro-Force", "UK")), "Olden Job")
    # настоящий сайт фирмы моделью не проверяем
    bot.open_link = None
    for link in ("https://www.fruitfuljobs.com/index", "hopslaboursolutions.com/sws"):
        for lang, texts in ((False, bot.ru), (True, bot.tj)):
            check(f"настоящий сайт {link}", bot.answer_text(link, 1, lang)[0].startswith(texts.OWN_SITE[:12]), True)
    # на чужой адрес в ответе нельзя случайно нажать, на настоящий можно
    for text, bad in (("Пишите @fruitful_manager", "@fruitful_manager"), ("Fruitful Jobs, info@fruitfulljobs.com", "fruitfulljobs.com"), ("Concordia, jobs@concordia-uk.com", "concordia-uk.com")):
        for ask, texts in ((bot.check_ad, bot.ru), (bot.check_ad_tj, bot.tj)):
            answer = ask(JOB + text)
            marks = {(e["type"], answer.encode("utf-16-le")[e["offset"] * 2:(e["offset"] + e["length"]) * 2].decode("utf-16-le")) for e in bot.bold(answer)}
            check(f"адрес «{bad}» не ссылка, заголовок жирный", ({x for t, x in marks if t == "code"}, ("bold", texts.CONTACTS) in marks), ({bad}, True))
    bot._found.avoid = None
    # не Великобритания: Concordia и HOPS бывают и в других странах
    check("гостиница Concordia в Польше", contacts.find("Гостиница Concordia, Польша, hotel@concordia-krakow.pl", "PL"), [])
    # человек прислал ссылку: сверяется и сам сайт, даже если страница не открылась
    check("сайт почти как настоящий", [w for _, w, _ in contacts.find("Работа на ферме", None, "fruitfuljobs.pl")], ["like"])
    check("обычный сайт", contacts.find("Работа на складе", None, "praca-warszawa.pl"), [])
    check("ProForce в другой стране", contacts.find("Склад, США", None, "proforce.com"), [])

    def closed(link):
        raise bot.links.LinkError("closed")
    was, bot.open_link = OPEN, closed
    for lang, texts in ((False, bot.ru), (True, bot.tj)):
        check("страница закрыта", texts.CONTACTS in bot.answer_text("https://fruitfulljobs.com/apply", 1, lang)[0], True)
        check("закрытая страница другой фирмы", texts.CONTACTS in bot.answer_text("https://praca-warszawa.pl/apply", 1, lang)[0], False)
    bot._found.partial = False
    for site, title in (("fruitfuljobs.pl", "Проверить"), ("fruitfulljobs.com", "Подозрительно")):
        bot.open_link = lambda link, site=site: (site, JOB)
        check(f"страница {site} открылась", bot.answer_text(f"https://{site}/apply", 1)[0].count(bot.TITLES[title]), 1)
    bot.open_link = was
    for piece in ("a.", "a-", "а", "a@", "1.com ", "https://", "a.b-"):
        started = time.time()
        contacts.find((piece * 15000)[:15000], "UK")
        check(f"повтор {piece!r} не подвешивает бота", time.time() - started < 2, True)
    # сверка давняя: оценку не меняет, просит посмотреть самому
    old = contacts.fresh(date(2030, 1, 1))
    check("давняя сверка", old, False)
    # модель не ответила: контакты всё равно сверяются

    def broken(ad):
        raise bot.BotError("нет ответа")
    bot.judge = broken
    for lang, texts in ((False, bot.ru), (True, bot.tj)):
        answer = (bot.check_ad_tj if lang else bot.check_ad)(JOB + CASES[9][0])
        check("сверка без модели", texts.CONTACTS in answer and "fruitfuljobs.com" in answer, True)
    print(f"Сбоев: {failed}")
    return not failed


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
