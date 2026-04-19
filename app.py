import asyncio
import os
from threading import Thread
from flask import Flask
from aiogram import Bot, Dispatcher
from dotenv import load_dotenv

# Загружаем переменные
load_dotenv()
BOT_TOKEN = os.getenv("BOT_TOKEN")

# Создаём Flask приложение для здоровья сервера
app = Flask(__name__)

@app.route('/')
@app.route('/health')
def health():
    return "Bot is running!", 200

# Функция запуска бота
def run_bot():
    asyncio.run(main())

async def main():
    from bot import dp, bot, main as bot_main
    await bot_main()

# Запускаем бота в отдельном потоке
if __name__ == "__main__":
    # Запускаем бота в фоне
    bot_thread = Thread(target=run_bot)
    bot_thread.start()
    
    # Запускаем Flask сервер
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)