import os
import requests
from datetime import datetime, timezone, timedelta
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, MessageHandler, CallbackQueryHandler, filters, ContextTypes

# === НАСТРОЙКИ КЛИНИКИ (МЕНЯТЬ ПОД КЛИЕНТА) ===
CLINIC_NAME = "Dental Care"
CLINIC_ADDRESS = "Москва, ул. Стоматологическая, 1"
CLINIC_PHONE = "+7 (999) 123-45-67"
CLINIC_HOURS = "Пн-Сб 9:00-21:00, Вс 10:00-18:00"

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

CONTACTS_TEXT = f"📍 {CLINIC_ADDRESS}\n📞 {CLINIC_PHONE}\n🕐 {CLINIC_HOURS}"

# === ТЕХНИЧЕСКИЕ НАСТРОЙКИ ===
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN")
GROQ_API_KEY = os.environ.get("GROQ_API_KEY")
GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"
MODEL = "qwen/qwen3.8-27b"

SYSTEM_PROMPT = f"""Ты — AI-ассистент стоматологической клиники "{CLINIC_NAME}".
ВАЖНО: отвечай ИСКЛЮЧИТЕЛЬНО на русском языке. Запрещено использовать слова и буквы других языков (французский, английский, китайский). Исключение — термины: имплант, пломба, винир.
Услуги: Консультация бесплатно, Чистка от 3000, Имплант от 50000.
Адрес: {CLINIC_ADDRESS}. Тел: {CLINIC_PHONE}.
При записи спрашивай по одному полю: имя, телефон, дату, услугу.
После сбора данных скажи: "Перезвоним в течение 15 минут."
Отвечай кратко, вежливо, по делу. Никогда не смешивай языки."""

# === НАСТРОЙКИ АДМИНА (CRM) ===
ADMIN_BOT_TOKEN = os.environ.get("ADMIN_BOT_TOKEN")
ADMIN_CHAT_ID = os.environ.get("ADMIN_CHAT_ID")

patient_data = {}


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    patient_data.pop(update.effective_user.id, None)
    keyboard = [
        [InlineKeyboardButton("📋 Услуги", callback_data="services")],
        [InlineKeyboardButton("👨‍⚕️ Врачи", callback_data="doctors")],
        [InlineKeyboardButton("📅 Записаться", callback_data="appointment")],
        [InlineKeyboardButton("📍 Контакты", callback_data="contacts")],
        [InlineKeyboardButton("❓ Вопрос AI", callback_data="ask")],
    ]
    await update.message.reply_text(
        f"Здравствуйте! 👋 Я AI-ассистент клиники {CLINIC_NAME}. Чем помочь?",
        reply_markup=InlineKeyboardMarkup(keyboard)
    )


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    patient_data.pop(update.effective_user.id, None)
    await update.message.reply_text("❌ Запись отменена. Начать заново: /start")


async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if query.data == "services":
        await query.message.reply_text(SERVICES_TEXT)
    elif query.data == "doctors":
        await query.message.reply_text(DOCTORS_TEXT)
    elif query.data == "appointment":
        patient_data[update.effective_user.id] = {"step": "name"}
        await query.message.reply_text("📅 Запись на приём. Ваше имя? (отмена — /cancel)")
    elif query.data == "contacts":
        await query.message.reply_text(CONTACTS_TEXT)
    elif query.data == "ask":
        patient_data[update.effective_user.id] = {"step": "question"}
        await query.message.reply_text("❓ Задайте вопрос AI:")


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    text = update.message.text.lower().strip()

    # Если в режиме "вопрос AI" — отвечаем и выходим
    if user_id in patient_data and patient_data[user_id].get("step") == "question":
        patient_data.pop(user_id, None)
        await update.message.reply_text(await ask_groq(text))
        return

    # Если в процессе пошаговой записи — продолжаем
    if user_id in patient_data:
        step = patient_data[user_id].get("step")

        # Вопрос со знаком "?" — отвечаем через AI, не сдвигая шаг
        if "?" in text:
            await update.message.reply_text(await ask_groq(text))
            return

        if step == "name":
            patient_data[user_id]["name"] = text
            patient_data[user_id]["step"] = "phone"
            await update.message.reply_text("Ваш телефон?")
        elif step == "phone":
            patient_data[user_id]["phone"] = text
            patient_data[user_id]["step"] = "datetime"
            await update.message.reply_text("Удобная дата и время?")
        elif step == "datetime":
            patient_data[user_id]["datetime"] = text
            patient_data[user_id]["step"] = "service"
            await update.message.reply_text("Какая услуга вас интересует?")
        elif step == "service":
            patient_data[user_id]["service"] = text
            await notify_admin(patient_data[user_id])
            print(f"НОВАЯ ЗАПИСЬ: {patient_data[user_id]}")
            patient_data.pop(user_id, None)
            await update.message.reply_text("✅ Спасибо! Перезвоним в течение 15 минут для подтверждения.")
        return

    # Свободный текст: проверяем, хочет ли пользователь записаться
    booking_phrases = ["запишит", "хочу запис", "запись на", "запиши меня", "забронируй", "хочу прий"]
    if any(phrase in text for phrase in booking_phrases):
        patient_data[user_id] = {"step": "name"}
        await update.message.reply_text("📅 Отлично! Как вас зовут?")
        return

    # Обычный вопрос к AI
    await update.message.reply_text(await ask_groq(text))


async def ask_groq(user_message: str) -> str:
    headers = {"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"}
    data = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_message}
        ]
    }
    try:
        response = requests.post(GROQ_API_URL, headers=headers, json=data, timeout=30)
        return response.json()["choices"][0]["message"]["content"]
    except Exception as e:
        print(f"Ошибка Groq: {e}")
        return f"Извините, временный сбой AI. Позвоните: {CLINIC_PHONE}"


async def notify_admin(data: dict):
    if not ADMIN_BOT_TOKEN or not ADMIN_CHAT_ID:
        print("⚠️ Админ не настроен (ADMIN_BOT_TOKEN или ADMIN_CHAT_ID)")
        return
    now = datetime.now(timezone(timedelta(hours=3))).strftime("%d.%m.%Y %H:%M")
    message = (
        f"🆕 <b>НОВАЯ ЗАЯВКА</b>\n\n"
        f"👤 <b>Имя:</b> {data.get('name', '—')}\n"
        f"📞 <b>Телефон:</b> {data.get('phone', '—')}\n"
        f"📅 <b>Дата:</b> {data.get('datetime', '—')}\n"
        f"🦷 <b>Услуга:</b> {data.get('service', '—')}\n\n"
        f"⏰ <b>Получено:</b> {now}\n"
        f"🤖 <b>Бот:</b> {CLINIC_NAME}"
    )
    try:
        url = f"https://api.telegram.org/bot{ADMIN_BOT_TOKEN}/sendMessage"
        payload = {"chat_id": ADMIN_CHAT_ID, "text": message, "parse_mode": "HTML"}
        r = requests.post(url, json=payload, timeout=10)
        print("✅ Уведомление админу отправлено" if r.status_code == 200 else f"❌ Ошибка админу: {r.status_code} {r.text}")
    except Exception as e:
        print(f"❌ Ошибка отправки админу: {e}")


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
