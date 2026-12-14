import os
import requests
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, MessageHandler, CallbackQueryHandler, filters, ContextTypes

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN")
GROQ_API_KEY = os.environ.get("GROQ_API_KEY")

GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"
MODEL = "llama-3.3-70b-versatile"

SYSTEM_PROMPT = """Ты — AI-ассистент стоматологической клиники "Dental Care".
Услуги: Консультация бесплатно, Чистка от 3000, Имплант от 50000.
Адрес: Москва, ул. Стоматологическая, 1. Тел: +79991234567.
При записи спрашивай: имя, телефон, дату, услугу. В конце скажи: "Перезвоним в течение 15 минут."
Отвечай кратко и по делу на русском языке."""

patient_data = {}

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    keyboard = [
        [InlineKeyboardButton("📋 Услуги", callback_data="services")],
        [InlineKeyboardButton("👨‍⚕️ Врачи", callback_data="doctors")],
        [InlineKeyboardButton("📅 Записаться", callback_data="appointment")],
        [InlineKeyboardButton("📍 Контакты", callback_data="contacts")],
        [InlineKeyboardButton("❓ Вопрос AI", callback_data="ask")],
    ]
    await update.message.reply_text(
        "Здравствуйте! 👋 Я AI-ассистент клиники Dental Care. Чем помочь?",
        reply_markup=InlineKeyboardMarkup(keyboard)
    )

async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if query.data == "services":
        await query.message.reply_text("📋 Услуги:\n• Консультация: 0 руб\n• Чистка: от 3000 руб\n• Пломба: от 2500 руб\n• Имплант: от 50000 руб\n• Отбеливание: от 15000 руб")
    elif query.data == "doctors":
        await query.message.reply_text("👨‍⚕️ Врачи:\n• Иванова М.П. — терапевт (15 лет)\n• Петров С.И. — хирург (20 лет)\n• Сидорова А.В. — ортодонт (12 лет)")
    elif query.data == "appointment":
        patient_data[update.effective_user.id] = {"step": "name"}
        await query.message.reply_text("📅 Запись на приём. Ваше имя?")
    elif query.data == "contacts":
        await query.message.reply_text("📍 Москва, ул. Стоматологическая, 1\n📞 +7 (999) 123-45-67\n🕐 Пн-Сб 9:00-21:00, Вс 10:00-18:00")
    elif query.data == "ask":
        patient_data[update.effective_user.id] = {"step": "question"}
        await query.message.reply_text("❓ Задайте вопрос AI:")

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    text = update.message.text
    if user_id in patient_data:
        step = patient_data[user_id].get("step")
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
            print(f"НОВАЯ ЗАПИСЬ: {patient_data[user_id]}")
            del patient_data[user_id]
            await update.message.reply_text("✅ Спасибо! Перезвоним в течение 15 минут для подтверждения.")
        elif step == "question":
            del patient_data[user_id]
            response = await ask_groq(text)
            await update.message.reply_text(response)
        return
    response = await ask_groq(text)
    await update.message.reply_text(response)

async def ask_groq(user_message: str) -> str:
    headers = {"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"}
    data = {"model": MODEL, "messages": [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": user_message}]}
    try:
        response = requests.post(GROQ_API_URL, headers=headers, json=data, timeout=30)
        return response.json()["choices"][0]["message"]["content"]
    except Exception as e:
        print(f"Ошибка Groq: {e}")
        return "Извините, временный сбой AI. Позвоните: +7 (999) 123-45-67"

def main():
    app = Application.builder().token(TELEGRAM_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CallbackQueryHandler(button_handler))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    print("Бот запущен...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    main()
