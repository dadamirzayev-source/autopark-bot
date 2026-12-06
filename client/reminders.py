"""Напоминания клиентам: завтра забрать машину, завтра/сегодня вернуть."""
import asyncio
import logging
from contextlib import suppress
from datetime import datetime
from html import escape

from aiogram import Bot
from aiogram.utils.keyboard import InlineKeyboardBuilder

from config import CLIENT_REMINDER_HOUR, OWNER_PHONE, TZ
from db import find_bookings
from utils import d, money, today, tomorrow

from .keyboards import MyCB


async def send_client_reminders(bot: Bot):
    ts, tm = today().isoformat(), tomorrow().isoformat()
    phone = f"\n📞 {escape(OWNER_PHONE)}" if OWNER_PHONE else ""

    for b in await find_bookings("b.status = 'confirmed' AND b.start_date = ?", (tm,)):
        left = b["total_price"] - b["paid"]
        text = (f"🔔 Напоминаем: <b>завтра, {d(b['start_date'])}</b>, вы забираете "
                f"{escape(b['car_name'])}.\n"
                f"Возьмите паспорт и права. К оплате: {money(left)}"
                + (f" + залог {money(b['deposit'])}" if b["deposit"] else "") + phone)
        with suppress(Exception):
            await bot.send_message(b["tg_id"], text)

    for day, word in ((tm, "завтра"), (ts, "сегодня")):
        for b in await find_bookings("b.status = 'active' AND b.end_date = ?", (day,)):
            kb = InlineKeyboardBuilder()
            kb.button(text="➕ Продлить аренду", callback_data=MyCB(action="ext", id=b["id"]))
            text = (f"🔔 {word.capitalize()}, {d(b['end_date'])}, нужно вернуть "
                    f"{escape(b['car_name'])}.\nХотите оставить машину дольше? Нажмите кнопку ниже." + phone)
            with suppress(Exception):
                await bot.send_message(b["tg_id"], text, reply_markup=kb.as_markup())


async def client_scheduler(bot: Bot):
    sent_day = None
    while True:
        try:
            now = datetime.now(TZ)
            if now.hour == CLIENT_REMINDER_HOUR and sent_day != now.date():
                sent_day = now.date()
                await send_client_reminders(bot)
        except Exception:
            logging.exception("Ошибка в напоминаниях клиентам")
        await asyncio.sleep(60)
