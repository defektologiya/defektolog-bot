import asyncio
import hashlib
import html
import logging
import os
import secrets
import urllib.request
from pathlib import Path
from contextlib import asynccontextmanager, suppress
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

import asyncpg
from aiogram import Bot, Dispatcher
from aiogram.filters import Command, CommandStart
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, Message, ReplyKeyboardMarkup
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse, FileResponse

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("defektologiya")
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
SITE_URL = os.getenv("SITE_URL", "https://defektolog-bot-production.up.railway.app").rstrip("/")
ADMIN_ID = 6414357228
PREMIUM_PRICE = 10000
PREMIUM_DAYS = 30
TRIAL_HOURS = 24
BOOKS_DIR = Path(os.getenv("BOOKS_DIR", "/tmp/defektolog-books"))
OPEN_BOOKS = {
    "disability-studies-inclusive-education.pdf": "https://openbooks.uct.ac.za/uct/catalog/download/51/77/2551?inline=1",
    "child-growth-and-development.pdf": "https://drive.google.com/uc?export=download&id=1B4e6oKPTFeUE9tXsJMcjsczb6Kj7EfEb",
}


def _download_book(filename, url):
    BOOKS_DIR.mkdir(parents=True, exist_ok=True)
    target = BOOKS_DIR / filename
    if target.exists() and target.stat().st_size > 1024:
        return True
    request = urllib.request.Request(url, headers={"User-Agent": "DefektologiyaOpenLibrary/1.0"})
    try:
        with urllib.request.urlopen(request, timeout=35) as response:
            content_type = response.headers.get("Content-Type", "").lower()
            data = response.read(100 * 1024 * 1024 + 1)
        if len(data) > 100 * 1024 * 1024 or not data.startswith(b"%PDF-"):
            log.warning("Open book download skipped (%s; content-type=%s)", filename, content_type)
            return False
        temp = target.with_suffix(target.suffix + ".part")
        temp.write_bytes(data)
        temp.replace(target)
        log.info("Open-licensed book downloaded: %s (%s bytes)", filename, len(data))
        return True
    except Exception:
        log.exception("Open book download failed: %s", filename)
        return False


async def download_open_books():
    await asyncio.gather(*(asyncio.to_thread(_download_book, name, url) for name, url in OPEN_BOOKS.items()))
dp = Dispatcher()
bot_task = None
pool = None

def now():
    return datetime.now(timezone.utc)

def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()

async def db():
    global pool
    if pool is None:
        if not DATABASE_URL:
            raise RuntimeError("DATABASE_URL is not configured")
        url = DATABASE_URL.replace("postgresql://", "postgres://", 1)
        async def init_connection(conn):
            import json
            await conn.set_type_codec("json", schema="pg_catalog", encoder=json.dumps, decoder=json.loads)
            await conn.set_type_codec("jsonb", schema="pg_catalog", encoder=json.dumps, decoder=json.loads)
        pool = await asyncpg.create_pool(url, min_size=1, max_size=5, command_timeout=30, init=init_connection)
        async with pool.acquire() as c:
            await c.execute("""
            CREATE TABLE IF NOT EXISTS users(
              telegram_id BIGINT PRIMARY KEY, username TEXT, language TEXT NOT NULL DEFAULT 'uz',
              trial_until TIMESTAMPTZ, trial_used BOOLEAN NOT NULL DEFAULT FALSE,
              premium_starts_at TIMESTAMPTZ, premium_until TIMESTAMPTZ, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            CREATE TABLE IF NOT EXISTS auth_tokens(
              token_hash TEXT PRIMARY KEY, telegram_id BIGINT NOT NULL, kind TEXT NOT NULL,
              expires_at TIMESTAMPTZ NOT NULL
            );
            CREATE TABLE IF NOT EXISTS web_sessions(
              token_hash TEXT PRIMARY KEY, telegram_id BIGINT NOT NULL, kind TEXT NOT NULL,
              expires_at TIMESTAMPTZ NOT NULL
            );
            CREATE TABLE IF NOT EXISTS child_progress(
              child_key TEXT PRIMARY KEY, points INTEGER NOT NULL DEFAULT 0,
              completed JSONB NOT NULL DEFAULT '[]'::jsonb, updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            CREATE TABLE IF NOT EXISTS premium_requests(
              id BIGSERIAL PRIMARY KEY, telegram_id BIGINT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
              created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), decided_at TIMESTAMPTZ
            );
            CREATE TABLE IF NOT EXISTS stream_state(
              id INTEGER PRIMARY KEY CHECK(id=1), status TEXT NOT NULL DEFAULT 'soon',
              starts_at TEXT, url TEXT, updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            ALTER TABLE users ADD COLUMN IF NOT EXISTS premium_starts_at TIMESTAMPTZ;
            UPDATE users SET premium_starts_at=created_at WHERE premium_until IS NOT NULL AND premium_starts_at IS NULL;
            INSERT INTO stream_state(id,status) VALUES(1,'soon') ON CONFLICT(id) DO NOTHING;
            """)
    return pool

def new_token():
    return secrets.token_urlsafe(32)

async def make_link(tg_id, kind):
    token = new_token()
    p = await db()
    async with p.acquire() as c:
        await c.execute("INSERT INTO auth_tokens(token_hash,telegram_id,kind,expires_at) VALUES($1,$2,$3,$4)",
                        digest(token), tg_id, kind, now()+timedelta(minutes=15))
    return f"{SITE_URL}/auth?token={quote(token)}"

async def notify_admin(text):
    if BOT_TOKEN:
        try:
            await bot_send_admin(text)
        except Exception:
            log.exception("Could not notify admin")

async def bot_send_admin(text):
    b = Bot(BOT_TOKEN)
    try:
        await b.send_message(ADMIN_ID, text)
    finally:
        await b.session.close()

@dp.message(CommandStart())
async def start_handler(message: Message):
    if message.text and message.text.strip().endswith('premium'):
        p = await db()
        async with p.acquire() as c:
            row = await c.fetchrow("INSERT INTO premium_requests(telegram_id) VALUES($1) RETURNING id", message.from_user.id)
        await message.answer("Premium so‘rovingiz yuborildi. 10 000 so‘m / 30 kun. Admin tasdig‘idan keyin faollashadi.")
        await notify_admin(f"⭐ Premium so‘rovi #{row['id']} — Telegram ID: {message.from_user.id}. Tasdiqlash: /approve {row['id']}")
        return
    p = await db()
    tg_id = message.from_user.id
    async with p.acquire() as c:
        row = await c.fetchrow("SELECT * FROM users WHERE telegram_id=$1", tg_id)
        if row is None:
            trial_end = now()+timedelta(hours=TRIAL_HOURS)
            await c.execute("INSERT INTO users(telegram_id,username,trial_until,trial_used) VALUES($1,$2,$3,TRUE)",
                            tg_id, message.from_user.username, trial_end)
            trial_text = "🎁 Sizga 24 soatlik sinov muddati faollashtirildi."
        else:
            await c.execute("UPDATE users SET username=$2 WHERE telegram_id=$1", tg_id, message.from_user.username)
            trial_text = "Sizning hisobingiz topildi."
    keyboard = ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📚 Ma'lumotlar"), KeyboardButton(text="🧠 Testlar")],
            [KeyboardButton(text="🎮 O'yinlar"), KeyboardButton(text="🧩 Jumboqlar")],
            [KeyboardButton(text="🏆 Reyting"), KeyboardButton(text="👤 Profil")],
            [KeyboardButton(text="📖 Kutubxona"), KeyboardButton(text="⭐ Premium")],
            [KeyboardButton(text="📺 Jonli efir"), KeyboardButton(text="🌐 Sayt")],
        ],
        resize_keyboard=True,
        input_field_placeholder="Bo‘limni tanlang 👇",
    )
    await message.answer(
        "Assalomu alaykum! 🌿 Defektologiya botiga xush kelibsiz.\n\n"
        "📚 Ma'lumotlar, 🧠 testlar, 🎮 o‘yinlar, 🧩 jumboqlar va boshqa bo‘limlardan foydalaning.\n"
        f"{trial_text}\n\n⭐ Premium: 10 000 so‘m / 30 kun.",
        reply_markup=keyboard
    )

