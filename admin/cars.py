import asyncio
import os
from contextlib import suppress
from html import escape

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

import carimg
import services
from config import FILES_DIR
from db import execute, fetchall, fetchone
from i18n import both, tr
from utils import (CAR_COLORS, CAR_STATUS, DOC_FIELDS, TRANSMISSION, car_prices_text, cut, d, doc_warnings, lbl, money,
                   now_str, parse_amount, parse_date)

from .keyboards import BTN_CARS, MENU_TEXTS, BookingCB, CarCB, cancel_kb

router = Router()

TEXT_INPUT = F.text & ~F.text.in_(MENU_TEXTS)


class AddCar(StatesGroup):
    name = State()
    plate = State()
    color = State()
    price = State()
    deposit = State()


class CarDate(StatesGroup):
    value = State()


class CarPhoto(StatesGroup):
    photo = State()


class CarDesc(StatesGroup):
    text = State()


class CarPrice(StatesGroup):
    value = State()


STATUS_ICON = {"free": "🟢", "rented": "🔵", "repair": "🔧"}


# ---------- Список машин ----------
async def cars_list(lang: str, only_free: bool = False):
    where = "WHERE status = 'free'" if only_free else "WHERE status != 'archived'"
    cars = await fetchall(f"SELECT * FROM cars {where} ORDER BY status, name")
    counts = await fetchall("SELECT status, COUNT(*) AS n FROM cars GROUP BY status")
    c = {r["status"]: r["n"] for r in counts}

    text = (tr(lang, "<b>🚗 Машины</b>\n", "<b>🚗 Mashinalar</b>\n")
            + f"{lbl(CAR_STATUS, 'free', lang)}: {c.get('free', 0)}   {lbl(CAR_STATUS, 'rented', lang)}: "
              f"{c.get('rented', 0)}   {lbl(CAR_STATUS, 'repair', lang)}: {c.get('repair', 0)}")
    if only_free:
        text += tr(lang, "\n\nПоказаны только свободные:", "\n\nFaqat bo'sh mashinalar:")

    kb = InlineKeyboardBuilder()
    for car in cars:
        warn = " ⚠️" if doc_warnings(car) else ""
        kb.button(text=cut(f"{STATUS_ICON.get(car['status'], '')} {car['name']} · {car['plate']}{warn}"),
                  callback_data=CarCB(action="open", id=car["id"]))
    if not only_free:
        kb.button(text=tr(lang, "🟢 Только свободные", "🟢 Faqat bo'shlari"), callback_data=CarCB(action="free"))
    kb.button(text=tr(lang, "➕ Добавить машину", "➕ Mashina qo'shish"), callback_data=CarCB(action="add"))
    kb.adjust(1)
    return text, kb.as_markup()


@router.message(F.text.in_(both(BTN_CARS)))
async def cars_menu(message: Message, state: FSMContext, lang: str):
    await state.clear()
    text, kb = await cars_list(lang)
    await message.answer(text, reply_markup=kb)


@router.callback_query(CarCB.filter(F.action == "free"))
async def cars_free(call: CallbackQuery, lang: str):
    text, kb = await cars_list(lang, only_free=True)
    await call.message.answer(text, reply_markup=kb)
    await call.answer()


