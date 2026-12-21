import os
import secrets
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Header, HTTPException, Request

BOT_TOKEN = os.environ["BOT_TOKEN"]
WEBHOOK_SECRET = os.environ["WEBHOOK_SECRET"]
WEBHOOK_URL = os.environ.get("RENDER_EXTERNAL_URL", "").rstrip("/") + "/telegram/webhook"
MINI_APP_URL = "https://nimessis.github.io/WolfEmpire-MiniApp/"

API = f"https://api.telegram.org/bot{BOT_TOKEN}"


async def telegram(method: str, payload: dict):
    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.post(f"{API}/{method}", json=payload)
        response.raise_for_status()
        data = response.json()
        if not data.get("ok"):
            raise RuntimeError(f"Telegram API error: {data}")
        return data.get("result")


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not WEBHOOK_URL.startswith("https://"):
        raise RuntimeError("Render public URL is missing; deploy as a Render Web Service.")
    await telegram("setWebhook", {
        "url": WEBHOOK_URL,
        "secret_token": WEBHOOK_SECRET,
        "allowed_updates": ["message"],
        "drop_pending_updates": False,
    })
    yield


app = FastAPI(title="Wolf Empire Telegram Bot", lifespan=lifespan)


@app.get("/")
async def health():
    return {"ok": True, "service": "WolfEmpire-Bot"}


@app.post("/telegram/webhook")
async def webhook(request: Request, x_telegram_bot_api_secret_token: str | None = Header(default=None)):
    if not x_telegram_bot_api_secret_token or not secrets.compare_digest(
        x_telegram_bot_api_secret_token, WEBHOOK_SECRET
    ):
        raise HTTPException(status_code=403, detail="Invalid webhook secret")

    update = await request.json()
    message = update.get("message") or {}
    text = (message.get("text") or "").strip()
    chat = message.get("chat") or {}
    chat_id = chat.get("id")

    if not chat_id or not text:
        return {"ok": True}

    command = text.split()[0].split("@")[0].lower()

    if command == "/start":
        await telegram("sendMessage", {
            "chat_id": chat_id,
            "text": "Добро пожаловать в Wolf Empire. Выберите действие.",
            "reply_markup": {
                "inline_keyboard": [[
                    {"text": "Открыть Wolf Empire", "web_app": {"url": MINI_APP_URL}}
                ]]
            }
        })
    elif command == "/clean":
        await telegram("sendMessage", {
            "chat_id": chat_id,
            "text": (
                "Команда /clean принята. Локальные данные Mini App Telegram-бот "
                "удалить не может. Откройте Wolf Empire и нажмите «Выйти и очистить»."
            ),
            "reply_markup": {
                "inline_keyboard": [[
                    {"text": "Открыть Wolf Empire", "web_app": {"url": MINI_APP_URL}}
                ]]
            }
        })
    else:
        await telegram("sendMessage", {
            "chat_id": chat_id,
            "text": "Неизвестная команда. Используйте /start или /clean."
        })

    return {"ok": True}
