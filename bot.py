import asyncio
import logging
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage

from config import BOT_TOKEN
from database import init_db, save_user_profile, get_user_profile, save_workout, save_meal
from database import get_today_stats, get_workout_streak, save_chat_history, get_workout_count
from database import get_total_calories, get_meal_count
from keyboards import get_goal_keyboard, get_level_keyboard, get_main_menu_keyboard, get_food_confirm_keyboard
from openai_utils import get_training_plan, get_motivation, analyze_food_with_openai, get_nutrition_advice
from achievements import check_and_unlock_achievements, format_achievements_message, get_user_level

# Настройка логирования (чтобы видеть ошибки)
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Инициализация бота
bot = Bot(token=BOT_TOKEN)
storage = MemoryStorage()
dp = Dispatcher(storage=storage)

# Состояния для FSM (Finite State Machine)
class ProfileStates(StatesGroup):
    waiting_for_goal = State()
    waiting_for_level = State()

class FoodStates(StatesGroup):
    waiting_for_food_name = State()

# ==================== КОМАНДА /start ====================

@dp.message(Command("start"))
async def cmd_start(message: types.Message, state: FSMContext):
    user_id = message.from_user.id
    user_name = message.from_user.first_name
    
    save_chat_history(user_id, "user", "/start")
    
    profile = get_user_profile(user_id)
    
    welcome_text = f"""
💪 *Привет, {user_name}!* 

Я твой персональный AI-тренер на базе ChatGPT.

Что я умею:
✅ Составлять план тренировок под твои цели
✅ Анализировать питание (напиши название блюда)
✅ Считать калории через AI
✅ Давать мотивацию и советы
✅ Отслеживать прогресс и выдавать достижения

Давай настроим твой профиль!
"""
    
    await message.answer(welcome_text, parse_mode="Markdown")
    
    if not profile:
        await message.answer(
            "🎯 *Выбери свою цель:*", 
            reply_markup=get_goal_keyboard(),
            parse_mode="Markdown"
        )
        await state.set_state(ProfileStates.waiting_for_goal)
    else:
        await message.answer(
            "Рад снова тебя видеть! 🎉\nВот главное меню:",
            reply_markup=get_main_menu_keyboard()
        )

# ==================== ВЫБОР ЦЕЛИ ====================

@dp.callback_query(ProfileStates.waiting_for_goal, F.data.startswith("goal_"))
async def process_goal(callback: types.CallbackQuery, state: FSMContext):
    goal = callback.data.replace("goal_", "")
    await state.update_data(goal=goal)
    
    save_chat_history(callback.from_user.id, "system", f"Цель выбрана: {goal}")
    
    await callback.message.edit_text(
        "🏋️ *Теперь выбери свой уровень подготовки:*",
        reply_markup=get_level_keyboard(),
        parse_mode="Markdown"
    )
    await state.set_state(ProfileStates.waiting_for_level)
    await callback.answer()

# ==================== ВЫБОР УРОВНЯ ====================

@dp.callback_query(ProfileStates.waiting_for_level, F.data.startswith("level_"))
async def process_level(callback: types.CallbackQuery, state: FSMContext):
    level = callback.data.replace("level_", "")
    user_data = await state.get_data()
    goal = user_data.get("goal")
    
    user_id = callback.from_user.id
    
    # Сохраняем профиль
    save_user_profile(user_id, goal, level)
    save_chat_history(user_id, "system", f"Уровень: {level}")
    
    await callback.message.edit_text(
        "🔄 *Составляю твой персональный план тренировок...*\nЭто займёт несколько секунд...",
        parse_mode="Markdown"
    )
    
    # Генерируем план через ChatGPT
    plan = await get_training_plan(goal, level, user_id)
    
    await callback.message.answer(
        f"📋 *Твой план тренировок:*\n\n{plan}",
        parse_mode="Markdown",
        reply_markup=get_main_menu_keyboard()
    )
    
    # Отправляем мотивацию
    motivation = await get_motivation(user_id)
    await callback.message.answer(
        f"💪 {motivation}",
        parse_mode="Markdown"
    )
    
    await state.clear()
    await callback.answer()

