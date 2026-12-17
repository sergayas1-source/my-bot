import os
import requests
from datetime import datetime, timezone, timedelta
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, MessageHandler, CallbackQueryHandler, filters, ContextTypes

# === НАСТРОЙКИ КЛИНИКИ (МЕНЯТЬ ПОД КЛИЕНТА) ===
CLINIC_NAME = "Dental Care"
CLINIC_ADDRESS = "Москва, ул. Стоматологическая, 1"
CLINIC_PHONE = "+7 (999) 123-45-67"
TIMEZONE_OFFSET = 3  # 3=Минск/Москва, 5=Астана, 4=Дубай

# Расписание: какие дни работаем (0=Пн ... 6=Вс) и часы
WORKING_DAYS = {0:"Пн",1:"Вт",2:"Ср",3:"Чт",4:"Пт",5:"Сб"}
OPEN_HOUR = 9
CLOSE_HOUR = 21
SLOT_STEP = 60          # шаг слота в минутах (60 = каждый час)
DAYS_AHEAD = 7          # сколько дней вперёд показывать

# Услуги: ключ -> название (ключи идут в callback_data, короче 64 байт)
SERVICES_MAP = {
    "cleaning": "Чистка",
    "consult": "Консультация",
    "filling": "Пломба",
    "implant": "Имплант",
    "whitening": "Отбеливание",
}

SERVICES_TEXT = (
    "📋 Услуги:\n"
    "• Консультация: 0 руб\n"
    "• Чистка: от 3000 руб\n"
    "• Пломба: от 2500 руб\n"
    "• Имплант: от 50000 руб\n"
    "• Отбеливание: от 15000 руб"
)
DOCTORS_TEXT = (
    "👨‍⚕️ Врачи:\n"
    "• Иванова М.П. — терапевт (15 лет)\n"
    "• Петров С.И. — хирург (20 лет)\n"
    "• Сидорова А.В. — ортодонт (12 лет)"
)
CONTACTS_TEXT = f"📍 {CLINIC_ADDRESS}\n📞 {CLINIC_PHONE}\n🕐 Пн-Сб {OPEN_HOUR}:00-{CLOSE_HOUR}:00"

# === ТЕХНИЧЕСКИЕ НАСТРОЙКИ ===
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN")
GROQ_API_KEY = os.environ.get("GROQ_API_KEY")
GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"
MODEL = "qwen/qwen3.8-27b"

SYSTEM_PROMPT = f"""Ты — AI-ассистент стоматологической клиники "{CLINIC_NAME}".
ВАЖНО: отвечай ИСКЛЮЧИТЕЛЬНО на русском языке, без слов других языков. Исключение — термины: имплант, пломба, винир.
Услуги и цены: {SERVICES_TEXT.replace(chr(10), ', ')}.
Адрес: {CLINIC_ADDRESS}. Тел: {CLINIC_PHONE}. Часы: Пн-Сб {OPEN_HOUR}:00-{CLOSE_HOUR}:00.
НЕ записывай пациентов текстом и НЕ говори "перезвоним" — для записи скажи: "Нажмите кнопку 📅 Записаться, там можно выбрать удобные дату и время".
Отвечай кратко, вежливо, по делу."""

# === НАСТРОЙКИ АДМИНА (CRM) ===
ADMIN_BOT_TOKEN = os.environ.get("ADMIN_BOT_TOKEN")
ADMIN_CHAT_ID = os.environ.get("ADMIN_CHAT_ID")

patient_data = {}
busy_slots = {}  # {"2026-12-18": ["10:00", "11:00"]} — занятые слоты (в памяти)

TZ = timezone(timedelta(hours=TIMEZONE_OFFSET))


def gen_dates():
    """Ближайшие рабочие даты, начиная с сегодня."""
    out = []
    today = datetime.now(TZ).date()
    d = today
    while len(out) < DAYS_AHEAD:
        if d.weekday() in WORKING_DAYS:
            out.append(d)
        d += timedelta(days=1)
    return out