# ---------- Карточка машины ----------
async def car_card(car_id: int, lang: str):
    car = await fetchone("SELECT * FROM cars WHERE id = ?", (car_id,))
    if not car:
        return None, None
    per_day = tr(lang, "сутки", "kun")
    trans = lbl(TRANSMISSION, car["transmission"], lang) if car["transmission"] else tr(lang, "не указана", "ko'rsatilmagan")
    has_photo = car["photo"] and os.path.exists(car["photo"])
    lines = [
        f"<b>🚗 {escape(car['name'])}</b> · {escape(car['plate'])}",
        f"🎨 {tr(lang, 'Цвет', 'Rangi')}: " + (lbl(CAR_COLORS, car["color"], lang) if car["color"] in CAR_COLORS
                                                else tr(lang, "не указан", "ko'rsatilmagan")),
        f"{tr(lang, 'Статус', 'Holati')}: " + (tr(lang, "🗑 Удалена", "🗑 O'chirilgan") if car["status"] == "archived"
                                                  else lbl(CAR_STATUS, car["status"], lang)),
        *car_prices_text(car, lang),
        f"{tr(lang, 'Залог', 'Garov')}: {money(car['deposit'], lang)}",
        f"{tr(lang, 'Коробка', 'Uzatmalar qutisi')}: {trans}",
        f"{tr(lang, 'Фото', 'Rasm')}: " + (tr(lang, "есть ✅", "bor ✅") if has_photo else tr(lang, "нет ❗", "yo'q ❗")),
    ]
    if car["description"]:
        lines.append(f"{tr(lang, 'Описание', 'Tavsif')}: {escape(car['description'])}")
    lines.append("")
    until = tr(lang, "до", "gacha")
    for field in DOC_FIELDS:
        lines.append(f"{lbl(DOC_FIELDS, field, lang)}: {until} {d(car[field])}" if lang == "ru"
                     else f"{lbl(DOC_FIELDS, field, lang)}: {d(car[field])} {until}")
    warnings = doc_warnings(car, lang)
    if warnings:
        lines += [""] + warnings

    active = await fetchone(
        """SELECT b.id, b.end_date, cl.full_name, cl.phone FROM bookings b
           JOIN clients cl ON cl.id = b.client_id
           WHERE b.car_id = ? AND b.status = 'active'""", (car_id,))
    if car["status"] == "rented" and active:
        lines.append(tr(lang, "ℹ️ Станет «Свободна», когда вы отметите возврат в брони.",
                        "ℹ️ Bronda qaytarilganini belgilaganingizda «Bo'sh» bo'ladi."))
    if active:
        lines += ["", tr(lang, "🔑 Сейчас у: ", "🔑 Hozir: ") + f"{escape(active['full_name'])} ({escape(active['phone'] or '—')})",
                  f"{tr(lang, 'Вернуть', 'Qaytarish')}: {d(active['end_date'])}"]
    next_b = await fetchone(
        "SELECT start_date, end_date FROM bookings WHERE car_id = ? AND status = 'confirmed' ORDER BY start_date LIMIT 1",
        (car_id,))
    if next_b:
        lines.append(tr(lang, "🗓 Следующая бронь: ", "🗓 Keyingi bron: ") + f"{d(next_b['start_date'])} — {d(next_b['end_date'])}")

    if car["status"] == "archived":
        return "\n".join(lines), None
    kb = InlineKeyboardBuilder()
    lead = 0
    if car["status"] in ("free", "repair"):
        kb.button(text=tr(lang, "🔑 Сдать в аренду", "🔑 Ijaraga berish"), callback_data=CarCB(action="rent", id=car_id),
                  style="primary")
        lead += 1
    status_actions = await services.car_status_actions(car)
    lead += len(status_actions)
    for act in status_actions:
        if act == "repair":
            kb.button(text=tr(lang, "🔧 Отправить в ремонт", "🔧 Ta'mirga yuborish"),
                      callback_data=CarCB(action="status", id=car_id, value="repair"), style="danger")
        elif act == "free":
            kb.button(text=tr(lang, "🟢 Ремонт окончен — свободна", "🟢 Ta'mir tugadi — bo'sh"),
                      callback_data=CarCB(action="status", id=car_id, value="free"), style="success")
        else:
            kb.button(text=tr(lang, "🛠 Аренды нет — сделать свободной", "🛠 Ijara yo'q — bo'sh qilish"),
                      callback_data=CarCB(action="status", id=car_id, value="free"))
    for field in DOC_FIELDS:
        kb.button(text=f"📅 {lbl(DOC_FIELDS, field, lang)}", callback_data=CarCB(action="date", id=car_id, value=field))
    kb.button(text=tr(lang, "💵 Цена/сутки", "💵 Kunlik narx"), callback_data=CarCB(action="price", id=car_id, value="day"))
    kb.button(text=tr(lang, "📆 Цена/месяц", "📆 Oylik narx"), callback_data=CarCB(action="price", id=car_id, value="month"))
    neg = car["price_negotiable"]
    kb.button(text=("✅ " if neg else "▫️ ") + tr(lang, "Договорная", "Kelishilgan"),
              callback_data=CarCB(action="nego", id=car_id))
    kb.button(text=tr(lang, "📷 Фото", "📷 Rasm"), callback_data=CarCB(action="photo", id=car_id))
    kb.button(text=tr(lang, "✏️ Описание", "✏️ Tavsif"), callback_data=CarCB(action="desc", id=car_id))
    kb.button(text=tr(lang, "🎨 Цвет", "🎨 Rangi"), callback_data=CarCB(action="color", id=car_id))
    next_trans = "manual" if car["transmission"] == "auto" else "auto"
    kb.button(text=f"⚙️ → {lbl(TRANSMISSION, next_trans, lang)}",
              callback_data=CarCB(action="trans", id=car_id, value=next_trans))
    if active:
        kb.button(text=tr(lang, "📄 Открыть текущую аренду", "📄 Joriy ijarani ochish"),
                  callback_data=BookingCB(action="open", id=active["id"]))
    kb.button(text=tr(lang, "🗑 Удалить машину", "🗑 Mashinani o'chirish"), callback_data=CarCB(action="del", id=car_id),
              style="danger")
    kb.adjust(*([1] * lead), 3, 3, 3, *([1] * (3 if active else 2)))
    return "\n".join(lines), kb.as_markup()