@dp.message(Command("admin"))
async def admin_link(message: Message):
    if message.from_user.id != ADMIN_ID:
        return
    link = await make_link(message.from_user.id, "admin")
    await message.answer("Admin paneliga kirish (15 daqiqa amal qiladi):\n"+link)

@dp.message(Command("premium"))
async def premium_command(message: Message):
    p=await db()
    async with p.acquire() as c:
        row=await c.fetchrow("INSERT INTO premium_requests(telegram_id) VALUES($1) RETURNING id",message.from_user.id)
    await message.answer("Premium so‘rovingiz admin ko‘rib chiqishi uchun yuborildi. Obuna 10 000 so‘m / 30 kun. Faollashuv admin tasdig‘idan keyin bo‘ladi.")
    await notify_admin(f"⭐ Premium so‘rovi #{row['id']} — Telegram ID: {message.from_user.id}. Tasdiqlash: /approve {row['id']}")

@dp.message(Command("approve"))
async def approve_premium(message: Message):
    if message.from_user.id != ADMIN_ID: return
    parts=message.text.split()
    if len(parts)!=2 or not parts[1].isdigit():
        await message.answer("Foydalanish: /approve SO‘ROV_ID"); return
    p=await db()
    async with p.acquire() as c:
        async with c.transaction():
            req=await c.fetchrow("UPDATE premium_requests SET status='approved',decided_at=NOW() WHERE id=$1 AND status='pending' RETURNING telegram_id",int(parts[1]))
            if not req:
                await message.answer("Kutilayotgan so‘rov topilmadi."); return
            await c.execute("""INSERT INTO users(telegram_id,trial_until,premium_starts_at,premium_until)
              VALUES($1,NOW()+INTERVAL '24 hours',NOW()+INTERVAL '24 hours',NOW()+INTERVAL '31 days')
              ON CONFLICT(telegram_id) DO UPDATE SET trial_until=NOW()+INTERVAL '24 hours',
              premium_starts_at=NOW()+INTERVAL '24 hours',premium_until=NOW()+INTERVAL '31 days'""",req["telegram_id"])
    await message.answer(f"Premium tasdiqlandi: 24 soat bepul muddat, undan keyin 30 kun Premium.")
    try:
        b=Bot(BOT_TOKEN); await b.send_message(req["telegram_id"],"⭐ Premium tasdiqlandi! Avval 24 soat bepul foydalanasiz, so‘ng 30 kun Premium muddati boshlanadi."); await b.session.close()
    except Exception: pass

@dp.message(Command("reject"))
async def reject_premium(message: Message):
    if message.from_user.id != ADMIN_ID: return
    parts=message.text.split()
    if len(parts)!=2 or not parts[1].isdigit():
        await message.answer("Foydalanish: /reject SO‘ROV_ID"); return
    p=await db()
    async with p.acquire() as c:
        r=await c.execute("UPDATE premium_requests SET status='rejected',decided_at=NOW() WHERE id=$1 AND status='pending'",int(parts[1]))
    await message.answer("So‘rov rad etildi." if r.endswith("1") else "Kutilayotgan so‘rov topilmadi.")

@dp.message(Command("requests"))
async def list_requests(message: Message):
    if message.from_user.id != ADMIN_ID: return
    p=await db()
    async with p.acquire() as c:
        rows=await c.fetch("SELECT id,telegram_id,created_at FROM premium_requests WHERE status='pending' ORDER BY id")
    await message.answer("Kutilayotgan so‘rovlar:\n"+("\n".join(f"#{r['id']} — {r['telegram_id']}" for r in rows) or "Yo‘q"))

@dp.message(Command("stream_plan"))
async def stream_plan(message: Message):
    if message.from_user.id != ADMIN_ID: return
    value=message.text.partition(" ")[2].strip()
    if not value:
        await message.answer("Foydalanish: /stream_plan 2026-12-25 18:00"); return
    p=await db()
    async with p.acquire() as c:
        await c.execute("UPDATE stream_state SET status='planned',starts_at=$1,url=NULL,updated_at=NOW() WHERE id=1",value)
        ids=await c.fetch("SELECT telegram_id FROM users")
    await message.answer("Efir vaqti saqlandi. Foydalanuvchilarga xabar yuborilmoqda.")
    if BOT_TOKEN:
        b=Bot(BOT_TOKEN)
        for r in ids:
            try: await b.send_message(r["telegram_id"],f"📺 Jonli efir rejalashtirildi: {value}. Efir admin boshlagandan keyin ulanishingiz mumkin.")
            except Exception: pass
        await b.session.close()

@dp.message(Command("stream_start"))
async def stream_start(message: Message):
    if message.from_user.id != ADMIN_ID: return
    url=message.text.partition(" ")[2].strip()
    if not url.startswith("https://"):
        await message.answer("Foydalanish: /stream_start https://... (faqat ishonchli HTTPS havola)"); return
    p=await db()
    async with p.acquire() as c:
        await c.execute("UPDATE stream_state SET status='live',url=$1,updated_at=NOW() WHERE id=1",url)
        ids=await c.fetch("SELECT telegram_id FROM users")
    await message.answer("Jonli efir faollashtirildi.")
    b=Bot(BOT_TOKEN)
    for r in ids:
        try: await b.send_message(r["telegram_id"],"🔴 Jonli efir boshlandi. Saytdagi Jonli efir bo‘limidan ulaning.")
        except Exception: pass
    await b.session.close()

@dp.message(Command("stream_end"))
async def stream_end(message: Message):
    if message.from_user.id != ADMIN_ID: return
    p=await db()
    async with p.acquire() as c: await c.execute("UPDATE stream_state SET status='ended',url=NULL,updated_at=NOW() WHERE id=1")
    await message.answer("Jonli efir yakunlandi.")