def gen_slots(date_obj):
    """Свободные слоты для даты (исключая прошедшее время сегодня и занятые)."""
    if date_obj.weekday() not in WORKING_DAYS:
        return []
    busy = busy_slots.get(date_obj.isoformat(), [])
    now = datetime.now(TZ)
    slots = []
    t = datetime.combine(date_obj, datetime.min.time()) + timedelta(hours=OPEN_HOUR)
    end = datetime.combine(date_obj, datetime.min.time()) + timedelta(hours=CLOSE_HOUR)
    while t < end:
        label = t.strftime("%H:%M")
        if label not in busy:
            # если это сегодня — исключаем прошедшие слоты
            if date_obj == now.date() and t <= now:
                t += timedelta(minutes=SLOT_STEP)
                continue
            slots.append(label)
        t += timedelta(minutes=SLOT_STEP)
    return slots


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    patient_data.pop(update.effective_user.id, None)
    keyboard = [
        [InlineKeyboardButton("📋 Услуги", callback_data="services")],
        [InlineKeyboardButton("👨‍⚕️ Врачи", callback_data="doctors")],
        [InlineKeyboardButton("📅 Записаться", callback_data="book_start")],
        [InlineKeyboardButton("📍 Контакты", callback_data="contacts")],
        [InlineKeyboardButton("❓ Вопрос AI", callback_data="ask")],
    ]
    await update.message.reply_text(
        f"Здравствуйте! 👋 Я AI-ассистент клиники {CLINIC_NAME}. Чем помочь?",
        reply_markup=InlineKeyboardMarkup(keyboard)
    )


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    patient_data.pop(update.effective_user.id, None)
    await update.message.reply_text("❌ Отменено. Начать заново: /start")


async def show_services(query):
    rows, row = [], []
    for key, name in SERVICES_MAP.items():
        row.append(InlineKeyboardButton(name, callback_data=f"svc|{key}"))
        if len(row) == 2:
            rows.append(row); row = []
    if row:
        rows.append(row)
    await query.message.reply_text("🦷 Выберите услугу:", reply_markup=InlineKeyboardMarkup(rows))


async def show_dates(query):
    rows, row = [], []
    for d in gen_dates():
        wd = WORKING_DAYS.get(d.weekday(), "")
        row.append(InlineKeyboardButton(f"{wd} {d.strftime('%d.%m')}", callback_data=f"dt|{d.isoformat()}"))
        if len(row) == 3:
            rows.append(row); row = []
    if row:
        rows.append(row)
    await query.message.reply_text("📅 Выберите дату:", reply_markup=InlineKeyboardMarkup(rows))


async def show_times(query, date_str):
    d = datetime.strptime(date_str, "%Y-%m-%d").date()
    slots = gen_slots(d)
    if not slots:
        await query.message.reply_text("😔 В этот день нет свободных окон. Выберите другую дату:")
        await show_dates(query)
        return
    rows, row = [], []
    for s in slots:
        row.append(InlineKeyboardButton(s, callback_data=f"tm|{date_str}|{s}"))
        if len(row) == 3:
            rows.append(row); row = []
    if row:
        rows.append(row)
    await query.message.reply_text(f"🕐 Свободное время на {d.strftime('%d.%m')}:", reply_markup=InlineKeyboardMarkup(rows))


