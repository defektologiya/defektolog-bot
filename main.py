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
.scoreboard{background:linear-gradient(120deg,#fff3d9,#ffe7ed);border:1px solid #f4d9b7;border-radius:18px;padding:18px;margin:18px 0}.scoretop{display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap;font-weight:800}.bar{height:13px;background:#fff;border-radius:99px;overflow:hidden;margin:12px 0}.bar span{display:block;height:100%;width:0;background:linear-gradient(90deg,#f3a43b,#e86b73);transition:width .3s}.level{color:#80501b;font-weight:700}.activity button:disabled{opacity:.65;cursor:default}.reset{background:#64748b!important;margin-top:10px}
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
 <h2>🧸 Bolalar uchun quvnoq bilim olami</h2>
 <p class="intro">Topshiriqlarni bajaring, yulduzchalar to‘plang va yangi darajaga chiqing. Xato qilish ham o‘rganishning bir qismi!</p>
 <div class="scoreboard"><div class="scoretop"><span>⭐ Ballar: <b id="points">0</b></span><span>🏅 Nishon: <b id="badge">Boshlovchi</b></span></div><div class="bar"><span id="progress"></span></div><div class="level" id="levelText"></div><button class="btn reset" onclick="resetGame()">Ballarni yangidan boshlash</button></div>
 <div class="activity" data-task="color"><h3>1. Rangni top! 🎨</h3><p>Qizil rangni tanlang.</p><button class="btn" style="background:#d94b4b" onclick="answer(this,'color',true)">Qizil 🔴</button><button class="btn" style="background:#3478d4" onclick="answer(this,'color',false)">Ko‘k 🔵</button><button class="btn" style="background:#29965a" onclick="answer(this,'color',false)">Yashil 🟢</button><div class="feedback" id="color-feedback"></div></div>
 <div class="activity" data-task="shape"><h3>2. Shaklni tani! 🔷</h3><p>Qaysi shakl dumaloq?</p><button class="btn" onclick="answer(this,'shape',false)">Kvadrat ◼️</button><button class="btn" onclick="answer(this,'shape',true)">Doira 🔴</button><button class="btn" onclick="answer(this,'shape',false)">Uchburchak 🔺</button><div class="feedback" id="shape-feedback"></div></div>
 <div class="activity" data-task="count"><h3>3. Sanab ko‘r! 🍎</h3><p>🍎 🍎 🍎 — nechta olma bor?</p><button class="btn" onclick="answer(this,'count',false)">2 ta</button><button class="btn" onclick="answer(this,'count',true)">3 ta</button><button class="btn" onclick="answer(this,'count',false)">4 ta</button><div class="feedback" id="count-feedback"></div></div>
 <div class="activity" data-task="animal"><h3>4. Hayvon tovushi 🐱</h3><p>Mushuk qanday ovoz chiqaradi?</p><button class="btn" onclick="answer(this,'animal',true)">Miyov-miyov</button><button class="btn" onclick="answer(this,'animal',false)">Vov-vov</button><button class="btn" onclick="answer(this,'animal',false)">Mo‘-mo‘</button><div class="feedback" id="animal-feedback"></div></div>
 <div class="activity" data-task="number"><h3>5. Sonni top! 🔢</h3><p>2 dan keyin qaysi son keladi?</p><button class="btn" onclick="answer(this,'number',false)">1</button><button class="btn" onclick="answer(this,'number',true)">3</button><button class="btn" onclick="answer(this,'number',false)">5</button><div class="feedback" id="number-feedback"></div></div>
 <div class="activity" data-task="fruit"><h3>6. Mevani top! 🍌</h3><p>Qaysi biri meva?</p><button class="btn" onclick="answer(this,'fruit',false)">Stul</button><button class="btn" onclick="answer(this,'fruit',true)">Banan 🍌</button><button class="btn" onclick="answer(this,'fruit',false)">Kitob</button><div class="feedback" id="fruit-feedback"></div></div>
 <p id="celebrate" class="level"></p><a class="back" href="/">← Bosh sahifaga qaytish</a>
</section>
</main>
<footer>© Defektologiya platformasi · Mehr bilan o‘rganamiz</footer>
<script>
const params=new URLSearchParams(location.search);
const mode=params.get('mode');
if(mode==='specialist') document.getElementById('specialist').classList.add('active');
if(mode==='kids') document.getElementById('kids').classList.add('active');
let points=Number(localStorage.getItem('defektologKidsPoints')||0);
const completed=JSON.parse(localStorage.getItem('defektologKidsDone')||'[]');
function renderScore(){document.getElementById('points').textContent=points;const levels=[{min:0,name:'Boshlovchi'},{min:30,name:'Zukko'},{min:60,name:'Bilimdon'},{min:100,name:'Yulduzcha'}];let current=levels[0],next=null;levels.forEach((item,i)=>{if(points>=item.min){current=item;next=levels[i+1]||null;}});document.getElementById('badge').textContent=current.name;const base=current.min,goal=next?next.min:100;document.getElementById('progress').style.width=(next?Math.min(100,((points-base)/(goal-base))*100):100)+'%';document.getElementById('levelText').textContent=next?'Keyingi daraja: '+next.name+' — yana '+Math.max(0,next.min-points)+' ball!':'Ajoyib! Barcha darajalarni zabt etdingiz! 🏆';document.querySelectorAll('[data-task]').forEach(card=>{if(completed.includes(card.dataset.task)){card.querySelectorAll('button').forEach(b=>b.disabled=true);}});}
function answer(button,task,correct){const feedback=document.getElementById(task+'-feedback');if(completed.includes(task))return;if(correct){points+=10;completed.push(task);localStorage.setItem('defektologKidsPoints',String(points));localStorage.setItem('defektologKidsDone',JSON.stringify(completed));feedback.textContent='Barakalla! +10 ball ⭐';document.querySelectorAll('[data-task="'+task+'"] button').forEach(b=>b.disabled=true);document.getElementById('celebrate').textContent='Ajoyib! Davom eting! 🎉';renderScore();}else{feedback.textContent='Yana urinib ko‘ring. Siz uddalaysiz! 😊';}}
function resetGame(){points=0;completed.length=0;localStorage.removeItem('defektologKidsPoints');localStorage.removeItem('defektologKidsDone');document.querySelectorAll('[data-task] button').forEach(b=>b.disabled=false);document.querySelectorAll('.feedback').forEach(el=>el.textContent='');document.getElementById('celebrate').textContent='Yangi o‘yin boshlandi! Omad! 🌟';renderScore();}
renderScore();
</script>
</body>
</html>""")
