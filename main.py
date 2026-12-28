import os
import requests
from datetime import datetime, timezone, timedelta
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, MessageHandler, CallbackQueryHandler, filters, ContextTypes

# === НАСТРОЙКИ КЛИНИКИ ===
CLINIC_NAME = "Dental Care"
CLINIC_ADDRESS = "Москва, ул. Стоматологическая, 1"
CLINIC_PHONE = "+7 (999) 123-45-67"
TIMEZONE_OFFSET = 3
DAYS_AHEAD = 14
WD_NAMES = {0:"Пн",1:"Вт",2:"Ср",3:"Чт",4:"Пт",5:"Сб",6:"Вс"}

# === ВРАЧИ ===
DOCTORS = {
    "ivanova":  {"name": "Иванова М.П.", "spec": "терапевт",  "exp": "15 лет", "days": [0,1,2,3,4],   "open": 9,  "close": 18},
    "petrov":   {"name": "Петров С.И.",  "spec": "хирург",    "exp": "20 лет", "days": [1,3,5],       "open": 10, "close": 16},
    "sidorova": {"name": "Сидорова А.В.","spec": "ортодонт",  "exp": "12 лет", "days": [0,2,4,5],     "open": 9,  "close": 20},
}

# === УСЛУГИ ===
SERVICES = {
    "consult":  {"name": "Консультация",  "duration": 30,  "price": "бесплатно",     "doctors": ["ivanova", "sidorova"]},
    "cleaning": {"name": "Чистка",        "duration": 60,  "price": "от 3000 руб",   "doctors": ["ivanova"]},
    "filling":  {"name": "Пломба",        "duration": 60,  "price": "от 2500 руб",   "doctors": ["ivanova"]},
    "implant":  {"name": "Имплант",       "duration": 120, "price": "от 50000 руб",  "doctors": ["petrov"]},
    "braces":   {"name": "Брекеты",       "duration": 90,  "price": "от 30000 руб",  "doctors": ["sidorova"]},
}

# === ТЕХНИЧЕСКИЕ НАСТРОЙКИ ===
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN")
GROQ_API_KEY = os.environ.get("GROQ_API_KEY")
GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"
MODEL = "qwen/qwen3.8-27b"
GOOGLE_SCRIPT_URL = os.environ.get("GOOGLE_SCRIPT_URL")

# === АДМИН (CRM) ===
ADMIN_BOT_TOKEN = os.environ.get("ADMIN_BOT_TOKEN")
ADMIN_CHAT_ID = os.environ.get("ADMIN_CHAT_ID")

TZ = timezone(timedelta(hours=TIMEZONE_OFFSET))
patient_data = {}


# === ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ ===
def min_from_time(h, m=0):
    return h * 60 + m

def time_from_min(total_min):
    return f"{total_min // 60:02d}:{total_min % 60:02d}"

def time_to_min(t_str):
    h, m = map(int, t_str.split(":"))
    return h * 60 + m


# === РАБОТА С GOOGLE SHEETS ===
def get_busy_slots_from_sheets(date_str, doctor_key):
    """Получить занятые слоты из Google Sheets."""
    if not GOOGLE_SCRIPT_URL:
        return []
    try:
        r = requests.post(GOOGLE_SCRIPT_URL, json={
            "action": "get_slots",
            "date": date_str,
            "doctor": DOCTORS[doctor_key]["name"]
        }, timeout=10)
        if r.status_code != 200:
            print(f"⚠️ Sheets вернул {r.status_code}")
            return []
        data = r.json().get("busy", [])
        result = []
        for s in data:
            start = time_to_min(s["start"]) if isinstance(s["start"], str) else s["start"]
            end = time_to_min(s["end"]) if isinstance(s["end"], str) else s["end"]
            result.append((start, end))
        return result
    except Exception as e:
        print(f"❌ Ошибка получения слотов: {e}")
        return []


def save_booking_to_sheets(booking: dict):
    """Сохранить заявку в Google Sheets."""
    if not GOOGLE_SCRIPT_URL:
        print("⚠️ GOOGLE_SCRIPT_URL не настроен")
        return False
    try:
        r = requests.post(GOOGLE_SCRIPT_URL, json={
            "action": "add_booking",
            "service": booking["service"],
            "doctor": booking["doctor"],
            "date": booking["date"],
            "time": booking["time"],
            "duration": booking["duration"],
            "name": booking["name"],
            "phone": booking["phone"]
        }, timeout=15)
        if r.status_code == 200:
            print("✅ Заявка записана в Google Sheets")
            return True
        else:
            print(f"❌ Sheets вернул {r.status_code}: {r.text}")
            return False
    except Exception as e:
        print(f"❌ Ошибка записи в Sheets: {e}")
        return False


