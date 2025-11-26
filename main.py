import asyncio
import logging
import os
import gspread
from dotenv import load_dotenv

from aiogram import Bot, Dispatcher, F
from aiogram.types import (
    Message, CallbackQuery,
    InlineKeyboardMarkup, InlineKeyboardButton,
    ReplyKeyboardMarkup
)
from aiogram.enums import ParseMode
from aiogram.filters import Command
from aiogram.fsm.storage.memory import MemoryStorage


# ---------------- ENV ----------------
load_dotenv()
TOKEN = os.getenv("TOKEN")
SHEET_ID = os.getenv("SHEET_ID")
SERVICE_FILE = "credentials.json"
ADMIN_ID = os.getenv("ADMIN_ID")

bot = Bot(TOKEN)
dp = Dispatcher(storage=MemoryStorage())

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


# ---------------- Google Sheets ----------------
gc = gspread.service_account(filename=SERVICE_FILE)
sheet = gc.open_by_key(SHEET_ID).sheet1


# ---------------- State ----------------
user_state = {}   # обычная регистрация
admin_state = {}  # поиск / удаление / рассылка


# ---------------- Admin Keyboard ----------------
admin_kb = ReplyKeyboardMarkup(
    keyboard=[
        [
            {"text": "📋 Список пользователей"},
            {"text": "🔍 Найти пользователя"},
        ],
        [
            {"text": "❌ Удалить пользователя"},
            {"text": "📝 Установить текст рассылки"},
        ],
        [
            {"text": "📨 Отправить рассылку"}
        ]
    ],
    resize_keyboard=True
)


# ---------------- Helpers ----------------
def enforce_admin(uid):
    return str(uid) == str(ADMIN_ID)


def get_all():
    try:
        return sheet.get_all_records()
    except:
        return []


def find_row(user_id):
    users = get_all()
    for i, r in enumerate(users, start=2):
        if str(r.get("user_id")) == str(user_id):
            return i
    return None


# ---------------- /start ----------------
@dp.message(Command("start"))
async def cmd_start(message: Message):

    uid = message.from_user.id
    full_name = message.from_user.full_name

    if enforce_admin(uid):
        await message.answer("👑 Админ‑панель:", reply_markup=admin_kb)
        return

    row = find_row(uid)
    if row:
        await message.answer("Вы уже зарегистрированы!")
        return

    # создаём строку
    sheet.append_row([uid, full_name, "", "", "", "", "", "", ""])

    user_state[uid] = "name"

    await message.answer("Введите ваше *Имя*:", parse_mode="Markdown")


# ---------------- REGISTRATION HANDLER ----------------
@dp.message()
async def reg_handler(message: Message):

    uid = message.from_user.id
    text = message.text

    # ------- ADMIN COMMANDS -------
    if enforce_admin(uid):

        # поиск
        if text == "🔍 Найти пользователя":
            admin_state[uid] = "search"
            await message.answer("Введите имя, фамилию или ID:")
            return

        # список
        if text == "📋 Список пользователей":
            users = get_all()
            msg = "📋 Список пользователей:\n\n"
            for r in users:
                msg += f"{r['user_id']} — {r.get('name','')} {r.get('surname','')} — {r.get('subject','')}\n"
            await message.answer(msg or "Пусто")
            return

        # удаление
        if text == "❌ Удалить пользователя":
            admin_state[uid] = "delete"
            await message.answer("Введите ID пользователя которого хотите удалить:")
            return

        # установить текст рассылки
        if text == "📝 Установить текст рассылки":
            admin_state[uid] = "set_broadcast"
            await message.answer("Введите текст рассылки (запишу в колонку text):")
            return

        # отправить рассылку
        if text == "📨 Отправить рассылку":
            users = get_all()
            sent = 0
            for r in users:
                msg = r.get("text")
                uid2 = r.get("user_id")
                if msg:
                    try:
                        await bot.send_message(uid2, msg)
                        sent += 1
                    except:
                        pass

            await message.answer(f"Рассылка завершена.\nОтправлено: {sent}")
            return

        # --- PROCESS ADMIN STATES ---
        if admin_state.get(uid) == "search":

            query = text.strip().lower()
            users = get_all()

            found = []
            for r in users:
                if (
                        query == str(r.get("user_id")) or
                        query in str(r.get("name", "")).lower() or
                        query in str(r.get("surname", "")).lower()
                ):
                    found.append(r)

            if not found:
                await message.answer("❗ Ничего не найдено. Попробуйте ещё раз:")
                return  # остаёмся в режиме поиска

            for r in found:
                await message.answer(
                    f"ID: {r['user_id']}\n"
                    f"Имя: {r.get('name')}\n"
                    f"Фамилия: {r.get('surname')}\n"
                    f"Предмет: {r.get('subject')}"
                )

            admin_state.pop(uid, None)
            return

        if admin_state.get(uid) == "delete":
            target = text.strip()
            users = get_all()
            row_index = None

            for idx, r in enumerate(users, start=2):
                if str(r["user_id"]) == target:
                    row_index = idx
                    break

            if not row_index:
                await message.answer("❗ ID не найден. Введите снова:")
                return

            sheet.delete_rows(row_index)
            admin_state.pop(uid, None)
            await message.answer("Пользователь удалён ✔")
            return

        if admin_state.get(uid) == "set_broadcast":
            txt = text
            users = get_all()
            for idx, _ in enumerate(users, start=2):
                try:
                    sheet.update_cell(idx, 9, txt)
                except:
                    pass

            admin_state.pop(uid, None)
            await message.answer("✔ Текст рассылки записан!")
            return

        return  # если админ, но это не команда — игнорируем

    # ------- USER REGISTRATION -------
    if uid not in user_state:
        return

    state = user_state[uid]
    row = find_row(uid)

    if not row:
        await message.answer("Ошибка — запустите /start")
        return

    flow = {
        "name": (3, "Введите вашу *Фамилию*:", "surname"),
        "surname": (4, "Введите предмет:", "subject"),
        "subject": (5, "Введите отдел:", "department"),
        "department": (6, "Введите номер телефона:", "phone"),
        "phone": (7, "Введите Email:", "email"),
        "email": (8, None, None)
    }

    col, prompt, next_state = flow[state]

    sheet.update_cell(row, col, text)

    if next_state is None:
        user_state.pop(uid, None)
        await message.answer("Все данные сохранены ✔")
    else:
        user_state[uid] = next_state
        await message.answer(prompt, parse_mode="Markdown")


# ---------------- START BOT ----------------
async def main():
    print("BOT STARTED")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