async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    uid = update.effective_user.id
    data = query.data

    if data == "services":
        await query.message.reply_text(SERVICES_TEXT)
    elif data == "doctors":
        await query.message.reply_text(DOCTORS_TEXT)
    elif data == "contacts":
        await query.message.reply_text(CONTACTS_TEXT)
    elif data == "ask":
        patient_data[uid] = {"step": "question"}
        await query.message.reply_text("❓ Задайте вопрос AI:")
    elif data == "book_start":
        patient_data[uid] = {"step": "service"}
        await show_services(query)
    elif data.startswith("svc|"):
        key = data.split("|", 1)[1]
        patient_data[uid]["service"] = SERVICES_MAP.get(key, key)
        patient_data[uid]["step"] = "date"
        await show_dates(query)
    elif data.startswith("dt|"):
        date_str = data.split("|", 1)[1]
        patient_data[uid]["date"] = date_str
        patient_data[uid]["step"] = "time"
        await show_times(query, date_str)
    elif data.startswith("tm|"):
        _, date_str, time_str = data.split("|", 2)
        busy = busy_slots.get(date_str, [])
        if time_str in busy:
            await query.message.reply_text("⚠️ Это время только что заняли. Выберите другое:")
            await show_times(query, date_str)
            return
        patient_data[uid]["time"] = time_str
        patient_data[uid]["step"] = "name"
        await query.message.reply_text(f"Отлично, {date_str} в {time_str}. Как вас зовут?")


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    text = update.message.text

    if uid in patient_data:
        step = patient_data[uid].get("step")

        if step == "question":
            patient_data.pop(uid, None)
            await update.message.reply_text(await ask_groq(text))
            return

        if step in ("service", "date", "time"):
            # в процессе выбора кнопок — любой текст = вопрос к AI, шаг не трогаем
            await update.message.reply_text(await ask_groq(text))
            return

        if step == "name":
            patient_data[uid]["name"] = text
            patient_data[uid]["step"] = "phone"
            await update.message.reply_text("Ваш телефон?")
        elif step == "phone":
            patient_data[uid]["phone"] = text
            p = patient_data.pop(uid)
            busy_slots.setdefault(p["date"], []).append(p["time"])
            await notify_admin(p)
            await update.message.reply_text(
                f"✅ Вы записаны!\n🦷 {p['service']}\n📅 {p['date']} в {p['time']}\n👤 {p['name']}\n\nЖдём вас!"
            )
        return

    # нет активной записи: распознаём фразу записи текстом
    booking = ["запишит", "хочу запис", "запись на", "запиши меня", "забронир"]
    if any(b in text.lower() for b in booking):
        patient_data[uid] = {"step": "service"}
        await update.message.reply_text("📅 Запись. Выберите услугу:")
        rows, row = [], []
        for key, name in SERVICES_MAP.items():
            row.append(InlineKeyboardButton(name, callback_data=f"svc|{key}"))
            if len(row) == 2:
                rows.append(row); row = []
        if row:
            rows.append(row)
        await update.message.reply_text("🦷 Выберите услугу:", reply_markup=InlineKeyboardMarkup(rows))
        return

    await update.message.reply_text(await ask_groq(text))


async def ask_groq(user_message: str) -> str:
    headers = {"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"}
    data = {"model": MODEL, "messages": [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_message}]}
    try:
        r = requests.post(GROQ_API_URL, headers=headers, json=data, timeout=30)
        return r.json()["choices"][0]["message"]["content"]
    except Exception as e:
        print(f"Ошибка Groq: {e}")
        return f"Извините, временный сбой AI. Позвоните: {CLINIC_PHONE}"


async def notify_admin(data: dict):
    if not ADMIN_BOT_TOKEN or not ADMIN_CHAT_ID:
        print("⚠️ Админ не настроен")
        return
    now = datetime.now(TZ).strftime("%d.%m.%Y %H:%M")
    message = (
        f"🆕 <b>НОВАЯ ЗАПИСЬ</b>\n\n"
        f"👤 <b>Имя:</b> {data.get('name','—')}\n"
        f"📞 <b>Телефон:</b> {data.get('phone','—')}\n"
        f"📅 <b>Дата:</b> {data.get('date','—')} в {data.get('time','—')}\n"
        f"🦷 <b>Услуга:</b> {data.get('service','—')}\n\n"
        f"⏰ <b>Получено:</b> {now}\n🤖 <b>Бот:</b> {CLINIC_NAME}"
    )
    try:
        url = f"https://api.telegram.org/bot{ADMIN_BOT_TOKEN}/sendMessage"
        r = requests.post(url, json={"chat_id": ADMIN_CHAT_ID, "text": message, "parse_mode": "HTML"}, timeout=10)
        print("✅ Уведомление отправлено" if r.status_code == 200 else f"❌ {r.status_code} {r.text}")
    except Exception as e:
        print(f"❌ Ошибка админу: {e}")


def main():
    app = Application.builder().token(TELEGRAM_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("cancel", cancel))
    app.add_handler(CallbackQueryHandler(button_handler))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    print("Бот запущен...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