@dp.message()
async def menu_handler(message: Message):
    text = (message.text or "").strip()
    if text == "/menu":
        keyboard = ReplyKeyboardMarkup(
            keyboard=[
                [KeyboardButton(text="📚 Ma'lumotlar"), KeyboardButton(text="🧠 Testlar")],
                [KeyboardButton(text="🎮 O'yinlar"), KeyboardButton(text="🧩 Jumboqlar")],
                [KeyboardButton(text="🏆 Reyting"), KeyboardButton(text="👤 Profil")],
                [KeyboardButton(text="📖 Kutubxona"), KeyboardButton(text="⭐ Premium")],
                [KeyboardButton(text="📺 Jonli efir"), KeyboardButton(text="🌐 Sayt")],
            ], resize_keyboard=True, input_field_placeholder="Bo‘limni tanlang 👇"
        )
        await message.answer("Asosiy menyu 👇", reply_markup=keyboard)
    elif text == "📚 Ma'lumotlar":
        await message.answer(
            "📚 <b>Defektologiya bo‘yicha ma’lumotlar</b>\n\n"
            "🗣 Logopediya — nutq va tovushlar bilan ishlash.\n"
            "👂 Surdopedagogika — eshitishida qiyinchiligi bo‘lgan bolalarni qo‘llab-quvvatlash.\n"
            "👁 Tiflopedagogika — ko‘rish imkoniyatiga mos ta’lim.\n"
            "🧩 Maxsus pedagogika — individual ta’lim va korreksion yondashuv.\n"
            "🌈 Inklyuziv ta’lim — hamma uchun mos ta’lim muhiti.\n"
            "📋 Diagnostika — kuzatish va mashg‘ulotni rejalash.\n\n"
            "Batafsil metodik materiallar uchun «📖 Kutubxona» bo‘limini tanlang.",
            parse_mode="HTML"
        )
    elif text == "🧠 Testlar":
        await message.answer(
            "🧠 <b>Bilimingizni sinab ko‘ring</b>\n\n"
            "1. Fonematik idrok nimani anglatadi?\n"
            "A) Ranglarni farqlash\nB) Nutq tovushlarini farqlash\nC) Sonlarni sanash\n\n"
            "Javobingizni A, B yoki C shaklida yuboring.",
            parse_mode="HTML"
        )
    elif text.upper() in {"A", "B", "C"}:
        if text.upper() == "B":
            await message.answer("✅ To‘g‘ri! Fonematik idrok — nutq tovushlarini eshitib farqlash qobiliyati.")
        else:
            await message.answer("🔎 Yana urinib ko‘ring. To‘g‘ri javob: B — nutq tovushlarini farqlash.")
    elif text == "🎮 O'yinlar":
        await message.answer(
            "🎮 <b>Rivojlantiruvchi o‘yinlar</b>\n\n"
            "1️⃣ «Ortiqchasini top»: olma, nok, sabzi, shaftoli.\n"
            "2️⃣ «So‘zni davom ettir»: bo-la, ki-tob, mak-tab.\n"
            "3️⃣ «Diqqat»: ⭐ ⭐ 🌙 ⭐ — qaysi belgi boshqacha?\n\n"
            "Javobingizni yozib yuboring.",
            parse_mode="HTML"
        )
    elif text == "🧩 Jumboqlar":
        await message.answer(
            "🧩 <b>Jumboqlar</b>\n\n"
            "1. O‘zi dumaloq, osmonda porlar, tunda ko‘rinib yo‘lni yoritар. Bu nima?\n"
            "2. Varaqlari bor, lekin daraxt emas. Bu nima?\n"
            "Javoblaringizni yuboring!",
            parse_mode="HTML"
        )
    elif text == "🏆 Reyting":
        p = await db()
        async with p.acquire() as c:
            rows = await c.fetch("SELECT points FROM child_progress ORDER BY points DESC LIMIT 10")
        if rows:
            lines = [f"{i}. ⭐ {r['points']} ball" for i, r in enumerate(rows, 1)]
            await message.answer("🏆 <b>Faollik reytingi</b>\n\n" + "\n".join(lines), parse_mode="HTML")
        else:
            await message.answer("🏆 Reyting hozircha bo‘sh. Bolalar bo‘limidagi mashqlarni bajaring!")
    elif text == "👤 Profil":
        p = await db()
        async with p.acquire() as c:
            u = await c.fetchrow("SELECT trial_until,premium_starts_at,premium_until FROM users WHERE telegram_id=$1", message.from_user.id)
        status = "Oddiy foydalanuvchi"
        until = ""
        if u and u["premium_starts_at"] and u["premium_starts_at"] <= now() and u["premium_until"] and u["premium_until"] > now():
            status, until = "⭐ Premium faol", u["premium_until"].strftime("%d.%m.%Y")
        elif u and u["trial_until"] and u["trial_until"] > now():
            status, until = "🎁 Sinov muddati faol", u["trial_until"].strftime("%d.%m.%Y %H:%M")
        await message.answer(
            f"👤 <b>Profilingiz</b>\n\n🆔 Telegram ID: <code>{message.from_user.id}</code>\n"
            f"📌 Holat: {status}\n" + (f"📅 Amal qilish muddati: {until}" if until else ""),
            parse_mode="HTML"
        )
    elif text == "📖 Kutubxona":
        link = await make_link(message.from_user.id, "specialist")
        await message.answer(
            "📖 <b>Elektron kutubxona</b>\nDefektologiya bo‘limi bot orqali tasdiqlanadi. "
            "Quyidagi havola 15 daqiqa amal qiladi:\n" + link,
            parse_mode="HTML"
        )
    elif text == "⭐ Premium":
        await premium_command(message)
    elif text == "📺 Jonli efir":
        p = await db()
        async with p.acquire() as c:
            r = await c.fetchrow("SELECT status,starts_at,url FROM stream_state WHERE id=1")
        if r and r["status"] == "live" and r["url"]:
            keyboard = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🔴 Efirga ulanish", url=r["url"])]])
            await message.answer("📺 Jonli efir boshlandi!", reply_markup=keyboard)
        elif r and r["status"] == "planned":
            await message.answer(f"📺 Jonli efir rejalashtirilgan: {r['starts_at']}")
        else:
            await message.answer("📺 Jonli efir — yaqin orada bo‘ladi. Admin xabar berganidan keyin ulanish mumkin.")
    elif text == "🌐 Sayt":
        await message.answer(
            "🌐 <b>Defektologiya platformasi</b>\n"
            f"🧸 Bolalar bo‘limi: {SITE_URL}/?mode=kids\n"
            "👩‍🏫 Mutaxassislar bo‘limi: «📖 Kutubxona» tugmasi orqali botdan ruxsat oling.",
            parse_mode="HTML"
        )

async def run_bot():
    b=Bot(BOT_TOKEN)
    try:
        await b.delete_webhook(drop_pending_updates=False)
        await dp.start_polling(b,allowed_updates=dp.resolve_used_update_types())
    finally: await b.session.close()

@asynccontextmanager
async def lifespan(app: FastAPI):
    global bot_task
    await db()
    await download_open_books()
    if BOT_TOKEN: bot_task=asyncio.create_task(run_bot())
    else: log.warning("BOT_TOKEN missing; website only")
    yield
    if bot_task:
        bot_task.cancel()
        with suppress(asyncio.CancelledError): await bot_task
    if pool: await pool.close()