@router.callback_query(CarCB.filter(F.action == "del"))
async def car_delete_ask(call: CallbackQuery, callback_data: CarCB, lang: str):
    car = await fetchone("SELECT * FROM cars WHERE id = ?", (callback_data.id,))
    if not car or car["status"] == "archived":
        return await call.answer(tr(lang, "Машина не найдена", "Mashina topilmadi"), show_alert=True)
    kb = InlineKeyboardBuilder()
    kb.button(text=tr(lang, "🗑 Да, удалить", "🗑 Ha, o'chirish"), callback_data=CarCB(action="delok", id=car["id"]), style="danger")
    kb.button(text=tr(lang, "↩️ Нет", "↩️ Yo'q"), callback_data=CarCB(action="open", id=car["id"]))
    kb.adjust(2)
    await call.message.answer(tr(lang, f"Удалить <b>{escape(car['name'])}</b> ({escape(car['plate'])})?\n"
                                       "Клиенты больше не увидят её в каталоге. История аренд останется в отчётах.",
                                 f"<b>{escape(car['name'])}</b> ({escape(car['plate'])}) o'chirilsinmi?\n"
                                 "Mijozlar uni katalogda ko'rmaydi. Ijara tarixi hisobotlarda qoladi."),
                              reply_markup=kb.as_markup())
    await call.answer()


@router.callback_query(CarCB.filter(F.action == "delok"))
async def car_delete(call: CallbackQuery, callback_data: CarCB, lang: str):
    try:
        msg = await services.delete_car(callback_data.id, lang)
    except services.ServiceError as e:
        return await call.answer(str(e), show_alert=True)
    with suppress(TelegramBadRequest):
        await call.message.edit_text(escape(msg))
    await call.answer()
    text, kb = await cars_list(lang)
    await call.message.answer(text, reply_markup=kb)


@router.callback_query(CarCB.filter(F.action == "open"))
async def open_car(call: CallbackQuery, callback_data: CarCB, lang: str):
    text, kb = await car_card(callback_data.id, lang)
    if text:
        await call.message.answer(text, reply_markup=kb)
    await call.answer()


@router.callback_query(CarCB.filter(F.action == "status"))
async def change_status(call: CallbackQuery, callback_data: CarCB, lang: str):
    try:
        msg = await services.set_car_status(callback_data.id, callback_data.value, lang=lang)
    except services.ServiceError as e:
        return await call.answer(str(e), show_alert=True)
    text, kb = await car_card(callback_data.id, lang)
    await call.message.edit_text(text, reply_markup=kb)
    await call.answer(msg)


# ---------- Даты документов ----------
@router.callback_query(CarCB.filter(F.action == "date"))
async def date_start(call: CallbackQuery, callback_data: CarCB, state: FSMContext, lang: str):
    if callback_data.value not in DOC_FIELDS:
        return await call.answer()
    await state.set_state(CarDate.value)
    await state.update_data(car_id=callback_data.id, field=callback_data.value)
    await call.message.answer(
        lbl(DOC_FIELDS, callback_data.value, lang)
        + tr(lang, ": до какой даты?\nНапишите в формате <code>ДД.ММ.ГГГГ</code>",
             ": qaysi sanagacha?\n<code>KK.OO.YYYY</code> formatida yozing"),
        reply_markup=cancel_kb(lang))
    await call.answer()


