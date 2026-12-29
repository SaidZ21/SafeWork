"""Бот на бесплатном сервере Vercel: Telegram сам присылает сюда каждое сообщение.

Нужны переменные окружения TELEGRAM_TOKEN и LLM_API_KEY (Groq), по желанию OPENROUTER_API_KEY для Gemini.
После развёртывания один раз открыть главную страницу сайта: она подключит бота к Telegram.
"""
import hashlib
import hmac
import json
import os
import sys
from collections import deque
from http.server import BaseHTTPRequestHandler
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from safework import bot  # noqa: E402
from safework import stats  # noqa: E402

os.environ.setdefault("LLM_MODEL", "openai/gpt-oss-120b,qwen/qwen3.8-27b,openai/gpt-oss-20b")
os.environ.setdefault("LLM_BASE_URL", "https://api.groq.com/openai/v1")

_seen = deque(maxlen=500)  # Telegram повторяет сообщение, если ответ задержался


def secret():
    """Метка, по которой видно, что запрос пришёл от Telegram, а не от постороннего."""
    return hashlib.sha256(("safework:" + os.environ["TELEGRAM_TOKEN"]).encode()).hexdigest()


class handler(BaseHTTPRequestHandler):
    def answer(self, code, text):
        body = text.encode()
        self.send_response(code)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        missing = [] if os.environ.get("TELEGRAM_TOKEN") else ["TELEGRAM_TOKEN"]
        if not bot.models():
            missing.append("LLM_API_KEY")
        if missing:
            return self.answer(500, "Не заданы переменные: " + ", ".join(missing) +
                               ". Добавьте их в Settings - Environment Variables и сделайте Redeploy.")
        host = os.environ.get("VERCEL_PROJECT_PRODUCTION_URL") or ("" if os.environ.get("VERCEL") else self.headers.get("Host", ""))
        if not host:  # чужому заголовку Host верить нельзя: сообщения людей ушли бы на посторонний адрес
            return self.answer(500, "Не знаю адрес сайта")
        try:
            name = bot.telegram("getMe")["username"]
            bot.telegram("setWebhook", url=f"https://{host}/api", secret_token=secret(),
                         allowed_updates=["message", "callback_query"], max_connections=4)
        except bot.BotError as e:
            return self.answer(502, f"Не получилось подключить бота. {e}")
        names = ", ".join(m for _, _, m in bot.models())
        self.answer(200, f"Бот включён: https://t.me/{name}\nМодели по порядку: {names}\nСчётчик: {stats.state()}")

    def do_POST(self):
        given = self.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
        if not os.environ.get("TELEGRAM_TOKEN") or not hmac.compare_digest(given.encode(), secret().encode()):
            return self.answer(403, "нет доступа")
        album = False
        try:
            update = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            message = update.get("message") or {}
            album = bot.in_album(message)
            if album:  # сообщения одного чата Telegram отдаёт по очереди: следующее фото придёт только после ответа на это
                self.answer(200, "ok")
                self.wfile.flush()
            number = update["update_id"]
            state = stats.claim(number) or ("done" if number in _seen else "new")
            if state == "busy" and not album:  # отвечает другой сервер. Если у него не выйдет, Telegram пришлёт сообщение ещё раз
                return self.answer(503, "ещё отвечаю")
            if state == "new":
                _seen.append(number)
                done = True
                if message.get("chat", {}).get("type") == "private":
                    done = bot.handle(message) is not False
                elif update.get("callback_query"):
                    done = bot.press(update["callback_query"]) is not False
                stats.finish(number, done)
                if not done and not album:
                    _seen.remove(number)
                    return self.answer(503, "ответ не дошёл")
        except (ValueError, KeyError, AttributeError) as e:
            print(f"непонятный запрос: {e.__class__.__name__}", file=sys.stderr)
        if not album:
            self.answer(200, "ok")