app=FastAPI(title="Defektologiya",lifespan=lifespan)

async def session_info(request):
    token=request.cookies.get("def_session")
    if not token: return None
    p=await db()
    async with p.acquire() as c:
        return await c.fetchrow("SELECT telegram_id,kind FROM web_sessions WHERE token_hash=$1 AND expires_at>NOW()",digest(token))

@app.get("/books/{filename}")
async def get_book(filename: str):
    if filename not in OPEN_BOOKS:
        raise HTTPException(404, "Book not found")
    path = BOOKS_DIR / filename
    if not path.exists():
        raise HTTPException(503, "PDF hozircha serverga yuklanmagan. Keyinroq urinib ko‘ring.")
    return FileResponse(path, media_type="application/pdf", filename=filename)

@app.get("/health")
async def health():
    return {"status":"ok","database_configured":bool(DATABASE_URL),"telegram_bot_configured":bool(BOT_TOKEN)}

@app.get("/auth")
async def auth(request: Request):
    token=request.query_params.get("token","")
    if not token: raise HTTPException(400,"Token missing")
    p=await db()
    async with p.acquire() as c:
        row=await c.fetchrow("DELETE FROM auth_tokens WHERE token_hash=$1 AND expires_at>NOW() RETURNING telegram_id,kind",digest(token))
        if not row: raise HTTPException(403,"Link expired or already used. Telegram botdan yangi havola oling.")
        session=new_token()
        await c.execute("INSERT INTO web_sessions(token_hash,telegram_id,kind,expires_at) VALUES($1,$2,$3,$4)",
                        digest(session),row["telegram_id"],row["kind"],now()+timedelta(days=7))
    response=RedirectResponse("/?mode=admin" if row["kind"]=="admin" else "/?mode=specialist",status_code=303)
    response.set_cookie("def_session",session,httponly=True,secure=True,samesite="lax",max_age=604800)
    return response

@app.post("/api/logout")
async def logout(request: Request):
    token=request.cookies.get("def_session")
    if token:
        p=await db()
        async with p.acquire() as c: await c.execute("DELETE FROM web_sessions WHERE token_hash=$1",digest(token))
    r=JSONResponse({"ok":True}); r.delete_cookie("def_session"); return r

@app.get("/api/me")
async def me(request: Request):
    s=await session_info(request)
    if not s: return {"authorized":False}
    p=await db()
    async with p.acquire() as c:
        u=await c.fetchrow("SELECT trial_until,premium_starts_at,premium_until FROM users WHERE telegram_id=$1",s["telegram_id"])
    trial_active=bool(u["trial_until"] and u["trial_until"]>now())
    premium_active=bool(u["premium_starts_at"] and u["premium_starts_at"]<=now() and u["premium_until"] and u["premium_until"]>now())
    return {"authorized":True,"kind":s["kind"],"premium":premium_active,"trial_active":trial_active,"trial_until":u["trial_until"].isoformat() if u["trial_until"] else None,"premium_starts_at":u["premium_starts_at"].isoformat() if u["premium_starts_at"] else None,"premium_until":u["premium_until"].isoformat() if u["premium_until"] else None}

@app.get("/api/stream")
async def stream():
    p=await db()
    async with p.acquire() as c: r=await c.fetchrow("SELECT status,starts_at,url FROM stream_state WHERE id=1")
    return dict(r) if r else {"status":"soon"}

@app.get("/api/progress")
async def progress(request: Request, child_key: str):
    if len(child_key)<24 or len(child_key)>80: raise HTTPException(400,"Invalid profile")
    p=await db()
    async with p.acquire() as c:
        r=await c.fetchrow("SELECT points,completed FROM child_progress WHERE child_key=$1",digest(child_key))
    return {"points":r["points"] if r else 0,"completed":r["completed"] if r else []}

@app.post("/api/complete")
async def complete(request: Request):
    data=await request.json()
    key=str(data.get("child_key",""))
    task=str(data.get("task",""))
    consent=bool(data.get("guardian_consent",False))
    if len(key)<24 or len(key)>80 or not task or len(task)>60: raise HTTPException(400,"Invalid request")
    if not consent: raise HTTPException(403,"Ota-ona yoki vasiy roziligi kerak")
    allowed_tasks={"speech","memory","attention","logic","motor"}
    if task not in allowed_tasks: raise HTTPException(400,"Unknown activity")
    p=await db()
    async with p.acquire() as c:
        async with c.transaction():
            await c.execute("SELECT pg_advisory_xact_lock(hashtext($1))",digest(key))
            row=await c.fetchrow("SELECT points,completed FROM child_progress WHERE child_key=$1 FOR UPDATE",digest(key))
            done=list(row["completed"]) if row else []
            if task in done:
                return {"ok":True,"already":True,"points":row["points"]}
            done.append(task)
            points=(row["points"] if row else 0)+10
            await c.execute("""INSERT INTO child_progress(child_key,points,completed) VALUES($1,$2,$3::jsonb)
              ON CONFLICT(child_key) DO UPDATE SET points=EXCLUDED.points,completed=EXCLUDED.completed,updated_at=NOW()""",
              digest(key),points,done)
    await notify_admin(f"🧸 Bolalar mashqi bajarildi. Anonim profil: {digest(key)[:10]}; mashq: {task}; jami ball: {points}.")
    return {"ok":True,"points":points,"completed":done}

@app.get("/api/admin/summary")
async def admin_summary(request: Request):
    s=await session_info(request)
    if not s or s["kind"]!="admin" or s["telegram_id"]!=ADMIN_ID: raise HTTPException(403,"Admin only")
    p=await db()
    async with p.acquire() as c:
        users=await c.fetchval("SELECT COUNT(*) FROM users")
        pending=await c.fetchval("SELECT COUNT(*) FROM premium_requests WHERE status='pending'")
        children=await c.fetchval("SELECT COUNT(*) FROM child_progress")
        points=await c.fetchval("SELECT COALESCE(SUM(points),0) FROM child_progress")
        requests=await c.fetch("SELECT id,telegram_id,created_at FROM premium_requests WHERE status='pending' ORDER BY id")
    return {"users":users,"pending":pending,"child_profiles":children,"points":points,
            "requests":[{"id":r["id"],"telegram_id":r["telegram_id"],"created_at":r["created_at"].isoformat()} for r in requests]}

@app.post("/api/admin/approve/{request_id}")
async def admin_approve(request_id:int,request:Request):
    s=await session_info(request)
    if not s or s["kind"]!="admin" or s["telegram_id"]!=ADMIN_ID: raise HTTPException(403,"Admin only")
    p=await db()
    async with p.acquire() as c:
        async with c.transaction():
            r=await c.fetchrow("UPDATE premium_requests SET status='approved',decided_at=NOW() WHERE id=$1 AND status='pending' RETURNING telegram_id",request_id)
            if not r: raise HTTPException(404,"Request not found")
            await c.execute("""INSERT INTO users(telegram_id,trial_until,premium_starts_at,premium_until)
              VALUES($1,NOW()+INTERVAL '24 hours',NOW()+INTERVAL '24 hours',NOW()+INTERVAL '31 days')
              ON CONFLICT(telegram_id) DO UPDATE SET trial_until=NOW()+INTERVAL '24 hours',
              premium_starts_at=NOW()+INTERVAL '24 hours',premium_until=NOW()+INTERVAL '31 days'""",r["telegram_id"])
    try:
        b=Bot(BOT_TOKEN)
        try: await b.send_message(r["telegram_id"],"⭐ Premium obunangiz faollashtirildi. 30 kun foydalanishingiz mumkin.")
        finally: await b.session.close()
    except Exception: log.exception("Premium activation notification failed")
    return {"ok":True}

