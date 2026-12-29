"""Читает вакансию по ссылке: открывает страницу и достаёт из неё текст.

Ссылку присылает незнакомый человек, поэтому:
- открываются только обычные сайты: http и https, порты 80 и 443;
- адреса внутренней сети запрещены, проверка повторяется на каждом перенаправлении,
  а соединение идёт ровно на тот адрес, который проверен;
- скачивается не больше 2 МБ, программы со страницы не выполняются.
"""
import html
import http.client
import ipaddress
import json
import re
import socket
import ssl
import time
import zlib
from urllib.parse import quote, urljoin, urlsplit

from . import simple

LINK = re.compile(r"(?:https?://|www\.|(?<![\w@.-])(?:[a-z0-9-]+\.)+[a-z]{2,6}/)[^\s<>«»\"]+", re.I)
PROMO = re.compile(r"hh\.\w+/mobile|apps\.apple\.com|play\.google\.com|^asp\.net/|^\w+\.js/", re.I)  # реклама приложения и названия программ
ALSO = "Ещё на этой странице написано, возможно, о другой вакансии:"
LONG_NOTE = 350  # столько текста рядом со ссылкой - это уже само объявление
MAX_BYTES, MAX_TEXT, MAX_HOPS, TIMEOUT = 2_000_000, 7000, 5, 12
HEADERS = {"User-Agent": "SafeWork/1.0 (https://github.com/SaidZ21/SafeWork)", "Accept": "text/html,text/plain;q=0.9",
           "Accept-Language": "ru,en;q=0.5", "Accept-Encoding": "gzip", "Connection": "close"}
LOGIN_ONLY = ("instagram.com", "facebook.com", "fb.com", "wa.me", "whatsapp.com", "tiktok.com", "viber.com")


class LinkError(Exception):
    """code: closed - нужен вход или приглашение, channel - ссылка на весь канал, bad - не открылось, empty - нет текста."""
    def __init__(self, code):
        super().__init__(code)
        self.code = code


class Dropped(LinkError):
    """Связь оборвалась: можно попробовать ещё раз."""
    def __init__(self):
        super().__init__("bad")


def note(text):
    """Что человек написал кроме ссылок."""
    return LINK.sub("", text).strip()


def find_link(text):
    """Ссылка на вакансию. В длинном объявлении ссылка - просто часть текста, её не открываем."""
    found = [m for m in LINK.findall(text) if not PROMO.search(m)]
    if not found or len(note(text)) >= LONG_NOTE:
        return None
    link = found[0].rstrip(".,;:!?)]}'")
    return link if link.lower().startswith("http") else "https://" + link


def several(text):
    """Прислали ли сразу несколько разных ссылок: открываем только первую, и об этом надо сказать."""
    return len({m.rstrip(".,;:!?)]}'").lower().split("://")[-1].removeprefix("www.") for m in LINK.findall(text) if not PROMO.search(m)}) > 1


def is_page(link):
    """Ссылка на отдельную страницу, где может быть вакансия, а не на сайт целиком и не на чей-то аккаунт."""
    parts = urlsplit(link)
    host, path = (parts.hostname or "").lower().removeprefix("www."), [p for p in parts.path.split("/") if p]
    if host in ("t.me", "telegram.me"):
        return len(path) > 1 and path[-1].isdigit()
    return bool(path or parts.query) and not any(host == h or host.endswith("." + h) for h in ("instagram.com", "facebook.com", "wa.me", "whatsapp.com", "tiktok.com"))


def safe_address(host, port):
    """Проверенный внешний адрес сайта. Если хоть один адрес внутренний, сайт не открываем."""
    try:
        found = {i[4][0] for i in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)}
    except (OSError, UnicodeError):
        raise LinkError("bad") from None
    for a in found:
        ip = ipaddress.ip_address(a.split("%")[0])
        ip = getattr(ip, "ipv4_mapped", None) or ip
        if not ip.is_global or ip.is_multicast or (ip.version == 6 and (ip.sixtofour or ip.teredo or ip in NAT64)):
            raise LinkError("bad")
    return sorted(found, key=lambda a: ":" in a)[0]  # сначала IPv4


NAT64 = ipaddress.ip_network("64:ff9b::/96")


def get_once(url, deadline):
    """Один запрос. Возвращает (код, заголовки, тело)."""
    try:
        parts = urlsplit(url)
        port = parts.port or (443 if parts.scheme == "https" else 80)
        host = (parts.hostname or "").encode("idna").decode()
    except (ValueError, UnicodeError):
        raise LinkError("bad") from None
    if parts.scheme not in ("http", "https") or port not in (80, 443) or not host or parts.username or parts.password:
        raise LinkError("bad")
    address = safe_address(host, port)
    path = quote(parts.path or "/", safe="/%:@!$&'()*+,;=~-._") + ("?" + quote(parts.query, safe="/%:@!$&'()*+,;=~-._?") if parts.query else "")
    try:
        sock = socket.create_connection((address, port), timeout=TIMEOUT)
        try:
            if parts.scheme == "https":
                sock = ssl.create_default_context().wrap_socket(sock, server_hostname=host)
            conn = http.client.HTTPConnection(host, port, timeout=TIMEOUT)
            conn.sock = sock
            conn.request("GET", path, headers=dict(HEADERS, Host=host))
            r = conn.getresponse()
            body = b""
            while len(body) < MAX_BYTES:
                if time.time() > deadline:
                    raise LinkError("bad")
                part = r.read1(65536)
                if not part:
                    break
                body += part
            headers = {k.lower(): v for k, v in r.getheaders()}
        finally:
            sock.close()
        if headers.get("content-encoding", "").lower() == "gzip":
            body = zlib.decompressobj(31).decompress(body, MAX_BYTES)
        return r.status, headers, body
    except (OSError, http.client.HTTPException, zlib.error, ValueError):
        raise Dropped() from None


