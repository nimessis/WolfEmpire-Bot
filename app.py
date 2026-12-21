import os
import secrets
import logging
from contextlib import asynccontextmanager
from typing import Any

import httpx
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
log = logging.getLogger("wolfempire")

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "").strip()
RENDER_URL = os.getenv("RENDER_EXTERNAL_URL", "").rstrip("/")
MINI_APP_URL = os.getenv(
    "MINI_APP_URL",
    "https://nimessis.github.io/WolfEmpire-MiniApp/"
).strip()

TELEGRAM_API = f"https://api.telegram.org/bot{BOT_TOKEN}"
HTTP_TIMEOUT = httpx.Timeout(20.0, connect=10.0)


class TelegramError(RuntimeError):
    pass


async def telegram(method: str, payload: dict[str, Any]) -> Any:
    if not BOT_TOKEN:
        raise TelegramError("BOT_TOKEN is not configured")
    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
        response = await client.post(f"{TELEGRAM_API}/{method}", json=payload)
        response.raise_for_status()
        data = response.json()
    if not data.get("ok"):
        raise TelegramError(f"{method}: {data.get('description', 'Telegram API error')}")
    return data.get("result")


def app_keyboard() -> dict[str, Any]:
    return {
        "inline_keyboard": [[
            {"text": "ОТКРЫТЬ WOLF EMPIRE", "web_app": {"url": MINI_APP_URL}}
        ]]
    }


async def send_home(chat_id: int, first_name: str = "") -> None:
    greeting = f", {first_name}" if first_name else ""
    await telegram("sendMessage", {
        "chat_id": chat_id,
        "text": (
            f"Добро пожаловать в Wolf Empire{greeting}.\n\n"
            "Нажмите кнопку ниже, чтобы открыть приложение."
        ),
        "reply_markup": app_keyboard(),
        "disable_web_page_preview": True,
    })


async def send_help(chat_id: int) -> None:
    await telegram("sendMessage", {
        "chat_id": chat_id,
        "text": (
            "Команды Wolf Empire:\n"
            "/start — открыть главное меню\n"
            "/catalog — открыть приложение\n"
            "/clean — инструкция по очистке локальной сессии\n"
            "/help — список команд"
        ),
        "reply_markup": app_keyboard(),
    })


async def handle_message(message: dict[str, Any]) -> None:
    chat = message.get("chat") or {}
    chat_id = chat.get("id")
    if not chat_id:
        return

    text = (message.get("text") or "").strip()
    if not text:
        return

    command = text.split(maxsplit=1)[0].split("@", 1)[0].lower()
    first_name = (message.get("from") or {}).get("first_name", "")

    if command == "/start":
        await send_home(chat_id, first_name)
    elif command in ("/catalog", "/app", "/open"):
        await telegram("sendMessage", {
            "chat_id": chat_id,
            "text": "Открываю Wolf Empire.",
            "reply_markup": app_keyboard(),
        })
    elif command == "/help":
        await send_help(chat_id)
    elif command == "/clean":
        await telegram("sendMessage", {
            "chat_id": chat_id,
            "text": (
                "Для очистки локальной сессии откройте приложение и нажмите "
                "«ВЫЙТИ И ОЧИСТИТЬ». Telegram-бот не может удалять данные "
                "браузера или сообщения каталога на внешнем сервере."
            ),
            "reply_markup": app_keyboard(),
        })
    else:
        await telegram("sendMessage", {
            "chat_id": chat_id,
            "text": "Используйте /start, чтобы открыть Wolf Empire, или /help для списка команд.",
            "reply_markup": app_keyboard(),
        })


async def handle_callback(callback: dict[str, Any]) -> None:
    callback_id = callback.get("id")
    if callback_id:
        await telegram("answerCallbackQuery", {
            "callback_query_id": callback_id,
            "text": "Wolf Empire",
        })


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN is missing in Render environment")
    if not WEBHOOK_SECRET:
        raise RuntimeError("WEBHOOK_SECRET is missing in Render environment")
    if not RENDER_URL.startswith("https://"):
        raise RuntimeError("RENDER_EXTERNAL_URL is missing or is not HTTPS")

    await telegram("setWebhook", {
        "url": f"{RENDER_URL}/telegram/webhook",
        "secret_token": WEBHOOK_SECRET,
        "allowed_updates": ["message", "callback_query"],
        "drop_pending_updates": False,
    })
    await telegram("setMyCommands", {
        "commands": [
            {"command": "start", "description": "Открыть Wolf Empire"},
            {"command": "catalog", "description": "Открыть приложение"},
            {"command": "clean", "description": "Очистить локальную сессию"},
            {"command": "help", "description": "Помощь"},
        ]
    })
    await telegram("setChatMenuButton", {
        "menu_button": {
            "type": "web_app",
            "text": "Открыть Wolf Empire",
            "web_app": {"url": MINI_APP_URL},
        }
    })
    log.info("Wolf Empire bot initialized; webhook configured")
    yield


app = FastAPI(title="Wolf Empire Bot", version="2.0.0", lifespan=lifespan)


@app.get("/")
async def health():
    return {
        "ok": True,
        "service": "WolfEmpire-Bot",
        "version": "2.0.0",
        "webhook_configured": bool(BOT_TOKEN and WEBHOOK_SECRET and RENDER_URL),
        "mini_app_url": MINI_APP_URL,
    }


@app.get("/health")
async def health_alias():
    return await health()


@app.post("/telegram/webhook")
async def webhook(
    request: Request,
    x_telegram_bot_api_secret_token: str | None = Header(default=None),
):
    if not x_telegram_bot_api_secret_token or not secrets.compare_digest(
        x_telegram_bot_api_secret_token, WEBHOOK_SECRET
    ):
        raise HTTPException(status_code=403, detail="Invalid webhook secret")

    try:
        update = await request.json()
        if not isinstance(update, dict):
            raise HTTPException(status_code=400, detail="Invalid update")
        if update.get("message"):
            await handle_message(update["message"])
        elif update.get("callback_query"):
            await handle_callback(update["callback_query"])
        return {"ok": True}
    except HTTPException:
        raise
    except Exception:
        log.exception("Failed to process Telegram update")
        # Acknowledge the update to avoid an endless Telegram retry loop.
        return JSONResponse(status_code=200, content={"ok": True, "handled": False})


@app.get("/telegram/webhook")
async def webhook_info():
    return {"ok": True, "endpoint": "POST /telegram/webhook"}
