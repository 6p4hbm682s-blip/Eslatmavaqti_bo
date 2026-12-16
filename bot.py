import asyncio
import os
import sqlite3
from datetime import datetime
from zoneinfo import ZoneInfo

from aiogram import Bot, Dispatcher, types
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandObject
from aiogram.client.default import DefaultBotProperties

TOKEN = os.getenv("BOT_TOKEN")
TZ = ZoneInfo("Asia/Tashkent")

bot = Bot(token=TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher()

db = sqlite3.connect(os.getenv("DB_PATH", "reminders.db"))
db.execute("""CREATE TABLE IF NOT EXISTS reminders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER, user_id INTEGER, name TEXT,
    time TEXT, text TEXT, last_sent TEXT)""")
db.commit()


def mention(user_id: int, name: str) -> str:
    return f'<a href="tg://user?id={user_id}">{name}</a>'


@dp.message(Command("start", "help"))
async def help_cmd(message: types.Message):
    if message.chat.type == "private":
        return await message.answer(
            "✅ Tayyor! Endi sizga qo'yilgan eslatmalar shu yerga keladi.")
    await message.answer(
        "<b>Eslatma boti</b>\n\n"
        "O'zingizga:\n<code>/eslatma 18:30 Dori ichish</code>\n\n"
        "Boshqa a'zoga: uning xabariga <b>reply</b> qilib shu buyruqni yozing.\n\n"
        "/royxat - guruhdagi eslatmalar\n"
        "/ochir 3 - 3-raqamli eslatmani o'chirish\n\n"
        "Eslatma har kuni shu vaqtda yuboriladi. Shaxsiyda olish uchun "
        "har bir a'zo botga yozib /start bosishi kerak."
    )


@dp.message(Command("eslatma"))
async def add(message: types.Message, command: CommandObject):
    if message.chat.type == "private":
        return await message.answer("Meni guruhga qo'shib, o'sha yerda ishlating.")

    parts = (command.args or "").split(maxsplit=1)
    if len(parts) < 2:
        return await message.answer("Format: <code>/eslatma 18:30 matn</code>")
    try:
        t = datetime.strptime(parts[0], "%H:%M").strftime("%H:%M")
    except ValueError:
        return await message.answer("Vaqt noto'g'ri. Misol: <code>09:15</code>")

    target = (message.reply_to_message.from_user
              if message.reply_to_message else message.from_user)
    cur = db.execute(
        "INSERT INTO reminders (chat_id, user_id, name, time, text) VALUES (?,?,?,?,?)",
        (message.chat.id, target.id, target.full_name, t, parts[1]),
    )
    db.commit()
    await message.answer(
        f"✅ #{cur.lastrowid}: {mention(target.id, target.full_name)} uchun "
        f"har kuni <b>{t}</b> da eslatiladi."
    )


@dp.message(Command("royxat"))
async def list_cmd(message: types.Message):
    rows = db.execute(
        "SELECT id, user_id, name, time, text FROM reminders "
        "WHERE chat_id=? ORDER BY time", (message.chat.id,)).fetchall()
    if not rows:
        return await message.answer("Hozircha eslatma yo'q.")
    lines = [f"#{i} | {t} | {n} | {txt}" for i, u, n, t, txt in rows]
    await message.answer("\n".join(lines), parse_mode=None)


@dp.message(Command("ochir"))
async def delete(message: types.Message, command: CommandObject):
    if not (command.args or "").strip().isdigit():
        return await message.answer("Format: <code>/ochir 3</code>")
    db.execute("DELETE FROM reminders WHERE id=? AND chat_id=?",
               (int(command.args), message.chat.id))
    db.commit()
    await message.answer("🗑 O'chirildi.")


async def scheduler():
    while True:
        now = datetime.now(TZ)
        hhmm, today = now.strftime("%H:%M"), now.strftime("%Y-%m-%d")
        rows = db.execute(
            "SELECT id, chat_id, user_id, name, text FROM reminders "
            "WHERE time=? AND (last_sent IS NULL OR last_sent!=?)",
            (hhmm, today)).fetchall()
        for rid, chat_id, user_id, name, text in rows:
            try:
                await bot.send_message(user_id, f"⏰ Eslatma:\n{text}")
            except Exception:
                try:
                    await bot.send_message(
                        chat_id,
                        f"⏰ {mention(user_id, name)}, eslatma:\n{text}\n\n"
                        "Shaxsiyda olish uchun botga yozib /start bosing.")
                except Exception as e:
                    print("Xato:", e)
            db.execute("UPDATE reminders SET last_sent=? WHERE id=?", (today, rid))
            db.commit()
        await asyncio.sleep(20)


async def main():
    asyncio.create_task(scheduler())
    await dp.start_polling(bot)


asyncio.run(main())
