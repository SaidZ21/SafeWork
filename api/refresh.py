"""Раз в сутки скачивает реестры агентств, чтобы у бота были свежие копии. Расписание указано в vercel.json.
Запускается в Стокгольме: из США, где работает бот, польский реестр не открывается."""
import hmac
import os
import sys
from http.server import BaseHTTPRequestHandler
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from safework import bot  # noqa: E402


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        secret = os.environ.get("CRON_SECRET", "")  # если переменная задана, Vercel сам подписывает ею запрос по расписанию
        if secret and not hmac.compare_digest(self.headers.get("Authorization", "").encode(), f"Bearer {secret}".encode()):
            self.send_response(403)
            self.end_headers()
            return
        body = "\n".join(bot.refresh_registries()).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
