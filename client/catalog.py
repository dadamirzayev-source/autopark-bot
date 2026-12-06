import os
from html import escape

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, FSInputFile, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from db import fetchall, fetchone
from utils import TRANSMISSION, cut, d, money, today

from .dates import busy_ranges, can_start
from .keyboards import BTN_CATALOG, CarViewCB

router = Router()


async def nearest_free_day(car_id: int):
    ranges = await busy_ranges(car_id)
    t = today()
    for i in range(0, 120):
        day = t.fromordinal(t.toordinal() + i)
        if can_start(day, ranges):
            return day
    return None


async def send_catalog(message: Message):
    cars = await fetchall("SELECT * FROM cars WHERE status != 'repair' ORDER BY price_per_day, name")
    if not cars:
        return await message.answer("Сейчас нет доступных машин 😔 Загляните позже.")
    kb = InlineKeyboardBuilder()
    for car in cars:
        trans = f" · {TRANSMISSION[car['transmission']]}" if car["transmission"] in TRANSMISSION else ""
        kb.button(text=cut(f"{car['name']} — {money(car['price_per_day'])}/сут{trans}"),
                  callback_data=CarViewCB(action="open", id=car["id"]))
    kb.adjust(1)
    await message.answer("<b>🚗 Наши машины</b>\nВыберите, чтобы посмотреть фото и свободные даты:",
                         reply_markup=kb.as_markup())


@router.message(F.text == BTN_CATALOG)
async def catalog(message: Message, state: FSMContext):
    await state.clear()
    await send_catalog(message)


@router.callback_query(CarViewCB.filter(F.action == "list"))
async def catalog_again(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await send_catalog(call.message)
    await call.answer()


@router.callback_query(CarViewCB.filter(F.action == "open"))
async def open_car(call: CallbackQuery, callback_data: CarViewCB):
    car = await fetchone("SELECT * FROM cars WHERE id = ? AND status != 'repair'", (callback_data.id,))
    if not car:
        return await call.answer("Эта машина сейчас недоступна", show_alert=True)

    lines = [f"<b>🚗 {escape(car['name'])}</b>", ""]
    if car["transmission"] in TRANSMISSION:
        lines.append(f"⚙️ Коробка: {TRANSMISSION[car['transmission']]}")
    lines.append(f"💵 Цена: <b>{money(car['price_per_day'])}</b> / сутки")
    if car["deposit"]:
        lines.append(f"🔒 Залог: {money(car['deposit'])} (возвращается)")
    if car["description"]:
        lines += ["", escape(car["description"])]
    free = await nearest_free_day(car["id"])
    lines.append("")
    if free == today():
        lines.append("🟢 Свободна с сегодняшнего дня")
    elif free:
        lines.append(f"🗓 Ближайшая свободная дата: {d(free.isoformat())}")
    else:
        lines.append("🔴 В ближайшее время занята")

    kb = InlineKeyboardBuilder()
    if free:
        kb.button(text="📅 Забронировать", callback_data=CarViewCB(action="book", id=car["id"]))
    kb.button(text="⬅️ Все машины", callback_data=CarViewCB(action="list"))
    kb.adjust(1)

    text = "\n".join(lines)
    if car["photo"] and os.path.exists(car["photo"]):
        await call.message.answer_photo(FSInputFile(car["photo"]), caption=text, reply_markup=kb.as_markup())
    else:
        await call.message.answer(text, reply_markup=kb.as_markup())
    await call.answer()
