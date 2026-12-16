import asyncio
import html
import os
import re
import sqlite3
from datetime import date as ddate, datetime, timedelta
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
    time TEXT, text TEXT, last_sent TEXT, date TEXT)""")
try:
    db.execute("ALTER TABLE reminders ADD COLUMN date TEXT")
except sqlite3.OperationalError:
    pass
db.commit()

BTN_ADD = "➕ Eslatma qo'shish"
BTN_LIST = "📋 Mening eslatmalarim"
TIME_RE = re.compile(r"^\s*(\d{1,2})\s*[:.\s]?\s*(\d{2})\s*$")
DATE_RE = re.compile(
    r"^\s*(\d{1,2})\s*[./\s-]\s*(\d{1,2})(?:\s*[./\s-]\s*(\d{2,4}))?\s*$")


class Form(StatesGroup):
    time = State()
    date = State()
    text = State()


def now_tz():
    return datetime.now(TZ)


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


def parse_date(s: str):
    m = DATE_RE.match(s)
    if not m:
        return None
    d, mo, y = int(m.group(1)), int(m.group(2)), m.group(3)
    today = now_tz().date()
    try:
        if y:
            y = int(y)
            if y < 100:
                y += 2000
            return ddate(y, mo, d)
        cand = ddate(today.year, mo, d)
        if cand < today:
            cand = ddate(today.year + 1, mo, d)
        return cand
    except ValueError:
        return None


def in_future(d: ddate, t: str) -> bool:
    dt = datetime.strptime(
        f"{d.isoformat()} {t}", "%Y-%m-%d %H:%M").replace(tzinfo=TZ)
    return dt > now_tz()


def fmt_date(iso: str) -> str:
    return datetime.strptime(iso, "%Y-%m-%d").strftime("%d.%m.%Y")


def cancel_row():
    return [types.InlineKeyboardButton(
        text="❌ Bekor qilish", callback_data="cancel")]


def grid(labels, prefix, per_row):
    btns = [types.InlineKeyboardButton(text=x, callback_data=prefix + x)
            for x in labels]
    rows = [btns[i:i + per_row] for i in range(0, len(btns), per_row)]
    rows.append(cancel_row())
    return types.InlineKeyboardMarkup(inline_keyboard=rows)


def hours_kb():
    return grid([f"{h:02d}" for h in range(24)], "h:", 6)


def minutes_kb(hh):
    return grid([f"{m:02d}" for m in range(0, 60, 5)], f"m:{hh}:", 4)


def kind_kb():
    b = types.InlineKeyboardButton
    return types.InlineKeyboardMarkup(inline_keyboard=[
        [b(text="🔁 Har kuni", callback_data="k:daily")],
        [b(text="📅 Bugun", callback_data="k:today"),
         b(text="📅 Ertaga", callback_data="k:tomorrow")],
        [b(text="🗓 Boshqa sana", callback_data="k:other")],
        cancel_row(),
    ])


def render_list(user_id):
    rows = db.execute(
        "SELECT id, time, text, date FROM reminders WHERE user_id=? "
        "ORDER BY (date IS NOT NULL), date, time", (user_id,)).fetchall()
    if not rows:
        return "Hozircha eslatmangiz yo'q.", None
    kb = []
    for i, t, txt, d in rows:
        when = f"🔁 {t}" if not d else f"📅 {fmt_date(d)} {t}"
        kb.append([types.InlineKeyboardButton(
            text=f"🗑 {when} • {txt[:25]}", callback_data=f"del:{i}")])
    return ("Eslatmalaringiz. O'chirish uchun bosing:",
            types.InlineKeyboardMarkup(inline_keyboard=kb))


@dp.message(Command("start", "help"))
async def start(message: types.Message, state: FSMContext):
    await state.clear()
    await message.answer(
        "<b>Eslatma boti</b>\n\n"
        "Pastdagi tugmalardan foydalaning:\n"
        "➕ yangi eslatma (har kuni yoki aniq sanaga)\n"
        "📋 eslatmalaringizni ko'rish va o'chirish\n\n"
        "Eslatmalar shu yerga keladi (Toshkent vaqti).",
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
    await state.set_state(Form.time)
    await cb.message.edit_text(
        f"⏰ Vaqt: <b>{t}</b>\n\nQachon eslatilsin?", reply_markup=kind_kb())
    await cb.answer()


@dp.callback_query(F.data == "cancel")
async def cancel(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await cb.message.edit_text("Bekor qilindi.")
    await cb.answer()


async def ask_text(target, state: FSMContext, t, iso):
    await state.update_data(time=t, date=iso)
    await state.set_state(Form.text)
    when = "har kuni" if not iso else f"{fmt_date(iso)} kuni (bir marta)"
    msg = (f"⏰ <b>{t}</b>, {when}\n\n"
           "Endi eslatma matnini yozing (masalan: Dori ichish):")
    if isinstance(target, types.CallbackQuery):
        await target.message.edit_text(msg)
        await target.answer()
    else:
        await target.answer(msg)


@dp.callback_query(F.data.startswith("k:"))
async def pick_kind(cb: types.CallbackQuery, state: FSMContext):
    data = await state.get_data()
    t = data.get("time")
    if not t:
        await cb.message.edit_text("Qaytadan boshlang: ➕ Eslatma qo'shish")
        return await cb.answer()
    kind = cb.data[2:]
    if kind == "daily":
        return await ask_text(cb, state, t, None)
    if kind == "other":
        await state.set_state(Form.date)
        await cb.message.edit_text(
            "Sanani yozing, masalan: <b>25.12</b> yoki <b>25.12.2026</b>")
        return await cb.answer()
    d = now_tz().date()
    if kind == "tomorrow":
        d += timedelta(days=1)
    if not in_future(d, t):
        return await cb.answer(
            "Bu vaqt o'tib ketgan. Ertaga yoki boshqa sanani tanlang.",
            show_alert=True)
    await ask_text(cb, state, t, d.isoformat())


@dp.message(Form.time, F.text)
async def typed_time(message: types.Message, state: FSMContext):
    t = parse_time(message.text)
    if not t:
        return await message.answer(
            "Vaqtni tushunmadim. Tugmalardan tanlang yoki shunday yozing: 18.30")
    await state.update_data(time=t)
    await message.answer(
        f"⏰ Vaqt: <b>{t}</b>\n\nQachon eslatilsin?", reply_markup=kind_kb())


@dp.message(Form.date, F.text)
async def typed_date(message: types.Message, state: FSMContext):
    data = await state.get_data()
    t = data.get("time")
    d = parse_date(message.text)
    if not d:
        return await message.answer(
            "Sanani tushunmadim. Misol: 25.12 yoki 25.12.2026")
    if not in_future(d, t):
        return await message.answer(
            "Bu sana va vaqt o'tib ketgan. Boshqa sanani yozing.")
    await ask_text(message, state, t, d.isoformat())


@dp.callback_query(F.data.startswith("del:"))
async def delete(cb: types.CallbackQuery):
    rid = int(cb.data[4:])
    db.execute("DELETE FROM reminders WHERE id=? AND user_id=?",
               (rid, cb.from_user.id))
    db.commit()
    text, kb = render_list(cb.from_user.id)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode=None)
    await cb.answer("O'chirildi")


@dp.message(Form.text, F.text)
async def get_text(message: types.Message, state: FSMContext):
    data = await state.get_data()
    t, iso = data.get("time"), data.get("date")
    if not t:
        await state.clear()
        return await message.answer(
            "Qaytadan boshlang: ➕ Eslatma qo'shish", reply_markup=menu())
    text = message.text.strip()[:300]
    user = message.from_user
    db.execute(
        "INSERT INTO reminders (chat_id, user_id, name, time, text, date) "
        "VALUES (?,?,?,?,?,?)",
        (message.chat.id, user.id, user.full_name, t, text, iso))
    db.commit()
    await state.clear()
    when = (f"har kuni <b>{t}</b> da" if not iso
            else f"<b>{fmt_date(iso)}</b> kuni <b>{t}</b> da (bir marta)")
    await message.answer(
        f"✅ Tayyor! {when} eslataman:\n{html.escape(text)}",
        reply_markup=menu())


@dp.message(F.text)
async def fallback(message: types.Message):
    await message.answer("Pastdagi tugmalardan tanlang 👇",
                         reply_markup=menu())


async def scheduler():
    while True:
        now = now_tz()
        hhmm, today = now.strftime("%H:%M"), now.strftime("%Y-%m-%d")
        db.execute(
            "DELETE FROM reminders WHERE date IS NOT NULL AND date < ?",
            (today,))
        rows = db.execute(
            "SELECT id, user_id, text, date FROM reminders "
            "WHERE time=? AND (date IS NULL OR date=?) "
            "AND (last_sent IS NULL OR last_sent!=?)",
            (hhmm, today, today)).fetchall()
        for rid, user_id, text, d in rows:
            try:
                await bot.send_message(
                    user_id, f"⏰ Eslatma:\n{html.escape(text)}")
            except Exception as e:
                print("Xato:", e)
            if d:
                db.execute("DELETE FROM reminders WHERE id=?", (rid,))
            else:
                db.execute(
                    "UPDATE reminders SET last_sent=? WHERE id=?",
                    (today, rid))
        db.commit()
        await asyncio.sleep(20)


async def main():
    await bot.delete_my_commands()
    asyncio.create_task(scheduler())
    await dp.start_polling(bot)


asyncio.run(main())
