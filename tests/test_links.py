"""Проверка чтения ссылок без интернета и без языковой модели: python tests/test_links.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from safework import links

FORBIDDEN = ["http://127.0.0.1/", "http://localhost/", "http://10.0.0.5/", "http://192.168.1.1/", "http://169.254.169.254/latest/meta-data/",
             "http://[::1]/", "http://[::ffff:127.0.0.1]/", "http://0.0.0.0/", "http://2130706433/", "http://100.64.0.1/", "http://[64:ff9b::7f00:1]/",
             "https://example.com:8080/", "ftp://example.com/", "file:///etc/passwd", "http://user:pass@example.com/", "http://[bad/"]


def code(call, *args):
    try:
        call(*args)
        return "открылось"
    except links.LinkError as e:
        return e.code


def main():
    bad = []

    def check(name, got, want):
        ok = got == want
        print("ОК  " if ok else "СБОЙ", name, "" if ok else f"-> {got!r}")
        bad.extend([] if ok else [name])

    for url in FORBIDDEN:
        check("запрещено " + url, code(links.get_once, url, links.time.time() + 5), "bad")
    # разрешённый сайт перенаправляет на внутренний адрес
    real, links.get_once = links.get_once, lambda u, d: (302, {"location": "http://127.0.0.1/"}, b"") if "site.test" in u else real(u, d)
    check("перенаправление внутрь", code(links.download, "https://site.test/"), "bad")
    links.get_once = lambda u, d: (302, {"location": u}, b"")
    check("бесконечное перенаправление", code(links.download, "https://site.test/"), "bad")
    links.get_once = lambda u, d: (403, {}, b"")
    check("сайт не пускает", code(links.download, "https://site.test/"), "closed")
    tries = []

    def flaky(u, d):
        tries.append(u)
        if len(tries) == 1:
            raise links.Dropped()
        return 200, {"content-type": "text/html; charset=utf-8"}, "Вакансия".encode()
    links.get_once = flaky
    check("связь оборвалась, вторая попытка", links.download("https://site.test/"), "Вакансия")
    links.get_once = real
    for url, want in [("https://t.me/c/123/45", "closed"), ("https://t.me/+abcdef", "closed"), ("https://t.me/somechannel", "channel"),
                      ("https://www.instagram.com/p/abc/", "closed")]:
        check(url, code(links.read_link, url), want)
    check("ссылка в сообщении", links.find_link("Проверь https://hh.ru/vacancy/1, пожалуйста"), "https://hh.ru/vacancy/1")
    check("ссылка без https", links.find_link("t.me/job/15"), "https://t.me/job/15")
    check("ссылка внутри объявления", links.find_link("Работа " * 60 + "https://site.ru/1"), None)
    share = "Вакансия: https://hh.ru/vacancy/1?from=share_ios\n" + "Переводчик, Москва, 200 000 руб. " * 6 + "\nОтправлено с помощью приложения hh https://hh.ru/mobile?from=share_ios"
    check("«Поделиться» с длинным текстом", links.find_link(share), "https://hh.ru/vacancy/1?from=share_ios")
    check("реклама приложения первой", links.find_link("https://hh.ru/mobile?x=1 https://hh.ru/vacancy/1"), "https://hh.ru/vacancy/1")
    check("сайт без https", links.find_link("dushanbe.hh.tj/vacancy/7"), "https://dushanbe.hh.tj/vacancy/7")
    check("почта - не ссылка", links.find_link("пишите a@site.ru/hr"), None)
    check("нет ссылки", links.find_link("Салом"), None)
    page = '<script>alert(1)</script><script type="application/ld+json">{"@type":"JobPosting","title":"Повар","description":"&lt;p&gt;Нужен опыт&lt;/p&gt;",' \
           '"hiringOrganization":{"name":"Кафе"},"baseSalary":{"currency":"EUR","value":{"minValue":900,"maxValue":1200,"unitText":"MONTH"}}}</script>'
    check("описание для поисковиков", links.job_posting(page), "Повар\nКомпания: Кафе\nЗарплата: 900 - 1200 EUR MONTH\nНужен опыт")
    shop = '<script type="application/ld+json">{"@type":"JobPosting","title":"Повар","description":"' + "Готовить обеды, график пять через два, жильё рядом. " * 6 + '"}</script><main>Повар. ' + "Готовить обеды. " * 20 + "%s</main>"
    real_download = links.download
    for extra, want in (("<p>За визу 300 евро вперёд</p>", True), ("<p>Виза бесплатно</p>", False)):
        links.download = lambda url, extra=extra: shop % extra
        got = links.read_link("https://a.ru/1")
        check(f"текст на самой странице: {extra}", (got.startswith(links.ALSO), "300 евро" in got, "Готовить обеды" in got), (want, want, True))
    links.download = real_download
    check("текст без разметки", links.plain("<style>a{}</style><p>Склад&nbsp;в <b>Польше</b><br>30 zł</p><script>x</script>"), "Склад в Польше\n30 zł")
    print(f"\nСбоев: {len(bad)}")
    return not bad


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
