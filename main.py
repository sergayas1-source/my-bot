import os, re, asyncio, sqlite3
from datetime import datetime, timedelta
from aiogram import Bot, Dispatcher, F
from aiogram.types import Message
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from aiohttp import web

TOKEN = os.environ.get("BOT_TOKEN", "")
PORT = int(os.environ.get("PORT", 8080))
bot = Bot(token=TOKEN)
dp = Dispatcher()
sched = AsyncIOScheduler(timezone="Europe/Minsk")

def db():
    c = sqlite3.connect("bot.db")
    c.execute("CREATE TABLE IF NOT EXISTS clients(name TEXT, phone TEXT, task TEXT)")
    c.commit(); return c

async def fire(uid, text):
    await bot.send_message(uid, f"⏰ Напоминание: {text}")

@dp.message(F.text == "/start")
async def start(m: Message):
    await m.answer("Привет! 👋 Ассистент без лимитов.\n\n⏰ напомни через 30 минут X\n👤 добавь клиента Иван +375290000000 задача\n📋 клиенты")

@dp.message(F.text.contains("напомни"))
async def remind(m: Message):
    t = m.text.lower()
    n = re.search(r"через\s+(\d+)\s*(минут|час)", t)
    if not n:
        await m.answer("Пример: напомни через 30 минут позвонить"); return
    mins = int(n.group(1)) * (60 if n.group(2) == "час" else 1)
    body = m.text.split("минут")[-1].split("час")[-1].strip() or "дело"
    sched.add_job(fire, "date", run_date=datetime.now()+timedelta(minutes=mins), args=[m.from_user.id, body], replace_existing=True)
    await m.answer(f"⏰ Ок, напомню через {mins} мин: {body}")

@dp.message(F.text.contains("добавь клиента"))
async def add(m: Message):
    p = m.text.lower().replace("добавь клиента", "").strip().split()
    if len(p) < 2:
        await m.answer("Формат: добавь клиента Иван +375290000000 задача"); return
    c = db(); c.execute("INSERT INTO clients VALUES(?,?,?)", (p[0], p[1], " ".join(p[2:]))); c.close()
    await m.answer(f"👤 {p[0]} добавлен!")

@dp.message(F.text == "клиенты")
async def show(m: Message):
    rows = db().execute("SELECT * FROM clients").fetchall()
    await m.answer("📋 Клиенты:\n" + ("\n".join(f"• {r[0]} | {r[1]} | {r[2]}" for r in rows) if rows else "пусто"))

@dp.message()
async def other(m: Message):
    await m.answer("Не понял. /start")

async def health(_):
    return web.Response(text="ok")

async def main():
    app = web.Application(); app.router.add_get("/", health)
    runner = web.AppRunner(app); await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", PORT).start()
    sched.start(); await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
