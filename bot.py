import asyncio
import html
import os
import re
import sqlite3
from datetime import datetime
from zoneinfo import ZoneInfo

from aiogram import Bot, Dispatcher, F, types
from aiogram.enums import ParseMode
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.client.default import DefaultBotProperties
from aiogram.utils.keyboard import ReplyKeyboardBuilder

TOKEN = os.getenv("BOT_TOKEN")
TZ = ZoneInfo("Asia/Tashkent")

bot = Bot(token=TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher()
dp.message.filter(F.chat.type == "private")

db = sqlite3.connect(os.getenv("DB_PATH", "reminders.db"))
db.execute("""CREATE TABLE IF NOT EXISTS reminders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER, user_id INTEGER, name TEXT,
    time TEXT, text TEXT, last_sent TEXT)""")
db.commit()

BTN_ADD = "➕ Eslatma qo'shish"
BTN_LIST = "📋 Mening eslatmalarim"
TIME_RE = re.compile(r"^\s*(\d{1,2})\s*[:.\s]?\s*(\d{2})\s*$")


class Form(StatesGroup):
    time = State()
    text = State()


def menu():
    kb = ReplyKeyboardBuilder()
    kb.button(text=BTN_ADD)
    kb.button(text=BTN_LIST)
    kb.adjust(1)
    return kb.as_markup(resize_keyboard=True)


def parse_time(s: str):
    m = TIME_RE.match(s)
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2))
    if h > 23 or mi > 59:
        return None
    return f"{h:02d}:{mi:02d}"


def grid(labels, prefix, per_row):
    btns = [types.InlineKeyboardButton(text=x, callback_data=prefix + x)
            for x in labels]
    rows = [btns[i:i + per_row] for i in range(0, len(btns), per_row)]
    rows.append([types.InlineKeyboardButton(
        text="❌ Bekor qilish", callback_data="cancel")])
    return types.InlineKeyboardMarkup(inline_keyboard=rows)


def hours_kb():
    return grid([f"{h:02d}" for h in range(24)], "h:", 6)


def minutes_kb(hh):
    return grid([f"{m:02d}" for m in range(0, 60, 5)], f"m:{hh}:", 4)


def render_list(user_id):
    rows = db.execute(
        "SELECT id, time, text FROM reminders "
        "WHERE user_id=? ORDER BY time", (user_id,)).fetchall()
    if not rows:
        return "Hozircha eslatmangiz yo'q.", None
    kb = [[types.InlineKeyboardButton(
        text=f"🗑 {t} • {txt[:30]}", callback_data=f"del:{i}")]
        for i, t, txt in rows]
    return ("Eslatmalaringiz. O'chirish uchun bosing:",
            types.InlineKeyboardMarkup(inline_keyboard=kb))


@dp.message(Command("start", "help"))
async def start(message: types.Message, state: FSMContext):
    await state.clear()
    await message.answer(
        "<b>Eslatma boti</b>\n\n"
        "Pastdagi tugmalardan foydalaning:\n"
        "➕ yangi eslatma qo'shish\n"
        "📋 eslatmalaringizni ko'rish va o'chirish\n\n"
        "Eslatma har kuni tanlangan vaqtda (Toshkent vaqti) shu yerga keladi.",
        reply_markup=menu())


@dp.message(F.text == BTN_ADD)
async def add_start(message: types.Message, state: FSMContext):
    await state.clear()
    await state.set_state(Form.time)
    await message.answer(
        "Soatni tanlang yoki vaqtni yozing (masalan: 18.30):",
        reply_markup=hours_kb())


@dp.message(F.text == BTN_LIST)
async def show_list(message: types.Message, state: FSMContext):
    await state.clear()
    text, kb = render_list(message.from_user.id)
    await message.answer(text, reply_markup=kb, parse_mode=None)


@dp.callback_query(F.data.startswith("h:"))
async def pick_hour(cb: types.CallbackQuery):
    hh = cb.data[2:]
    await cb.message.edit_text(
        f"Soat: <b>{hh}</b>. Endi daqiqani tanlang:",
        reply_markup=minutes_kb(hh))
    await cb.answer()


@dp.callback_query(F.data.startswith("m:"))
async def pick_minute(cb: types.CallbackQuery, state: FSMContext):
    _, hh, mm = cb.data.split(":")
    t = f"{hh}:{mm}"
    await state.update_data(time=t)
    await state.set_state(Form.text)
    await cb.message.edit_text(
        f"⏰ Vaqt: <b>{t}</b>\n\n"
        "Endi eslatma matnini yozing (masalan: Dori ichish):")
    await cb.answer()


@dp.callback_query(F.data == "cancel")
async def cancel(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await cb.message.edit_text("Bekor qilindi.")
    await cb.answer()


@dp.callback_query(F.data.startswith("del:"))
async def delete(cb: types.CallbackQuery):
    rid = int(cb.data[4:])
    db.execute("DELETE FROM reminders WHERE id=? AND user_id=?",
               (rid, cb.from_user.id))
    db.commit()
    text, kb = render_list(cb.from_user.id)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode=None)
    await cb.answer("O'chirildi")


@dp.message(Form.time, F.text)
async def typed_time(message: types.Message, state: FSMContext):
    t = parse_time(message.text)
    if not t:
        return await message.answer(
            "Vaqtni tushunmadim. Tugmalardan tanlang yoki shunday yozing: 18.30")
    await state.update_data(time=t)
    await state.set_state(Form.text)
    await message.answer(
        f"⏰ Vaqt: <b>{t}</b>\n\n"
        "Endi eslatma matnini yozing (masalan: Dori ichish):")


@dp.message(Form.text, F.text)
async def get_text(message: types.Message, state: FSMContext):
    data = await state.get_data()
    t = data.get("time")
    text = message.text.strip()[:300]
    user = message.from_user
    cur = db.execute(
        "INSERT INTO reminders (chat_id, user_id, name, time, text) "
        "VALUES (?,?,?,?,?)",
        (message.chat.id, user.id, user.full_name, t, text))
    db.commit()
    await state.clear()
    await message.answer(
        f"✅ Tayyor! Har kuni <b>{t}</b> da eslataman:\n{html.escape(text)}",
        reply_markup=menu())


@dp.message(F.text)
async def fallback(message: types.Message):
    await message.answer("Pastdagi tugmalardan tanlang 👇",
                         reply_markup=menu())


async def scheduler():
    while True:
        now = datetime.now(TZ)
        hhmm, today = now.strftime("%H:%M"), now.strftime("%Y-%m-%d")
        rows = db.execute(
            "SELECT id, user_id, text FROM reminders "
            "WHERE time=? AND (last_sent IS NULL OR last_sent!=?)",
            (hhmm, today)).fetchall()
        for rid, user_id, text in rows:
            try:
                await bot.send_message(
                    user_id, f"⏰ Eslatma:\n{html.escape(text)}")
            except Exception as e:
                print("Xato:", e)
            db.execute(
                "UPDATE reminders SET last_sent=? WHERE id=?", (today, rid))
            db.commit()
        await asyncio.sleep(20)


async def main():
    await bot.delete_my_commands()
    asyncio.create_task(scheduler())
    await dp.start_polling(bot)


asyncio.run(main())