# ==================== ГЛАВНОЕ МЕНЮ ====================

@dp.callback_query(F.data == "my_plan")
async def show_plan(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    profile = get_user_profile(user_id)
    
    if not profile:
        await callback.message.answer("Сначала настрой профиль через /start")
        await callback.answer()
        return
    
    await callback.message.answer("🔄 *Генерирую твой план...*", parse_mode="Markdown")
    
    plan = await get_training_plan(profile["goal"], profile["level"], user_id)
    await callback.message.answer(
        f"📋 *Твой план тренировок:*\n\n{plan}",
        parse_mode="Markdown"
    )
    await callback.answer()

# ==================== АНАЛИЗ ЕДЫ ====================

@dp.callback_query(F.data == "analyze_food")
async def start_food_analysis(callback: types.CallbackQuery, state: FSMContext):
    await callback.message.answer(
        "🍔 *Анализ питания через ChatGPT*\n\n"
        "Напиши **название блюда или продукта** на русском или английском.\n"
        "Например: *овсянка с бананом*, *гречка с курицей*, *цезарь с креветками*\n\n"
        "Я определю калории и БЖУ!",
        parse_mode="Markdown"
    )
    await state.set_state(FoodStates.waiting_for_food_name)
    await callback.answer()

@dp.message(FoodStates.waiting_for_food_name, F.text)
async def process_food_name(message: types.Message, state: FSMContext):
    user_id = message.from_user.id
    food_query = message.text.strip()
    
    await message.answer("🔍 *Анализирую блюдо через AI...*", parse_mode="Markdown")
    
    # Анализируем через ChatGPT
    result = await analyze_food_with_openai(food_query)
    
    if result["success"]:
        # Сохраняем результат
        await state.update_data(food_result=result)
        
        analysis_text = f"""
🍽 *Анализ:* {result['name']}

📊 *Пищевая ценность (порция ~300г):*
🔥 *Калории:* {result['calories']} ккал
🥩 *Белки:* {result['protein']} г
🧈 *Жиры:* {result['fat']} г
🍚 *Углеводы:* {result['carbs']} г

*Добавить в дневник питания?*
"""
        await message.answer(
            analysis_text,
            parse_mode="Markdown",
            reply_markup=get_food_confirm_keyboard(
                result['name'], 
                result['calories'],
                result['protein'],
                result['fat'],
                result['carbs']
            )
        )
    else:
        await message.answer(
            f"❌ {result['error']}\n\n"
            "Попробуй написать по-другому или укажи конкретные ингредиенты.\n"
            "Например: *куриная грудка с гречкой и огурцом*"
        )

@dp.callback_query(F.data.startswith("food_confirm_"))
async def confirm_food(callback: types.CallbackQuery, state: FSMContext):
    user_id = callback.from_user.id
    
    # Парсим callback_data
    parts = callback.data.split("_")
    # Формат: food_confirm_название_калории_белки_жиры_углеводы
    
    if len(parts) >= 6:
        # Собираем название (всё между food_confirm и последними 4 числами)
        name_parts = parts[2:-4]
        food_name = " ".join(name_parts).replace("_", " ")
        calories = int(parts[-4])
        protein = float(parts[-3])
        fat = float(parts[-2])
        carbs = float(parts[-1])
    else:
        # Если не распарсилось, берём из state
        data = await state.get_data()
        food_result = data.get("food_result", {})
        food_name = food_result.get("name", "блюдо")
        calories = food_result.get("calories", 0)
        protein = food_result.get("protein", 0)
        fat = food_result.get("fat", 0)
        carbs = food_result.get("carbs", 0)
    
    # Сохраняем в базу
    save_meal(user_id, food_name, calories, protein, fat, carbs)
    
    # Получаем совет по питанию
    advice = await get_nutrition_advice(food_name, calories, protein, fat, carbs)
    
    # Проверяем достижения
    new_achievements = await check_and_unlock_achievements(user_id, bot)
    
    response = f"✅ *Добавлено:* {food_name} — {calories} ккал\n\n"
    response += f"💡 *Совет:* {advice}\n\n"
    
    if new_achievements:
        from config import ACHIEVEMENTS
        response += "🎉 *Новые достижения!* 🎉\n"
        for ach in new_achievements:
            response += f"🏅 {ACHIEVEMENTS[ach]['name']} — {ACHIEVEMENTS[ach]['description']}\n"
    
    await callback.message.edit_text(response, parse_mode="Markdown")
    await callback.answer()
    
    await callback.message.answer(
        "Что дальше?",
        reply_markup=get_main_menu_keyboard()
    )
    
    await state.clear()

@dp.callback_query(F.data == "food_cancel")
async def cancel_food(callback: types.CallbackQuery, state: FSMContext):
    await callback.message.edit_text("❌ Добавление отменено.")
    await callback.message.answer(
        "Главное меню:",
        reply_markup=get_main_menu_keyboard()
    )
    await state.clear()
    await callback.answer()

# ==================== ПРОГРЕСС ====================

@dp.callback_query(F.data == "progress")
async def show_progress(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    
    stats = get_today_stats(user_id)
    streak = get_workout_streak(user_id)
    level_info = get_user_level(user_id)
    workout_total = get_workout_count(user_id)
    meal_total = get_meal_count(user_id)
    total_calories = get_total_calories(user_id)
    
    progress_text = f"""
📊 *Ваш прогресс*

━━━━━━━━━━━━━━━━━
*За сегодня:*
🍔 Потреблено: {stats['food_calories']} ккал
🏃‍♂️ Сожжено: {stats['burned_calories']} ккал
⚖️ Баланс: {stats['net_calories']} ккал

━━━━━━━━━━━━━━━━━
*Общая статистика:*
🏋️ Всего тренировок: {workout_total}
🍽 Проанализировано блюд: {meal_total}
📊 Всего калорий отслежено: {total_calories} ккал

━━━━━━━━━━━━━━━━━
*Достижения:*
🔥 Серия тренировок: {streak} дней
🏆 Уровень: {level_info['level_name']}
⭐ Очков: {level_info['points']}

💡 *Совет дня:* Старайся выпивать 2 литра воды в день!
"""
    
    await callback.message.answer(progress_text, parse_mode="Markdown")
    await callback.answer()

# ==================== ДОСТИЖЕНИЯ ====================

@dp.callback_query(F.data == "achievements")
async def show_achievements(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    message_text = format_achievements_message(user_id)
    await callback.message.answer(message_text, parse_mode="Markdown")
    await callback.answer()

# ==================== МОТИВАЦИЯ ====================

@dp.callback_query(F.data == "motivate")
async def send_motivation(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    motivation = await get_motivation(user_id)
    await callback.message.answer(f"💪 {motivation}", parse_mode="Markdown")
    await callback.answer()

# ==================== ПОМОЩЬ ====================

@dp.callback_query(F.data == "help")
async def show_help(callback: types.CallbackQuery):
    help_text = """
❓ *Помощь по командам*

📋 *Мой план* — посмотреть персональный план тренировок
🍔 *Анализ еды* — напиши название блюда, я определю калории
📊 *Прогресс* — твоя статистика за сегодня и общая
🏆 *Достижения* — какие награды ты получил
💪 *Мотивация* — получить вдохновляющую фразу

*Как анализировать еду:*
1. Нажми "Анализ еды"
2. Напиши название блюда (например, "овсянка с яблоком и медом")
3. ChatGPT определит калории и БЖУ
4. Подтверди добавление в дневник

*Совет:* Чем подробнее опишешь блюдо, тем точнее будет анализ!
"""
    await callback.message.answer(help_text, parse_mode="Markdown")
    await callback.answer()

# ==================== ЗАПУСК БОТА ====================

async def main():
    """Запуск бота"""
    # Создаём базу данных
    init_db()
    logger.info("База данных готова")
    
    # Запускаем бота
    logger.info("Бот запущен! Нажми Ctrl+C для остановки")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