@router.message(CarDate.value, TEXT_INPUT)
async def date_save(message: Message, state: FSMContext, lang: str):
    value = parse_date(message.text)
    if not value:
        return await message.answer(tr(lang, "Не понял дату. Пример: <code>15.03.2027</code>",
                                       "Sana tushunarsiz. Misol: <code>15.03.2027</code>"))
    data = await state.get_data()
    field = data["field"]
    if field not in DOC_FIELDS:  # защита от подстановки в SQL
        return await state.clear()
    await execute(f"UPDATE cars SET {field} = ? WHERE id = ?", (value, data["car_id"]))
    await state.clear()
    text, kb = await car_card(data["car_id"], lang)
    await message.answer(tr(lang, "✅ Сохранено\n\n", "✅ Saqlandi\n\n") + text, reply_markup=kb)


# ---------- Добавление машины ----------
@router.callback_query(CarCB.filter(F.action == "add"))
async def add_start(call: CallbackQuery, state: FSMContext, lang: str):
    await state.set_state(AddCar.name)
    await call.message.answer(tr(lang, "Название машины? Например: <code>Chevrolet Cobalt белый</code>",
                                 "Mashina nomi? Masalan: <code>Chevrolet Cobalt oq</code>"), reply_markup=cancel_kb(lang))
    await call.answer()


@router.message(AddCar.name, TEXT_INPUT)
async def add_name(message: Message, state: FSMContext, lang: str):
    await state.update_data(name=message.text.strip()[:100])
    await state.set_state(AddCar.plate)
    await message.answer(tr(lang, "Госномер? Например: <code>01 A 123 BC</code>",
                            "Davlat raqami? Masalan: <code>01 A 123 BC</code>"), reply_markup=cancel_kb(lang))


def colors_kb(lang: str, car_id: int = 0):
    kb = InlineKeyboardBuilder()
    for code in CAR_COLORS:
        kb.button(text=lbl(CAR_COLORS, code, lang), callback_data=CarCB(action="setcolor", id=car_id, value=code))
    if not car_id:
        kb.button(text=tr(lang, "➡️ Пропустить", "➡️ O'tkazib yuborish"), callback_data=CarCB(action="setcolor", value="-"))
    kb.adjust(3)
    return kb.as_markup()


@router.message(AddCar.plate, TEXT_INPUT)
async def add_plate(message: Message, state: FSMContext, lang: str):
    await state.update_data(plate=message.text.strip().upper()[:20])
    await state.set_state(AddCar.color)
    await message.answer(tr(lang, "Цвет машины?", "Mashina rangi?"), reply_markup=colors_kb(lang))


@router.callback_query(CarCB.filter(F.action == "setcolor"), AddCar.color)
async def add_color(call: CallbackQuery, callback_data: CarCB, state: FSMContext, lang: str):
    color = callback_data.value if callback_data.value in CAR_COLORS else None
    await state.update_data(color=color)
    await state.set_state(AddCar.price)
    with suppress(TelegramBadRequest):
        await call.message.edit_text(tr(lang, "Цвет: ", "Rangi: ") + (lbl(CAR_COLORS, color, lang) if color else "—"))
    await call.answer()
    message = call.message
    await message.answer(tr(lang, "Цена за сутки ($)? Например: <code>35</code>\n"
                                  "Если посуточно не сдаёте — напишите <code>0</code>. Цену за месяц и договорную "
                                  "включите потом в карточке машины.",
                            "Bir kunlik narx ($)? Masalan: <code>35</code>\n"
                            "Kunlik bermasangiz — <code>0</code> yozing. Oylik narx va kelishilgan narxni "
                            "keyin mashina kartasida yoqasiz."), reply_markup=cancel_kb(lang))