@app.post("/api/admin/reject/{request_id}")
async def admin_reject(request_id:int,request:Request):
    s=await session_info(request)
    if not s or s["kind"]!="admin" or s["telegram_id"]!=ADMIN_ID: raise HTTPException(403,"Admin only")
    p=await db()
    async with p.acquire() as c:
        r=await c.fetchrow("UPDATE premium_requests SET status='rejected',decided_at=NOW() WHERE id=$1 AND status='pending' RETURNING telegram_id",request_id)
    if not r: raise HTTPException(404,"Request not found")
    try:
        b=Bot(BOT_TOKEN)
        try: await b.send_message(r["telegram_id"],"Premium so‘rovingiz hozircha tasdiqlanmadi. Batafsil ma’lumot uchun administratorga murojaat qiling.")
        finally: await b.session.close()
    except Exception: log.exception("Premium rejection notification failed")
    return {"ok":True}

@app.get("/",response_class=HTMLResponse)
async def home():
    return HTMLResponse(PAGE)

PAGE = r"""<!doctype html>
<html lang="uz"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Defektologiya | Ta’lim va rivojlanish</title>
<style>
:root{--ink:#20334b;--muted:#718096;--blue:#397b8e;--mint:#e7f5ef;--line:#e3ece9;--paper:#f5faf8;--orange:#e9a35b;--lav:#eeeafd;font-family:Inter,ui-sans-serif,system-ui,Arial}
*{box-sizing:border-box}html{scroll-behavior:smooth}body{margin:0;background:radial-gradient(circle at 8% 12%,#e9f7f1 0,transparent 27%),radial-gradient(circle at 94% 34%,#f1edff 0,transparent 24%),var(--paper);color:var(--ink)}a{color:inherit;text-decoration:none}button,select{font:inherit}button:focus-visible,a:focus-visible,select:focus-visible{outline:3px solid #8cc9bd;outline-offset:3px}
header{background:rgba(255,255,255,.9);backdrop-filter:blur(16px);border-bottom:1px solid var(--line);position:sticky;top:0;z-index:5}.nav{max-width:1180px;margin:auto;padding:15px 22px;display:flex;align-items:center;justify-content:space-between;gap:16px}.brand{display:flex;gap:11px;align-items:center;font-weight:850;font-size:18px}.logo{width:42px;height:42px;border-radius:14px;background:linear-gradient(135deg,#d7f2e8,#dcecff);display:grid;place-items:center;font-size:22px}.navlinks{display:flex;gap:18px;align-items:center;color:#53647a;font-size:14px}.lang{border:1px solid var(--line);border-radius:10px;background:white;padding:9px}.wrap{max-width:1180px;margin:30px auto;padding:0 22px 60px}.hero{background:linear-gradient(120deg,#e5f4ee 0%,#eaf1fc 58%,#fff0e4 100%);border:1px solid #e0eee9;border-radius:30px;padding:42px;display:grid;grid-template-columns:1.25fr .75fr;gap:25px;align-items:center;box-shadow:0 18px 55px #294f4510}.eyebrow{color:#28765c;font-weight:800;font-size:12px;letter-spacing:1.5px;text-transform:uppercase}.hero h1{font-size:clamp(30px,4vw,48px);line-height:1.1;margin:12px 0}.hero p{color:#52647b;line-height:1.7;max-width:620px}.heroart{min-height:220px;border-radius:24px;background:radial-gradient(circle at 50% 38%,#fff 0 18%,transparent 19%),linear-gradient(145deg,#f5fffa,#e3f3ef 55%,#ece9ff);display:grid;place-items:center;font-size:100px;box-shadow:inset 0 0 0 1px #ffffff,0 14px 35px #365b5010}.btn{border:0;background:linear-gradient(135deg,#397b8e,#4d9b91);color:white;padding:13px 18px;border-radius:13px;font-weight:750;display:inline-flex;align-items:center;gap:8px;cursor:pointer;box-shadow:0 7px 16px #397b8e20;transition:transform .18s,filter .18s}.btn:hover{filter:brightness(1.04);transform:translateY(-1px)}.btn.orange{background:var(--orange)}.btn.light{background:#eaf1f8;color:#244b76}.sectionhead{display:flex;justify-content:space-between;align-items:end;margin:34px 0 16px;gap:12px}.sectionhead h2{margin:0;font-size:24px}.sectionhead p{margin:5px 0 0;color:var(--muted)}.grid{display:grid;grid-template-columns:repeat(3,1fr);gap:16px}.card{background:white;border:1px solid var(--line);border-radius:20px;padding:21px;box-shadow:0 8px 25px #203a6008}.card .ico{width:48px;height:48px;border-radius:15px;background:#edf6f2;display:grid;place-items:center;font-size:24px}.card h3{margin:14px 0 7px}.card p{color:var(--muted);line-height:1.55;font-size:14px}.pill{display:inline-block;border-radius:99px;background:#edf5f2;color:#39765f;padding:6px 10px;font-size:12px;font-weight:750}.panel{display:none;background:rgba(255,255,255,.96);border:1px solid var(--line);border-radius:22px;padding:24px;margin-top:24px;box-shadow:0 12px 34px #294f4508}.panel.active{display:block}.panel h2{margin-top:0}.tiles{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}.tile{padding:16px;border-radius:15px;background:linear-gradient(145deg,#f6fbf8,#f3f5fc);border:1px solid #e8efed}.tile h3{margin:0 0 7px;font-size:16px}.tile p{color:var(--muted);font-size:14px;line-height:1.5;margin:0}.activity{background:#fffaf3;border:1px solid #f3e2c9;padding:18px;border-radius:16px;margin:14px 0}.activity button{margin:5px 5px 0 0}.feedback{min-height:22px;font-weight:750;color:#27765a}.score{display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap;background:#eef6f2;border-radius:16px;padding:16px;font-weight:800}.stream{background:#f3f7fc;border:1px dashed #b9cadc;border-radius:16px;padding:18px;margin-top:15px}.adminbox{background:#f6f9fc;border-radius:14px;padding:15px;margin:10px 0}.muted{color:var(--muted)}footer{border-top:1px solid var(--line);padding:25px;text-align:center;color:#8491a2;font-size:13px}
@media(max-width:800px){.hero{grid-template-columns:1fr;padding:27px}.heroart{min-height:130px;font-size:65px}.grid,.tiles{grid-template-columns:1fr 1fr}.navlinks a{display:none}}
@media(max-width:520px){.grid,.tiles{grid-template-columns:1fr}.wrap{padding:0 14px 40px}.hero{padding:22px}.nav{padding:12px 14px}}
</style></head><body>
<header><nav class="nav"><a class="brand" href="/"><span class="logo">🌱</span><span>Defektologiya<br><small style="font-size:11px;color:#8190a2;font-weight:600">Ta’lim • Rivojlanish • Mehr</small></span></a><div class="navlinks"><a href="#directions">Yo‘nalishlar</a><a href="#children">Bolalar</a><a href="#library">Kutubxona</a><select class="lang" id="lang" aria-label="Til"><option value="uz">UZ</option><option value="ru">RU</option></select></div></nav></header>
<main class="wrap">
<section class="hero"><div><div class="eyebrow" data-i="eyebrow">BILIM VA RIVOJLANISH MAYDONI</div><h1 data-i="hero">Har bir bolaning imkoniyati — yangi qadam.</h1><p data-i="intro">Defektologlar, pedagoglar, ota-onalar va bolalar uchun yagona ta’lim platformasi. Metodik materiallar, rivojlantiruvchi mashqlar va foydali resurslar bir joyda.</p><a class="btn" href="#directions" data-i="explore">Platformani ko‘rish →</a></div><div class="heroart" role="img" aria-label="Defektologiya, nutq va rivojlanish">🧠🗣️🌱</div></section>
<div class="sectionhead" id="directions"><div><h2 data-i="directions">Asosiy yo‘nalishlar</h2><p data-i="directionSub">Kerakli bo‘limni tanlang</p></div></div>
<div class="grid">
<article class="card"><div class="ico">👩‍🏫</div><span class="pill">Mutaxassislar</span><h3 data-i="specialist">Defektologiya markazi</h3><p data-i="specialistText">Ilmiy-metodik manbalar, diagnostika, korreksion mashg‘ulotlar va amaliy tavsiyalar.</p><button class="btn" onclick="openMode('specialist')" data-i="enter">Kirish</button></article>
<article class="card"><div class="ico">🧸</div><span class="pill" style="background:#fff2e8;color:#9b5c2b">Ochiq bo‘lim</span><h3 data-i="kids">Bolalar olami</h3><p data-i="kidsText">Nutq, diqqat, xotira, mantiq va mayda motorikani rivojlantiruvchi mashqlar.</p><button class="btn orange" onclick="openMode('kids')" data-i="play">Mashqlarni boshlash</button></article>
<article class="card"><div class="ico">⭐</div><span class="pill">Premium</span><h3 data-i="premium">Premium imkoniyatlar</h3><p data-i="premiumText">Maxsus materiallar va kengaytirilgan resurslar. 10 000 so‘m / 30 kun.</p><a class="btn light" href="https://t.me/Defektolog1bot" data-i="bot">Telegram bot</a></article>
</div>
<section class="panel" id="specialist"><h2 data-i="specialist">👩‍🏫 Defektologiya markazi</h2><p class="muted" data-i="authNote">Bu bo‘limga faqat Telegram bot orqali tasdiqlangan foydalanuvchilar kira oladi.</p><div id="specialistContent"></div><div id="library" style="display:none"><div class="sectionhead"><div><h2 data-i="library">Elektron kutubxona</h2><p data-i="librarySub">Defektologiya bo‘yicha asosiy ilmiy va amaliy yo‘nalishlar</p></div></div><div class="tiles" id="libraryTiles"></div><h3 data-i="booksTitle">📚 Kitoblar va ochiq qo‘llanmalar</h3><div class="tiles" id="libraryBooks"></div><p class="muted" id="libraryNote"></p></div><a class="btn light" href="https://t.me/Defektolog1bot" data-i="getAccess">Botdan ruxsat olish</a></section>
<section class="panel" id="kids"><h2 data-i="kids">🧸 Bolalar olami</h2><p class="muted" data-i="kidsIntro">Ota-ona yoki vasiy roziligi bilan mashqlar natijasi saqlanadi. Ism, telefon yoki boshqa shaxsiy ma’lumot so‘ralmaydi.</p><label style="display:block;margin:12px 0"><input type="checkbox" id="consent"> <span data-i="consent">Men ota-ona yoki vasiy sifatida anonim mashq natijalarini saqlashga roziman.</span></label><div class="score">⭐ <span data-i="points">Ballar</span>: <b id="points">0</b> <span id="level">Boshlovchi</span></div>
<div class="activity" data-task="speech"><h3>🗣 1. Tovushni tingla</h3><p>“A” tovushini ayting va eshiting.</p><button class="btn light" onclick="speak('A')">🔊 Eshitish</button><button class="btn" onclick="complete('speech')">Bajardim</button><div class="feedback" id="speech-f"></div></div>
<div class="activity" data-task="memory"><h3>🧠 2. Xotira</h3><p>Olma, kitob, quyosh so‘zlarini eslab qoling.</p><button class="btn light" onclick="speak('Olma. Kitob. Quyosh.')">🔊 Tinglash</button><button class="btn" onclick="complete('memory')">Bajardim</button><div class="feedback" id="memory-f"></div></div>
<div class="activity" data-task="attention"><h3>👀 3. Diqqat</h3><p>Qaysi belgi boshqacha? ⭐ ⭐ 🌙 ⭐</p><button class="btn" onclick="complete('attention')">🌙</button><button class="btn light" onclick="speak('Yulduz, yulduz, oy, yulduz')">🔊 Tinglash</button><div class="feedback" id="attention-f"></div></div>
<div class="activity" data-task="logic"><h3>🔢 4. Mantiq</h3><p>2 dan keyin qaysi son keladi?</p><button class="btn light" onclick="complete('logic')">3</button><button class="btn" onclick="speak('Ikki, uch')">🔊 Tinglash</button><div class="feedback" id="logic-f"></div></div>
<div class="activity" data-task="motor"><h3>✋ 5. Mayda motorika</h3><p>Barmoqlaringiz bilan sekin 1 dan 5 gacha sanang.</p><button class="btn light" onclick="speak('Bir, ikki, uch, to‘rt, besh')">🔊 Tinglash</button><button class="btn" onclick="complete('motor')">Bajardim</button><div class="feedback" id="motor-f"></div></div>
<div class="stream"><h3>📺 Jonli efir</h3><p id="streamText">Yaqin orada bo‘ladi.</p><a id="streamLink" class="btn" style="display:none" target="_blank" rel="noopener">Jonli efirga ulanish</a></div>
</section>
<section class="panel" id="admin"><h2>🔐 Admin boshqaruvi</h2><div id="adminData" class="adminbox">Ma’lumot yuklanmoqda...</div></section>

</main><footer>© Defektologiya platformasi · O‘zbekcha / Русский</footer>
<script>
const T={uz:{eyebrow:"BILIM VA RIVOJLANISH MAYDONI",hero:"Har bir bolaning imkoniyati — yangi qadam.",intro:"Defektologlar, pedagoglar, ota-onalar va bolalar uchun yagona ta’lim platformasi. Metodik materiallar, rivojlantiruvchi mashqlar va foydali resurslar bir joyda.",explore:"Platformani ko‘rish →",directions:"Asosiy yo‘nalishlar",directionSub:"Kerakli bo‘limni tanlang",specialist:"Defektologiya markazi",specialistText:"Ilmiy-metodik manbalar, diagnostika, korreksion mashg‘ulotlar va amaliy tavsiyalar.",kids:"Bolalar olami",kidsText:"Nutq, diqqat, xotira, mantiq va mayda motorikani rivojlantiruvchi mashqlar.",premium:"Premium imkoniyatlar",premiumText:"Maxsus materiallar va kengaytirilgan resurslar. 10 000 so‘m / 30 kun.",enter:"Kirish",play:"Mashqlarni boshlash",bot:"Telegram bot",authNote:"Bu bo‘limga faqat Telegram bot orqali tasdiqlangan foydalanuvchilar kira oladi.",getAccess:"Botdan ruxsat olish",kidsIntro:"Ota-ona yoki vasiy roziligi bilan mashqlar natijasi saqlanadi. Ism, telefon yoki boshqa shaxsiy ma’lumot so‘ralmaydi.",consent:"Men ota-ona yoki vasiy sifatida anonim mashq natijalarini saqlashga roziman.",points:"Ballar",library:"Elektron kutubxona",librarySub:"Defektologiya bo‘yicha asosiy ilmiy va amaliy yo‘nalishlar"},ru:{eyebrow:"ПРОСТРАНСТВО ЗНАНИЙ И РАЗВИТИЯ",hero:"Возможности каждого ребёнка — новый шаг.",intro:"Образовательная платформа для дефектологов, педагогов, родителей и детей. Методические материалы, развивающие упражнения и полезные ресурсы в одном месте.",explore:"Открыть платформу →",directions:"Основные направления",directionSub:"Выберите нужный раздел",specialist:"Центр дефектологии",specialistText:"Научно-методические ресурсы, диагностика, коррекционные занятия и практические рекомендации.",kids:"Мир детей",kidsText:"Упражнения для развития речи, внимания, памяти, логики и мелкой моторики.",premium:"Возможности Premium",premiumText:"Специальные материалы и расширенные ресурсы. 10 000 сум / 30 дней.",enter:"Войти",play:"Начать упражнения",bot:"Telegram-бот",authNote:"Доступ в этот раздел предоставляется только после подтверждения через Telegram-бота.",getAccess:"Получить доступ через бот",kidsIntro:"Результаты сохраняются только с согласия родителя или опекуна. Имя, телефон и другие личные данные не запрашиваются.",consent:"Я родитель или опекун и согласен(на) на сохранение анонимных результатов занятий.",points:"Баллы",library:"Электронная библиотека",librarySub:"Основные научные и практические направления дефектологии"}};
let lang="uz",childKey=localStorage.getItem("childKey");if(!childKey){childKey=crypto.randomUUID()+crypto.randomUUID();localStorage.setItem("childKey",childKey)}
function tr(k){return (T[lang]||T.uz)[k]||k}
document.getElementById("lang").addEventListener("change",e=>{lang=e.target.value;document.querySelectorAll("[data-i]").forEach(el=>el.textContent=tr(el.dataset.i))});
function openMode(m){document.querySelectorAll(".panel").forEach(x=>x.classList.remove("active"));document.getElementById(m).classList.add("active");history.replaceState(null,"","/?mode="+m);if(m==="specialist")loadSpecialist();if(m==="kids")loadProgress();if(m==="admin")loadAdmin();document.getElementById(m).scrollIntoView({behavior:"smooth",block:"start"})}
async function loadSpecialist(){const el=document.getElementById("specialistContent");try{const r=await fetch("/api/me");const d=await r.json();if(!d.authorized||!["specialist","admin"].includes(d.kind)){el.innerHTML="<p>🔒 Bo‘lim yopiq. Telegram botdan ruxsat havolasini oling.</p>";return}document.getElementById("library").style.display="block";const items=lang==="ru"?[["🗣","Логопедия","Звуки речи, фонематическое восприятие, словарь и связная речь."],["👂","Сурдопедагогика","Обучение детей с нарушениями слуха."],["👁","Тифлопедагогика","Методики обучения детей с нарушениями зрения."],["🧩","Олигофренопедагогика","Поддержка обучения при интеллектуальных особенностях."],["🧠","Специальная педагогика","Индивидуальные образовательные маршруты и коррекция."],["🌈","Инклюзивное образование","Адаптация среды и совместное обучение."],["🧩","Аутизм: образовательные подходы","Структурированное обучение и визуальная поддержка."],["🧒","Детская психология","Развитие, общение и эмоциональные навыки."],["📋","Диагностика","Наблюдение, оценка и планирование занятий."],["✋","Коррекционные упражнения","Практические задания и развитие навыков."],["🌍","Зарубежные исследования","Международные научные публикации и рекомендации."],["📚","Открытые книги и пособия","Материалы с открытой лицензией или разрешением."]]:[["🗣","Logopediya","Nutq tovushlari, fonematik idrok, lug‘at va bog‘lanishli nutq."],["👂","Surdopedagogika","Eshitishida qiyinchiligi bo‘lgan bolalar ta’limi."],["👁","Tiflopedagogika","Ko‘rish imkoniyati cheklangan bolalar metodikalari."],["🧩","Oligofrenopedagogika","Intellektual rivojlanish xususiyatlarida ta’limni qo‘llab-quvvatlash."],["🧠","Maxsus pedagogika","Individual ta’lim yo‘nalishlari va korreksion yondashuv."],["🌈","Inklyuziv ta’lim","Ta’lim muhitini moslashtirish va hamkorlik."],["🧩","Autizm bo‘yicha metodikalar","Tuzilmali ta’lim va vizual ko‘mak."],["🧒","Bolalar psixologiyasi","Rivojlanish, muloqot va hissiy ko‘nikmalar."],["📋","Diagnostika","Kuzatish, baholash va mashg‘ulot rejalash."],["✋","Korreksion mashqlar","Amaliy topshiriqlar va ko‘nikmalarni rivojlantirish."],["🌍","Xorijiy tadqiqotlar","Xalqaro ilmiy maqolalar va tavsiyalar."],["📚","Ochiq kitoblar va qo‘llanmalar","Ochiq litsenziyali yoki ruxsat berilgan materiallar."]];document.getElementById("libraryTiles").innerHTML=items.map(x=>"<div class='tile'><h3>"+x[0]+" "+x[1]+"</h3><p>"+x[2]+"</p></div>").join("");
const books=lang==="ru"?[
["Disability Studies in Inclusive Education","Judith McKenzie и др. · Инклюзивное образование · CC BY","/books/disability-studies-inclusive-education.pdf","Скачать PDF с сервера"],
["Inclusive Education Strategies: A Textbook","Renáta Tichá и др. · Практики инклюзивного обучения","https://ici-s.umn.edu/products/kUXQjLOkSy-YdzqaH","Бесплатный PDF"],
["Child Growth and Development","Jennifer Paris, Antoinette Ricardo, Dawn Rymond · CC BY","/books/child-growth-and-development.pdf","Скачать PDF с сервера"],
["The Whole Child: Development in the Early Years","Deirdre Budzyna, Doris Buckley · CC BY-NC-SA","https://rotel.pressbooks.pub/whole-child/","Читать / PDF"],
["Human Development","Portland State University · CC BY-NC-SA","https://pdxscholar.library.pdx.edu/pdxopen/35/","Читать / PDF"],
["Lifespan Development","Stephanie Hazen, Celeste Mazur · CC BY-NC-SA","https://mlpp.pressbooks.pub/lifespandevelopment1720/","Читать книгу"],
["Inclusive Education Booklet Collection","UNICEF · 14 тематических пособий","https://www.unicef.org/lac/en/reports/inclusive-education-booklet-collection","Открыть коллекцию PDF"],
["Teaching the Student with Autism Spectrum Disorder","Manitoba Education · практическое руководство","https://edu.gov.mb.ca/k12/specedu/aut/pdf/ASD_Document.pdf","Открыть PDF"]
]:[
["Disability Studies in Inclusive Education","Judith McKenzie va boshq. · Inklyuziv ta’lim · CC BY","/books/disability-studies-inclusive-education.pdf","Serverdan PDF yuklash"],
["Inclusive Education Strategies: A Textbook","Renáta Tichá va boshq. · Inklyuziv ta’lim amaliyoti","https://ici-s.umn.edu/products/kUXQjLOkSy-YdzqaH","Bepul PDF"],
["Child Growth and Development","Jennifer Paris, Antoinette Ricardo, Dawn Rymond · CC BY","/books/child-growth-and-development.pdf","Serverdan PDF yuklash"],
["The Whole Child: Development in the Early Years","Deirdre Budzyna, Doris Buckley · CC BY-NC-SA","https://rotel.pressbooks.pub/whole-child/","O‘qish / PDF"],
["Human Development","Portland State University · CC BY-NC-SA","https://pdxscholar.library.pdx.edu/pdxopen/35/","O‘qish / PDF"],
["Lifespan Development","Stephanie Hazen, Celeste Mazur · CC BY-NC-SA","https://mlpp.pressbooks.pub/lifespandevelopment1720/","Kitobni o‘qish"],
["Inclusive Education Booklet Collection","UNICEF · 14 ta mavzuli qo‘llanma","https://www.unicef.org/lac/en/reports/inclusive-education-booklet-collection","PDF to‘plamini ochish"],
["Teaching the Student with Autism Spectrum Disorder","Manitoba Education · amaliy qo‘llanma","https://edu.gov.mb.ca/k12/specedu/aut/pdf/ASD_Document.pdf","PDFni ochish"]
];
document.getElementById("libraryBooks").innerHTML=books.map(b=>"<div class='tile'><h3>📘 "+b[0]+"</h3><p>"+b[1]+"</p><a class='btn light' href='"+b[2]+"' target='_blank' rel='noopener noreferrer'>"+b[3]+"</a></div>").join("");
document.getElementById("libraryNote").textContent=lang==="ru"?"Материалы открываются на официальных сайтах издателей. Лицензии CC BY-NC-SA не разрешают коммерческое распространение; защищённые книги доступны только по ссылкам правообладателей.":"Materiallar nashriyot va rasmiy tashkilotlarning saytlarida ochiladi. CC BY-NC-SA litsenziyasi tijoriy tarqatishga ruxsat bermaydi; mualliflik huquqi bilan himoyalangan kitoblar faqat rasmiy havola orqali beriladi.";
el.innerHTML="<p>🔐 Telegram orqali tasdiqlandi. Quyida mutaxassislar kutubxonasi bo‘limlari mavjud.</p><p class='muted'>Obuna holati: "+(d.premium?"Premium faol":d.trial_active?"24 soatlik bepul muddat faol":"Premium faol emas")+"</p>";}catch(e){el.textContent="Ulanishda xatolik. Keyinroq urinib ko‘ring."}}
async function loadProgress(){try{let r=await fetch("/api/progress?child_key="+encodeURIComponent(childKey));let d=await r.json();document.getElementById("points").textContent=d.points;document.getElementById("level").textContent=d.points>=50?"Bilimdon":d.points>=20?"Zukko":"Boshlovchi";(d.completed||[]).forEach(t=>{let f=document.getElementById(t+"-f");if(f)f.textContent="Bajarilgan ⭐"})}catch(e){}}
async function complete(task){if(!document.getElementById("consent").checked){document.getElementById(task+"-f").textContent="Natijani saqlash uchun ota-ona yoki vasiy roziligi kerak.";return}try{let r=await fetch("/api/complete",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({child_key:childKey,task,guardian_consent:true})});let d=await r.json();if(!r.ok)throw Error(d.detail||"error");document.getElementById("points").textContent=d.points;document.getElementById(task+"-f").textContent=d.already?"Bu mashq avval bajarilgan.":"Barakalla! +10 ball ⭐";}catch(e){document.getElementById(task+"-f").textContent=e.message}}
function speak(text){if("speechSynthesis"in window){speechSynthesis.cancel();let u=new SpeechSynthesisUtterance(text);u.lang=lang==="ru"?"ru-RU":"uz-UZ";speechSynthesis.speak(u)}}
async function loadStream(){try{let r=await fetch("/api/stream"),d=await r.json();let t=document.getElementById("streamText"),a=document.getElementById("streamLink");if(d.status==="live"&&d.url){t.textContent="Jonli efir boshlandi.";a.href=d.url;a.style.display="inline-flex";a.textContent="Jonli efirga ulanish"}else if(d.status==="planned"){t.textContent="Efir rejalashtirilgan: "+d.starts_at}else{t.textContent=d.status==="ended"?"Efir yakunlandi.":"Yaqin orada bo‘ladi.";a.style.display="none"}}catch(e){}}
async function loadAdmin(){let el=document.getElementById("adminData");try{let r=await fetch("/api/admin/summary");if(!r.ok){el.textContent="Admin huquqi tasdiqlanmadi.";return}let d=await r.json();el.innerHTML="<b>Foydalanuvchilar:</b> "+d.users+"<br><b>Anonim bolalar profillari:</b> "+d.child_profiles+"<br><b>Jami ball:</b> "+d.points+"<br><b>Kutilayotgan Premium so‘rovlari:</b> "+d.pending+"<hr>"+d.requests.map(x=>"<div>So‘rov #"+x.id+" — Telegram ID "+x.telegram_id+" <button class='btn' onclick='approve("+x.id+")'>Tasdiqlash</button> <button class='btn light' onclick='reject("+x.id+")'>Rad etish</button></div>").join("")}catch(e){el.textContent="Ma’lumotni yuklab bo‘lmadi."}}
async function approve(id){let r=await fetch("/api/admin/approve/"+id,{method:"POST"});if(r.ok)loadAdmin();else alert("Tasdiqlashda xatolik")}
async function reject(id){let r=await fetch("/api/admin/reject/"+id,{method:"POST"});if(r.ok)loadAdmin();else alert("Rad etishda xatolik")}
const mode=new URLSearchParams(location.search).get("mode");if(mode==="kids"||mode==="specialist"||mode==="admin")openMode(mode);loadStream();setInterval(loadStream,30000);
</script></body></html>"""
