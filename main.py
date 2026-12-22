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
        inline_keyboard=[
            [InlineKeyboardButton(text="👩‍🏫 Defektolog mutaxassisi", url=f"{SITE_URL}/?mode=specialist")],
            [InlineKeyboardButton(text="🧸 Yosh bolalar", url=f"{SITE_URL}/?mode=kids")],
        ]
    )
    await message.answer(
        "Assalomu alaykum! Defektologiya platformasiga xush kelibsiz.\n\n"
        "Kim uchun bo‘limni tanlang:",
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
<title>Defektologiya — ta’lim va rivojlanish</title>
<style>
:root{font-family:Inter,Arial,sans-serif;color:#18243b;background:#f4f7fc}
*{box-sizing:border-box}body{margin:0}header{background:#183b67;color:white;padding:24px max(22px,calc((100% - 1080px)/2))}
.brand{font-weight:800;font-size:20px}header p{margin:7px 0 0;color:#d5e5fa}
main{max-width:1080px;margin:34px auto;padding:0 20px 50px}
h1{font-size:clamp(28px,4vw,42px);margin:0 0 10px}.intro{color:#5d6c83;line-height:1.65;margin-bottom:26px}
.choices{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:18px}
.card,.panel{background:white;border:1px solid #e3eaf4;border-radius:20px;padding:24px;box-shadow:0 12px 34px #203a6010}
.card h2{margin:8px 0}.card p{color:#5d6c83;line-height:1.6}.emoji{font-size:34px}
a.btn,button.btn{display:inline-block;border:0;border-radius:12px;padding:12px 17px;background:#2369b4;color:white;text-decoration:none;font-weight:700;cursor:pointer;font-size:15px}
.kids a.btn{background:#e87835}.panel{margin-top:24px;display:none}.panel.active{display:block}
.items{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px;margin-top:16px}
.item{background:#f3f7fc;border-radius:14px;padding:16px}.item h3{margin:0 0 8px;font-size:17px}.item p{margin:0;color:#5d6c83;line-height:1.5}
.activity{margin-top:18px;background:#fff8ed;border:1px solid #f6dfb8;border-radius:16px;padding:18px}
.choices button{margin:5px 5px 0 0}.feedback{font-weight:700;min-height:24px;margin-top:12px}
.back{display:inline-block;margin-top:18px;color:#2369b4;text-decoration:none;font-weight:700}
footer{text-align:center;color:#8290a4;padding:22px;border-top:1px solid #e5ebf3}
</style>
</head>
<body>
<header><div class="brand">🌱 Defektologiya platformasi</div><p>O‘rganish, rivojlanish va qo‘llab-quvvatlash</p></header>
<main>
<h1>Xush kelibsiz!</h1>
<p class="intro">Platformadan foydalanish uchun o‘zingizga mos bo‘limni tanlang. Har bir bo‘limda alohida materiallar va mashqlar mavjud.</p>
<div class="choices">
 <section class="card">
  <div class="emoji">👩‍🏫</div><h2>Defektolog mutaxassisi</h2>
  <p>Mutaxassislar uchun mashg‘ulot rejalari, metodik tavsiyalar, kuzatuv varaqalari va amaliy materiallar.</p>
  <a class="btn" href="/?mode=specialist">Mutaxassis bo‘limiga kirish</a>
 </section>
 <section class="card kids">
  <div class="emoji">🧸</div><h2>Yosh bolalar</h2>
  <p>Bolalar uchun ranglar, shakllar, sonlar, diqqat va nutqni rivojlantirishga oid sodda mashqlar.</p>
  <a class="btn" href="/?mode=kids">Bolalar bo‘limiga kirish</a>
 </section>
</div>

<section class="panel" id="specialist">
 <h2>👩‍🏫 Defektolog mutaxassisi bo‘limi</h2>
 <p class="intro">Mashg‘ulotlarni bolaning yoshi, individual ehtiyoji va mutaxassis baholashiga moslab tanlang. Quyidagilar umumiy metodik namunalar hisoblanadi.</p>
 <div class="items">
  <article class="item"><h3>🗣 Nutqni rivojlantirish</h3><p>Tovushlarni tinglash, so‘z boyligini kengaytirish va izchil nutq uchun mashq g‘oyalari.</p></article>
  <article class="item"><h3>🧠 Diqqat va xotira</h3><p>Taqqoslash, guruhlash, ketma-ketlikni topish va eslab qolish mashqlari.</p></article>
  <article class="item"><h3>✍️ Mayda motorika</h3><p>Barmoq o‘yinlari, chizish, shakllarni joylashtirish va qo‘l harakatlari.</p></article>
  <article class="item"><h3>📋 Mashg‘ulot rejasi</h3><p>Salomlashish, asosiy mashq, tanaffus, mustahkamlash va yakuniy rag‘batlantirish ketma-ketligi.</p></article>
  <article class="item"><h3>📝 Kuzatuv varaqasi</h3><p>Mashg‘ulot sanasi, maqsad, bajarilgan topshiriq va keyingi qadamlarni qayd etish uchun namuna.</p></article>
  <article class="item"><h3>🤝 Ota-onalar bilan hamkorlik</h3><p>Uyda bajariladigan qisqa mashqlar va oilaga tushunarli tavsiyalar tayyorlash.</p></article>
 </div>
 <a class="back" href="/">← Bosh sahifaga qaytish</a>
</section>

<section class="panel" id="kids">
 <h2>🧸 Bolalar uchun qiziqarli mashqlar</h2>
 <p class="intro">Mashqlarni shoshilmasdan bajaring. Katta yoshli kishi bolaga o‘qib berishi va yordam berishi mumkin.</p>
 <div class="activity">
  <h3>1. Rangni top!</h3><p>Quyidagi ranglardan <strong>qizil</strong> rangni tanlang.</p>
  <button class="btn" style="background:#d94b4b" onclick="answer(this,'color','ok')">Qizil 🔴</button>
  <button class="btn" style="background:#3478d4" onclick="answer(this,'color','no')">Ko‘k 🔵</button>
  <button class="btn" style="background:#29965a" onclick="answer(this,'color','no')">Yashil 🟢</button>
  <div class="feedback" id="color-feedback" aria-live="polite"></div>
 </div>
 <div class="activity">
  <h3>2. Shaklni tani!</h3><p>Qaysi shakl dumaloq?</p>
  <button class="btn" onclick="answer(this,'shape','no')">Kvadrat ◼️</button>
  <button class="btn" onclick="answer(this,'shape','ok')">Doira 🔴</button>
  <button class="btn" onclick="answer(this,'shape','no')">Uchburchak 🔺</button>
  <div class="feedback" id="shape-feedback" aria-live="polite"></div>
 </div>
 <div class="activity">
  <h3>3. Sanab ko‘r!</h3><p>🍎 🍎 🍎 — nechta olma bor?</p>
  <button class="btn" onclick="answer(this,'count','no')">2 ta</button>
  <button class="btn" onclick="answer(this,'count','ok')">3 ta</button>
  <button class="btn" onclick="answer(this,'count','no')">4 ta</button>
  <div class="feedback" id="count-feedback" aria-live="polite"></div>
 </div>
 <a class="back" href="/">← Bosh sahifaga qaytish</a>
</section>
</main>
<footer>© Defektologiya platformasi · Mehr bilan o‘rganamiz</footer>
<script>
const params=new URLSearchParams(location.search);
const mode=params.get('mode');
if(mode==='specialist') document.getElementById('specialist').classList.add('active');
if(mode==='kids') document.getElementById('kids').classList.add('active');
function answer(button,task,result){
 const feedback=document.getElementById(task+'-feedback');
 feedback.textContent=result==='ok'?'Barakalla! To‘g‘ri javob! ⭐':'Yana bir bor urinib ko‘r! 😊';
}
</script>
</body>
</html>""")