def download(url):
    deadline = time.time() + 2 * TIMEOUT
    for _ in range(MAX_HOPS):
        try:
            status, headers, body = get_once(url, deadline)
        except Dropped:
            status, headers, body = get_once(url, deadline)  # одна повторная попытка
        if status in (301, 302, 303, 307, 308) and headers.get("location"):
            url = urljoin(url, headers["location"])
            continue
        if status in (401, 403, 429):
            raise LinkError("closed")
        kind = headers.get("content-type", "text/html").lower()
        if status != 200 or not kind.startswith(("text/html", "text/plain", "application/xhtml")):
            raise LinkError("bad")
        charset = re.search(r"charset=[\"']?([\w-]+)", kind) or re.search(rb"charset=[\"']?([\w-]+)", body[:3000])
        name = charset.group(1) if charset else "utf-8"
        try:
            return body.decode(name if isinstance(name, str) else name.decode(), "replace")
        except LookupError:
            return body.decode("utf-8", "replace")
    raise LinkError("bad")


def plain(page):
    """HTML -> обычный текст."""
    page = re.sub(r"(?is)<(script|style|noscript|svg|template|head|nav|footer|form|button|select)\b.*?</\1\s*>", " ", page)
    page = re.sub(r"(?s)<!--.*?-->", " ", page)
    page = re.sub(r"(?i)<br\s*/?>|</(p|div|li|tr|h[1-6]|section|article|ul|dd|dt)\s*>", "\n", page)
    page = html.unescape(re.sub(r"<[^>]+>", " ", page))
    lines = [re.sub(r"[^\S\n]+", " ", s).strip() for s in page.split("\n")]
    return "\n".join(s for s in lines if s)


def job_posting(page):
    """Многие сайты вакансий кладут на страницу готовое описание для поисковиков (JobPosting)."""
    def walk(x):
        if isinstance(x, list):
            for i in x:
                yield from walk(i)
        elif isinstance(x, dict):
            if "JobPosting" in str(x.get("@type", "")):
                yield x
            yield from walk(x.get("@graph", []))
    for block in re.findall(r"(?is)<script[^>]*application/ld\+json[^>]*>(.*?)</script>", page):
        try:
            job = next(walk(json.loads(block, strict=False)), None)
        except (ValueError, RecursionError):
            continue
        if not job:
            continue
        part = lambda v, *keys: next((str(v[k]) for k in keys if isinstance(v, dict) and v.get(k)), "")
        org, pay, place = job.get("hiringOrganization"), job.get("baseSalary"), job.get("jobLocation")
        place = place[0] if isinstance(place, list) and place else place
        address = place.get("address") if isinstance(place, dict) else None
        value = pay.get("value") if isinstance(pay, dict) else None
        amount = " - ".join(filter(None, (part(value, "minValue"), part(value, "maxValue")))) or part(value, "value") \
            if isinstance(value, dict) else str(value or "")
        rows = [str(job.get("title", "")), "Компания: " + (org if isinstance(org, str) else part(org, "name")),
                "Место: " + (address if isinstance(address, str) else ", ".join(filter(None, (part(address, "addressLocality"), part(address, "addressCountry"))))),
                "Зарплата: " + (f"{amount} {part(pay, 'currency')} {part(value, 'unitText')}".strip() if amount else "")]
        rows = [r for r in rows if r and not r.endswith(": ")]
        return "\n".join(rows + [plain(html.unescape(str(job.get("description", ""))))])
    return ""


def telegram_post(url):
    """t.me/канал/123 -> страница одного поста. Закрытые каналы и приглашения открыть нельзя."""
    path = [p for p in urlsplit(url).path.split("/") if p]
    if path and path[0] == "s":
        path = path[1:]
    if not path or path[0] in ("c", "joinchat", "addlist", "share") or path[0].startswith("+"):
        raise LinkError("closed")
    if len(path) < 2 or not path[-1].isdigit():
        raise LinkError("channel")
    page = download(f"https://t.me/{path[0]}/{path[-1]}?embed=1")
    found = re.search(r'(?s)<div class="tgme_widget_message_text[^>]*>(.*?)</div>', page)
    if not found:
        raise LinkError("empty")
    return plain(found.group(1))


def read_link(url):
    """Текст вакансии по ссылке или LinkError."""
    host = (urlsplit(url).hostname or "").lower().removeprefix("www.")
    if any(host == h or host.endswith("." + h) for h in LOGIN_ONLY):
        raise LinkError("closed")
    if host in ("t.me", "telegram.me"):
        text = telegram_post(url)
    else:
        page = download(url)
        main = re.search(r"(?is)<(main|article)\b[^>]*>(.*)</\1\s*>", page)
        seen = plain(main.group(2) if main else page)
        job = job_posting(page)
        text = job or seen
        if len(text) < 200:
            text = plain(page)
        elif job or main:  # человек видит всю страницу: «за визу 300 евро» бывает сбоку от описания или только на самой странице
            more = [part for code, part in simple.signs(plain(page)) if code != "вычет" and part.rstrip("…") not in " ".join(text.split())]
            if more:  # ставим в начало, чтобы не обрезалось
                text = ALSO + "\n" + "\n".join(more) + "\n\n" + text
    text = text.replace("\x00", "").strip()  # длинную страницу обрежет бот и скажет об этом
    if len(text) < 80:
        raise LinkError("empty")
    return text
