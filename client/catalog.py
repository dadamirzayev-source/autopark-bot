import os
from datetime import timedelta
from html import escape

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, FSInputFile, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

import carimg
from db import execute, fetchall, fetchone
from i18n import both, tr
from utils import CAR_COLORS, TRANSMISSION, car_prices_text, cut, d, lbl, money, today

from .dates import busy_ranges, can_start
from .keyboards import BLUE, BTN_CATALOG, GREEN, CarViewCB

router = Router()


async def nearest_free_day(car_id: int):
    ranges = await busy_ranges(car_id)
    t = today()
    for i in range(0, 120):
        day = t + timedelta(days=i)
        if can_start(day, ranges):
            return day
    return None


async def send_catalog(message: Message, lang: str):
    cars = await fetchall("SELECT * FROM cars WHERE status NOT IN ('repair', 'archived') ORDER BY price_per_day, name")
    if not cars:
        return await message.answer(tr(lang, "Сейчас нет доступных машин 😔 Загляните позже.",
                                       "Hozircha bo'sh mashina yo'q 😔 Keyinroq qarab ko'ring."))
    kb = InlineKeyboardBuilder()
    for car in cars:
        trans = f" · {lbl(TRANSMISSION, car['transmission'], lang)}" if car["transmission"] in TRANSMISSION else ""
        if car["price_per_day"]:
            price = f"{money(car['price_per_day'], lang)}/{tr(lang, 'сут', 'kun')}"
        elif car["price_per_month"]:
            price = f"{money(car['price_per_month'], lang)}/{tr(lang, 'мес', 'oy')}"
        else:
            price = tr(lang, "договорная", "kelishiladi")
        kb.button(text=cut(f"🚗 {car['name']} — {price}{trans}"),
                  callback_data=CarViewCB(action="open", id=car["id"]), style=BLUE)
    kb.adjust(1)
    await message.answer(tr(lang, "<b>🚗 Наши машины</b>\nВыберите, чтобы посмотреть фото и свободные даты:",
                            "<b>🚗 Bizning mashinalar</b>\nRasm va bo'sh sanalarni ko'rish uchun tanlang:"),
                         reply_markup=kb.as_markup())


@router.message(F.text.in_(both(BTN_CATALOG)))
async def catalog(message: Message, state: FSMContext, lang: str):
    await state.clear()
    await send_catalog(message, lang)


@router.callback_query(CarViewCB.filter(F.action == "list"))
async def catalog_again(call: CallbackQuery, state: FSMContext, lang: str):
    await state.clear()
    await send_catalog(call.message, lang)
    await call.answer()


@router.callback_query(CarViewCB.filter(F.action == "open"))
async def open_car(call: CallbackQuery, callback_data: CarViewCB, lang: str):
    car = await fetchone("SELECT * FROM cars WHERE id = ? AND status NOT IN ('repair', 'archived')", (callback_data.id,))
    if not car:
        return await call.answer(tr(lang, "Эта машина сейчас недоступна", "Bu mashina hozir mavjud emas"),
                                 show_alert=True)

    lines = [f"<b>🚗 {escape(car['name'])}</b>", ""]
    if car["color"] in CAR_COLORS:
        lines.append(f"🎨 {tr(lang, 'Цвет', 'Rangi')}: {lbl(CAR_COLORS, car['color'], lang)}")
    if car["transmission"] in TRANSMISSION:
        lines.append(f"⚙️ {tr(lang, 'Коробка', 'Uzatmalar qutisi')}: {lbl(TRANSMISSION, car['transmission'], lang)}")
    lines += car_prices_text(car, lang)
    if car["deposit"]:
        lines.append(f"🔒 {tr(lang, 'Залог', 'Garov')}: {money(car['deposit'], lang)} "
                     f"({tr(lang, 'возвращается', 'qaytariladi')})")
    if car["description"]:
        lines += ["", escape(car["description"])]
    free = await nearest_free_day(car["id"])
    lines.append("")
    if free == today():
        lines.append(tr(lang, "🟢 Свободна с сегодняшнего дня", "🟢 Bugundan bo'sh"))
    elif free:
        lines.append(tr(lang, f"🗓 Ближайшая свободная дата: {d(free.isoformat())}",
                        f"🗓 Eng yaqin bo'sh sana: {d(free.isoformat())}"))
    else:
        lines.append(tr(lang, "🔴 В ближайшее время занята", "🔴 Yaqin kunlarda band"))

    kb = InlineKeyboardBuilder()
    if free:
        kb.button(text=tr(lang, "📅 Забронировать", "📅 Bron qilish"), callback_data=CarViewCB(action="book", id=car["id"]), style=GREEN)
    kb.button(text=tr(lang, "⬅️ Все машины", "⬅️ Barcha mashinalar"), callback_data=CarViewCB(action="list"))
    kb.adjust(1)

    text = "\n".join(lines)
    image, _ = carimg.car_image(dict(car), lang)
    if image and len(text) <= 1024:
        # Telegram запоминает загруженную картинку: со второго раза шлём по id — без повторной загрузки
        try:
            st = os.stat(image)
            key = f"{image}|{st.st_mtime_ns}"
        except OSError:
            key = ""
        if key and car["tg_file_id"] and car["tg_file_key"] == key:
            try:
                return await call.message.answer_photo(car["tg_file_id"], caption=text, reply_markup=kb.as_markup())
            except TelegramBadRequest:
                pass
        sent = await call.message.answer_photo(FSInputFile(image), caption=text, reply_markup=kb.as_markup())
        if key and sent.photo:
            await execute("UPDATE cars SET tg_file_id = ?, tg_file_key = ? WHERE id = ?",
                          (sent.photo[-1].file_id, key, car["id"]))
    else:
        await call.message.answer(text, reply_markup=kb.as_markup())
    await call.answer()
