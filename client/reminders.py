"""Напоминания клиентам: завтра забрать машину, завтра/сегодня вернуть — на языке клиента."""
import asyncio
import logging
from contextlib import suppress
from datetime import datetime
from html import escape

from aiogram import Bot
from aiogram.utils.keyboard import InlineKeyboardBuilder

from config import CLIENT_REMINDER_HOUR, OWNER_PHONE, TZ
from db import find_bookings
from i18n import lang_of, tr
from utils import d, money, today, tomorrow

from .keyboards import MyCB


async def send_client_reminders(bot: Bot):
    ts, tm = today().isoformat(), tomorrow().isoformat()
    phone = f"\n📞 {escape(OWNER_PHONE)}" if OWNER_PHONE else ""

    for b in await find_bookings("b.status = 'confirmed' AND b.start_date = ?", (tm,)):
        lang = await lang_of(b["tg_id"])
        left = b["total_price"] - b["paid"]
        pay = money(left, lang) if b["total_price"] else tr(lang, "по договорённости", "kelishuv bo'yicha")
        deposit = (tr(lang, f" + залог {money(b['deposit'], lang)}", f" + garov {money(b['deposit'], lang)}")
                   if b["deposit"] else "")
        text = tr(lang,
                  f"🔔 Напоминаем: <b>завтра, {d(b['start_date'])}</b>, вы забираете {escape(b['car_name'])}.\n"
                  f"Возьмите паспорт и права. К оплате: {pay}",
                  f"🔔 Eslatma: <b>ertaga, {d(b['start_date'])}</b>, siz {escape(b['car_name'])} mashinasini olasiz.\n"
                  f"Pasport va guvohnomani olishni unutmang. To'lov: {pay}") + deposit + phone
        with suppress(Exception):
            await bot.send_message(b["tg_id"], text)

    for day, word in ((tm, "tomorrow"), (ts, "today")):
        for b in await find_bookings("b.status = 'active' AND b.end_date = ?", (day,)):
            lang = await lang_of(b["tg_id"])
            kb = InlineKeyboardBuilder()
            kb.button(text=tr(lang, "➕ Продлить аренду", "➕ Ijarani uzaytirish"),
                      callback_data=MyCB(action="ext", id=b["id"]))
            when = (tr(lang, "Завтра", "Ertaga") if word == "tomorrow" else tr(lang, "Сегодня", "Bugun"))
            text = tr(lang,
                      f"🔔 {when}, {d(b['end_date'])}, нужно вернуть {escape(b['car_name'])}.\n"
                      "Хотите оставить машину дольше? Нажмите кнопку ниже.",
                      f"🔔 {when}, {d(b['end_date'])}, {escape(b['car_name'])} mashinasini qaytarish kerak.\n"
                      "Mashinani uzoqroq olib qolmoqchimisiz? Pastdagi tugmani bosing.") + phone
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
