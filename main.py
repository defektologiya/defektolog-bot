import asyncio
import logging
import os
from contextlib import asynccontextmanager, suppress

from aiogram import Bot, Dispatcher
from aiogram.filters import CommandStart
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message
from fastapi import FastAPI
from fastapi.responses import HTMLResponse

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("defektolog-platform")

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
SITE_URL = "https://defektolog-bot-production.up.railway.app"
BOT_URL = "https://t.me/Defektolog1bot"

dp = Dispatcher()
bot_task = None


@dp.message(CommandStart())
async def start_handler(message: Message):
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="Saytni ochish", url=SITE_URL)]]
    )
    await message.answer(
        "Assalomu alaykum! Defektologiya platformasiga xush kelibsiz.\n\n"
        "Saytimizga quyidagi tugma orqali o'tishingiz mumkin.",
        reply_markup=keyboard,
    )


async def run_bot():
    bot = Bot(token=BOT_TOKEN)
    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        await bot.session.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    global bot_task
    if BOT_TOKEN:
        bot_task = asyncio.create_task(run_bot())
        logger.info("Telegram bot polling task started")
    else:
        logger.warning("BOT_TOKEN is not configured; website is running without Telegram bot")
    yield
    if bot_task:
        bot_task.cancel()
        with suppress(asyncio.CancelledError):
            await bot_task


app = FastAPI(title="Defektologiya platformasi", lifespan=lifespan)


@app.get("/health")
async def health():
    return {
        "status": "ok",
        "telegram_bot_configured": bool(BOT_TOKEN),
        "telegram_bot": BOT_URL,
    }


@app.get("/", response_class=HTMLResponse)
async def home():
    return HTMLResponse("""<!doctype html>
<html lang="uz">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Defektologiya platformasi</title>
<style>
:root{color-scheme:light;font-family:Inter,Arial,sans-serif;background:#f5f7fb;color:#172033}
*{box-sizing:border-box}body{margin:0;min-height:100vh;display:grid;place-items:center;padding:24px}
main{max-width:760px;width:100%;background:#fff;border:1px solid #e4e9f2;border-radius:22px;padding:clamp(26px,6vw,54px);box-shadow:0 18px 60px #23385b12}
.eyebrow{color:#52647f;font-size:13px;font-weight:700;letter-spacing:.08em;text-transform:uppercase}
h1{font-size:clamp(30px,5vw,46px);line-height:1.12;margin:14px 0}
p{color:#526078;line-height:1.7;font-size:17px}
.status{display:inline-flex;align-items:center;gap:9px;background:#eef8f1;color:#23643a;padding:10px 14px;border-radius:999px;font-size:14px;font-weight:600;margin-top:16px}
.dot{width:8px;height:8px;border-radius:50%;background:#2eaa5b}
.bot-link{display:inline-block;margin-top:22px;padding:13px 20px;background:#2489d8;color:#fff;text-decoration:none;border-radius:12px;font-weight:700}
.bot-link:hover{background:#1677c4}
footer{margin-top:34px;padding-top:20px;border-top:1px solid #edf0f5;color:#8490a3;font-size:13px}
</style>
</head>
<body>
<main>
<div class="eyebrow">Ta’lim va rivojlanish</div>
<h1>Defektologiya platformasi</h1>
<p>Defektologlar va maxsus pedagoglar uchun yagona raqamli platforma.</p>
<p>Telegram botimiz orqali platformaga ulaning.</p>
<a class="bot-link" href="https://t.me/Defektolog1bot" target="_blank" rel="noopener noreferrer">Telegram botga kirish</a>
<div class="status"><span class="dot"></span> Veb-server ishlayapti</div>
<footer>© Defektologiya platformasi</footer>
</main>
</body>
</html>""")