# === ГЕНЕРАЦИЯ СЛОТОВ ===
def gen_slots(service_key, doctor_key, date_obj):
    doc = DOCTORS[doctor_key]
    dur = SERVICES[service_key]["duration"]
    if date_obj.weekday() not in doc["days"]:
        return []
    busy = get_busy_slots_from_sheets(date_obj.isoformat(), doctor_key)
    now = datetime.now(TZ)
    slots = []
    t = min_from_time(doc["open"])
    end = min_from_time(doc["close"])
    while t + dur <= end:
        if date_obj == now.date() and t + dur <= min_from_time(now.hour, now.minute):
            t += dur
            continue
        overlap = any(not (t + dur <= bs or t >= be) for bs, be in busy)
        if not overlap:
            slots.append(time_from_min(t))
        t += dur
    return slots


def gen_dates(service_key, doctor_key):
    doc = DOCTORS[doctor_key]
    out = []
    d = datetime.now(TZ).date()
    scanned = 0
    while len(out) < DAYS_AHEAD and scanned < 60:
        if d.weekday() in doc["days"] and gen_slots(service_key, doctor_key, d):
            out.append(d)
        d += timedelta(days=1)
        scanned += 1
    return out


# === ТЕКСТЫ ===
def services_text():
    return "📋 Услуги:\n" + "\n".join(
        f"• {s['name']} — {s['price']} ({s['duration']} мин)" for s in SERVICES.values()
    )

def doctors_text():
    lines = ["👨‍⚕️ Врачи и расписание:"]
    for k, doc in DOCTORS.items():
        days = "/".join(WD_NAMES[d] for d in doc["days"])
        lines.append(f"• {doc['name']} — {doc['spec']} ({doc['exp']})\n   🗓 {days} {doc['open']}:00-{doc['close']}:00")
    return "\n".join(lines)

SERVICES_TEXT = services_text()
DOCTORS_TEXT = doctors_text()
CONTACTS_TEXT = f"📍 {CLINIC_ADDRESS}\n📞 {CLINIC_PHONE}"

SYSTEM_PROMPT = f"""Ты — AI-ассистент стоматологической клиники "{CLINIC_NAME}".
ВАЖНО: отвечай ИСКЛЮЧИТЕЛЬНО на русском языке, без слов других языков. Исключение — термины: имплант, пломба, винир, брекет.
Услуги: {SERVICES_TEXT.replace(chr(10), ', ')}.
Врачи: {DOCTORS_TEXT.replace(chr(10), '; ')}.
Адрес: {CLINIC_ADDRESS}. Тел: {CLINIC_PHONE}.
НЕ записывай текстом и НЕ говори "перезвоним" — для записи скажи: "Нажмите 📅 Записаться, там можно выбрать услугу, врача и свободное время".
Отвечай кратко, вежливо, по делу."""


# === ОБРАБОТЧИКИ ===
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


def services_keyboard():
    rows = [[InlineKeyboardButton(f"{s['name']} ({s['duration']} мин)", callback_data=f"svc|{k}")]
            for k, s in SERVICES.items()]
    return InlineKeyboardMarkup(rows)


async def show_doctors_for_service(query, service_key):
    docs = SERVICES[service_key]["doctors"]
    rows = [[InlineKeyboardButton(f"{DOCTORS[d]['name']} — {DOCTORS[d]['spec']}", callback_data=f"doc|{service_key}|{d}")]
            for d in docs]
    await query.message.reply_text("👨‍⚕️ Выберите врача:", reply_markup=InlineKeyboardMarkup(rows))


async def show_dates(query, service_key, doctor_key):
    dates = gen_dates(service_key, doctor_key)
    if not dates:
        await query.message.reply_text("😔 У этого врача нет свободных окон. Выберите другого врача:")
        await show_doctors_for_service(query, service_key)
        return
    rows, row = [], []
    for d in dates:
        row.append(InlineKeyboardButton(f"{WD_NAMES[d.weekday()]} {d.strftime('%d.%m')}",
                                        callback_data=f"dt|{service_key}|{doctor_key}|{d.isoformat()}"))
        if len(row) == 3:
            rows.append(row); row = []
    if row:
        rows.append(row)
    await query.message.reply_text(
        f"📅 Свободные дни: {DOCTORS[doctor_key]['name']} ({SERVICES[service_key]['name']})",
        reply_markup=InlineKeyboardMarkup(rows)
    )