@router.message(AddCar.price, TEXT_INPUT)
async def add_price(message: Message, state: FSMContext, lang: str):
    price = parse_amount(message.text)
    if price is None:
        return await message.answer(tr(lang, "Введите цену цифрами, например <code>35</code> или <code>0</code>",
                                       "Narxni raqam bilan kiriting, masalan <code>35</code> yoki <code>0</code>"))
    await state.update_data(price=price)
    await state.set_state(AddCar.deposit)
    await message.answer(tr(lang, "Залог ($)? Если без залога — напишите <code>0</code>",
                            "Garov ($)? Garovsiz bo'lsa — <code>0</code> yozing"), reply_markup=cancel_kb(lang))


@router.message(AddCar.deposit, TEXT_INPUT)
async def add_deposit(message: Message, state: FSMContext, lang: str):
    deposit = parse_amount(message.text)
    if deposit is None:
        return await message.answer(tr(lang, "Введите сумму цифрами или <code>0</code>",
                                       "Summani raqam bilan yoki <code>0</code> kiriting"))
    data = await state.get_data()
    car_id = await execute(
        "INSERT INTO cars (name, plate, color, price_per_day, deposit, status, created_at) VALUES (?, ?, ?, ?, ?, 'free', ?)",
        (data["name"], data["plate"], data.get("color"), data["price"], deposit, now_str()))
    await state.clear()
    text, kb = await car_card(car_id, lang)
    await message.answer(
        tr(lang, "✅ Машина добавлена! Добавьте фото, описание и коробку — их увидят клиенты. "
                 "Укажите даты страховки, техосмотра и ТО — бот будет напоминать.\n\n",
           "✅ Mashina qo'shildi! Rasm, tavsif va uzatmalar qutisini qo'shing — ularni mijozlar ko'radi. "
           "Sug'urta, texnik ko'rik va texxizmat sanalarini kiriting — bot eslatib turadi.\n\n") + text,
        reply_markup=kb)


# ---------- Цвет, коробка, фото, описание ----------
@router.callback_query(CarCB.filter(F.action == "color"))
async def color_menu(call: CallbackQuery, callback_data: CarCB, lang: str):
    await call.message.answer(tr(lang, "Выберите цвет машины:", "Mashina rangini tanlang:"),
                              reply_markup=colors_kb(lang, callback_data.id))
    await call.answer()


@router.callback_query(CarCB.filter(F.action == "setcolor"))
async def set_color(call: CallbackQuery, callback_data: CarCB, lang: str):
    if callback_data.value not in CAR_COLORS or not callback_data.id:
        return await call.answer()
    await execute("UPDATE cars SET color = ? WHERE id = ?", (callback_data.value, callback_data.id))
    text, kb = await car_card(callback_data.id, lang)
    with suppress(TelegramBadRequest):
        await call.message.edit_text(text, reply_markup=kb)
    await call.answer(f"🎨 {lbl(CAR_COLORS, callback_data.value, lang)}")
@router.callback_query(CarCB.filter(F.action == "trans"))
async def set_transmission(call: CallbackQuery, callback_data: CarCB, lang: str):
    if callback_data.value not in TRANSMISSION:
        return await call.answer()
    await execute("UPDATE cars SET transmission = ? WHERE id = ?", (callback_data.value, callback_data.id))
    text, kb = await car_card(callback_data.id, lang)
    await call.message.edit_text(text, reply_markup=kb)
    await call.answer(f"{tr(lang, 'Коробка', 'Uzatmalar qutisi')}: {lbl(TRANSMISSION, callback_data.value, lang)}")


@router.callback_query(CarCB.filter(F.action == "photo"))
async def photo_start(call: CallbackQuery, callback_data: CarCB, state: FSMContext, lang: str):
    await state.set_state(CarPhoto.photo)
    await state.update_data(car_id=callback_data.id)
    await call.message.answer(tr(lang, "Пришлите одно фото машины — его увидят клиенты в каталоге.",
                                 "Mashinaning bitta rasmini yuboring — uni mijozlar katalogda ko'radi."),
                              reply_markup=cancel_kb(lang))
    await call.answer()