async def show_times(query, service_key, doctor_key, date_str):
    d = datetime.strptime(date_str, "%Y-%m-%d").date()
    slots = gen_slots(service_key, doctor_key, d)
    if not slots:
        await query.message.reply_text("😔 В этот день нет окон. Выберите другую дату:")
        await show_dates(query, service_key, doctor_key)
        return
    rows, row = [], []
    for s in slots:
        row.append(InlineKeyboardButton(s, callback_data=f"tm|{service_key}|{doctor_key}|{date_str}|{s}"))
        if len(row) == 4:
            rows.append(row); row = []
    if row:
        rows.append(row)
    await query.message.reply_text(
        f"🕐 Свободно у {DOCTORS[doctor_key]['name']} на {d.strftime('%d.%m')}:",
        reply_markup=InlineKeyboardMarkup(rows)
    )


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
        await query.message.reply_text("🦷 Выберите услугу:", reply_markup=services_keyboard())
    elif data.startswith("svc|"):
        key = data.split("|", 1)[1]
        if key not in SERVICES:
            return
        patient_data[uid].update({"service_key": key, "service": SERVICES[key]["name"], "step": "doctor"})
        if len(SERVICES[key]["doctors"]) == 1:
            doc = SERVICES[key]["doctors"][0]
            patient_data[uid].update({"doctor_key": doc, "doctor": DOCTORS[doc]["name"], "step": "date"})
            await show_dates(query, key, doc)
        else:
            await show_doctors_for_service(query, key)
    elif data.startswith("doc|"):
        _, key, doc = data.split("|", 2)
        patient_data[uid].update({"doctor_key": doc, "doctor": DOCTORS[doc]["name"], "step": "date"})
        await show_dates(query, key, doc)
    elif data.startswith("dt|"):
        _, key, doc, date_str = data.split("|", 3)
        patient_data[uid]["date"] = date_str
        patient_data[uid]["step"] = "time"
        await show_times(query, key, doc, date_str)
    elif data.startswith("tm|"):
        _, key, doc, date_str, time_str = data.split("|", 4)
        if time_str not in gen_slots(key, doc, datetime.strptime(date_str, "%Y-%m-%d").date()):
            await query.message.reply_text("⚠️ Это время только что заняли. Выберите другое:")
            await show_times(query, key, doc, date_str)
            return
        patient_data[uid]["time"] = time_str
        patient_data[uid]["step"] = "name"
        await query.message.reply_text(
            f"Отлично: {SERVICES[key]['name']} у {DOCTORS[doc]['name']} на {date_str} в {time_str}.\nКак вас зовут?"
        )


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    text = update.message.text

    if uid in patient_data:
        step = patient_data[uid].get("step")
        if step == "question":
            patient_data.pop(uid, None)
            await update.message.reply_text(await ask_groq(text))
            return
        if step in ("service", "doctor", "date", "time"):
            await update.message.reply_text(await ask_groq(text))
            return
        if step == "name":
            patient_data[uid]["name"] = text
            patient_data[uid]["step"] = "phone"
            await update.message.reply_text("Ваш телефон?")
        elif step == "phone":
            patient_data[uid]["phone"] = text
            p = patient_data.pop(uid)
            booking = {
                "service": p["service"],
                "doctor": p["doctor"],
                "date": p["date"],
                "time": p["time"],
                "duration": SERVICES[p["service_key"]]["duration"],
                "name": p["name"],
                "phone": p["phone"]
            }
            sheets_ok = save_booking_to_sheets(booking)
            await notify_admin(booking)
            dur = SERVICES[p["service_key"]]["duration"]
            await update.message.reply_text(
                f"✅ Вы записаны!\n"
                f"🦷 {p['service']} ({dur} мин)\n"
                f"👨‍⚕️ {p['doctor']}\n"
                f"📅 {p['date']} в {p['time']}\n"
                f"👤 {p['name']}\n📞 {p['phone']}\n\n"
                f"Ждём вас: {CLINIC_ADDRESS}"
            )
        return

    booking = ["запишит", "хочу запис", "запись на", "запиши меня", "забронир"]
    if any(b in text.lower() for b in booking):
        patient_data[uid] = {"step": "service"}
        await update.message.reply_text("📅 Запись. Выберите услугу:", reply_markup=services_keyboard())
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


async def notify_admin(booking: dict):
    if not ADMIN_BOT_TOKEN or not ADMIN_CHAT_ID:
        print("⚠️ Админ не настроен")
        return
    now = datetime.now(TZ).strftime("%d.%m.%Y %H:%M")
    message = (
        f"🆕 <b>НОВАЯ ЗАПИСЬ</b>\n\n"
        f"👨‍⚕️ <b>Врач:</b> {booking.get('doctor','—')}\n"
        f"🦷 <b>Услуга:</b> {booking.get('service','—')} ({booking.get('duration','?')} мин)\n"
        f"📅 <b>Дата:</b> {booking.get('date','—')} в {booking.get('time','—')}\n"
        f"👤 <b>Имя:</b> {booking.get('name','—')}\n"
        f"📞 <b>Телефон:</b> {booking.get('phone','—')}\n\n"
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