@router.message(CarPhoto.photo, F.photo)
async def photo_save(message: Message, state: FSMContext, bot: Bot, lang: str):
    data = await state.get_data()
    os.makedirs(os.path.join(FILES_DIR, "cars"), exist_ok=True)
    path = os.path.join(FILES_DIR, "cars", f"{data['car_id']}.jpg")
    await bot.download(message.photo[-1], destination=path)
    await asyncio.to_thread(carimg.shrink_photo, path)
    await execute("UPDATE cars SET photo = ? WHERE id = ?", (path, data["car_id"]))
    await state.clear()
    text, kb = await car_card(data["car_id"], lang)
    await message.answer(tr(lang, "✅ Фото сохранено\n\n", "✅ Rasm saqlandi\n\n") + text, reply_markup=kb)


@router.message(CarPhoto.photo, TEXT_INPUT)
async def photo_wrong(message: Message, lang: str):
    await message.answer(tr(lang, "Нужна фотография (не файл). Или нажмите «Отмена».",
                            "Rasm kerak (fayl emas). Yoki «Bekor qilish» ni bosing."))


@router.callback_query(CarCB.filter(F.action == "desc"))
async def desc_start(call: CallbackQuery, callback_data: CarCB, state: FSMContext, lang: str):
    await state.set_state(CarDesc.text)
    await state.update_data(car_id=callback_data.id)
    await call.message.answer(
        tr(lang, "Напишите описание для клиентов. Например:\n<code>2023 год, кондиционер, расход 7 л/100 км, 5 мест</code>",
           "Mijozlar uchun tavsif yozing. Masalan:\n<code>2023-yil, konditsioner, 100 km ga 7 l, 5 o'rin</code>"),
        reply_markup=cancel_kb(lang))
    await call.answer()


@router.message(CarDesc.text, TEXT_INPUT)
async def desc_save(message: Message, state: FSMContext, lang: str):
    data = await state.get_data()
    await execute("UPDATE cars SET description = ? WHERE id = ?", (message.text.strip()[:500], data["car_id"]))
    await state.clear()
    text, kb = await car_card(data["car_id"], lang)
    await message.answer(tr(lang, "✅ Описание сохранено\n\n", "✅ Tavsif saqlandi\n\n") + text, reply_markup=kb)


# ---------- Цены: за сутки, за месяц, договорная ----------
@router.callback_query(CarCB.filter(F.action == "price"))
async def price_start(call: CallbackQuery, callback_data: CarCB, state: FSMContext, lang: str):
    if callback_data.value not in ("day", "month"):
        return await call.answer()
    await state.set_state(CarPrice.value)
    await state.update_data(car_id=callback_data.id, field=callback_data.value)
    what = tr(lang, "за сутки", "kunlik") if callback_data.value == "day" else tr(lang, "за месяц", "oylik")
    await call.message.answer(
        tr(lang, f"Цена {what} ($)? Например <code>700</code>.\n<code>0</code> — не сдавать так.",
           f"{what.capitalize()} narx ($)? Masalan <code>700</code>.\n<code>0</code> — bunday bermaslik."),
        reply_markup=cancel_kb(lang))
    await call.answer()


@router.message(CarPrice.value, TEXT_INPUT)
async def price_save(message: Message, state: FSMContext, lang: str):
    value = parse_amount(message.text)
    if value is None:
        return await message.answer(tr(lang, "Введите сумму цифрами или <code>0</code>",
                                       "Summani raqam bilan yoki <code>0</code> kiriting"))
    data = await state.get_data()
    column = {"day": "price_per_day", "month": "price_per_month"}.get(data["field"])
    if not column:
        return await state.clear()
    await execute(f"UPDATE cars SET {column} = ? WHERE id = ?", (value, data["car_id"]))
    await state.clear()
    text, kb = await car_card(data["car_id"], lang)
    await message.answer(tr(lang, "✅ Цена сохранена\n\n", "✅ Narx saqlandi\n\n") + text, reply_markup=kb)


@router.callback_query(CarCB.filter(F.action == "nego"))
async def toggle_negotiable(call: CallbackQuery, callback_data: CarCB, lang: str):
    await execute("UPDATE cars SET price_negotiable = 1 - price_negotiable WHERE id = ?", (callback_data.id,))
    text, kb = await car_card(callback_data.id, lang)
    await call.message.edit_text(text, reply_markup=kb)
    await call.answer(tr(lang, "Сохранено", "Saqlandi"))
