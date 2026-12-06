import os
from html import escape

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from db import execute, fetchall, fetchone
from config import FILES_DIR
from utils import (CAR_STATUS, DOC_FIELDS, TRANSMISSION, cut, d, doc_warnings, money, now_str,
                   parse_amount, parse_date)

from .keyboards import BTN_CARS, CANCEL, MENU_TEXTS, BookingCB, CarCB, cancel_kb

router = Router()

TEXT_INPUT = F.text & ~F.text.in_(MENU_TEXTS)


class AddCar(StatesGroup):
    name = State()
    plate = State()
    price = State()
    deposit = State()


class CarDate(StatesGroup):
    value = State()


class CarPhoto(StatesGroup):
    photo = State()


class CarDesc(StatesGroup):
    text = State()


STATUS_ICON = {"free": "🟢", "rented": "🔵", "repair": "🔧"}


# ---------- Список машин ----------
async def cars_list(only_free: bool = False):
    where = "WHERE status = 'free'" if only_free else ""
    cars = await fetchall(f"SELECT * FROM cars {where} ORDER BY status, name")
    counts = await fetchall("SELECT status, COUNT(*) AS n FROM cars GROUP BY status")
    c = {r["status"]: r["n"] for r in counts}

    text = (
        f"<b>🚗 Машины</b>\n"
        f"🟢 Свободно: {c.get('free', 0)}   🔵 В аренде: {c.get('rented', 0)}   "
        f"🔧 Ремонт: {c.get('repair', 0)}"
    )
    if only_free:
        text += "\n\nПоказаны только свободные:"

    kb = InlineKeyboardBuilder()
    for car in cars:
        warn = " ⚠️" if doc_warnings(car) else ""
        kb.button(
            text=cut(f"{STATUS_ICON.get(car['status'], '')} {car['name']} · {car['plate']}{warn}"),
            callback_data=CarCB(action="open", id=car["id"]),
        )
    if not only_free:
        kb.button(text="🟢 Только свободные", callback_data=CarCB(action="free"))
    kb.button(text="➕ Добавить машину", callback_data=CarCB(action="add"))
    kb.adjust(1)
    return text, kb.as_markup()


@router.message(F.text == BTN_CARS)
async def cars_menu(message: Message, state: FSMContext):
    await state.clear()
    text, kb = await cars_list()
    await message.answer(text, reply_markup=kb)


@router.callback_query(CarCB.filter(F.action == "free"))
async def cars_free(call: CallbackQuery):
    text, kb = await cars_list(only_free=True)
    await call.message.answer(text, reply_markup=kb)
    await call.answer()


# ---------- Карточка машины ----------
async def car_card(car_id: int):
    car = await fetchone("SELECT * FROM cars WHERE id = ?", (car_id,))
    if not car:
        return None, None
    lines = [
        f"<b>🚗 {escape(car['name'])}</b> · {escape(car['plate'])}",
        f"Статус: {CAR_STATUS.get(car['status'], car['status'])}",
        f"Цена: {money(car['price_per_day'])} / сутки",
        f"Залог: {money(car['deposit'])}",
        f"Коробка: {TRANSMISSION.get(car['transmission'] or '', 'не указана')}",
        f"Фото: {'есть ✅' if car['photo'] and os.path.exists(car['photo']) else 'нет ❗'}",
    ]
    if car["description"]:
        lines.append(f"Описание: {escape(car['description'])}")
    lines.append("")
    for field, label in DOC_FIELDS.items():
        lines.append(f"{label}: до {d(car[field])}")
    warnings = doc_warnings(car)
    if warnings:
        lines += [""] + warnings

    active = await fetchone(
        """SELECT b.id, b.end_date, cl.full_name, cl.phone FROM bookings b
           JOIN clients cl ON cl.id = b.client_id
           WHERE b.car_id = ? AND b.status = 'active'""",
        (car_id,),
    )
    if active:
        lines += ["", f"🔑 Сейчас у: {escape(active['full_name'])} ({escape(active['phone'] or '—')})",
                  f"Вернуть: {d(active['end_date'])}"]
    next_b = await fetchone(
        """SELECT start_date, end_date FROM bookings
           WHERE car_id = ? AND status = 'confirmed' ORDER BY start_date LIMIT 1""",
        (car_id,),
    )
    if next_b:
        lines.append(f"🗓 Следующая бронь: {d(next_b['start_date'])} — {d(next_b['end_date'])}")

    kb = InlineKeyboardBuilder()
    for status, label in CAR_STATUS.items():
        if status != car["status"]:
            kb.button(text=label, callback_data=CarCB(action="status", id=car_id, value=status))
    for field, label in DOC_FIELDS.items():
        kb.button(text=f"📅 {label}", callback_data=CarCB(action="date", id=car_id, value=field))
    kb.button(text="📷 Фото", callback_data=CarCB(action="photo", id=car_id))
    kb.button(text="✏️ Описание", callback_data=CarCB(action="desc", id=car_id))
    next_trans = "manual" if car["transmission"] == "auto" else "auto"
    kb.button(text=f"⚙️ → {TRANSMISSION[next_trans]}",
              callback_data=CarCB(action="trans", id=car_id, value=next_trans))
    if active:
        kb.button(text="📄 Открыть текущую аренду", callback_data=BookingCB(action="open", id=active["id"]))
    kb.adjust(2, 3, 3, 1)
    return "\n".join(lines), kb.as_markup()


@router.callback_query(CarCB.filter(F.action == "open"))
async def open_car(call: CallbackQuery, callback_data: CarCB):
    text, kb = await car_card(callback_data.id)
    if text:
        await call.message.answer(text, reply_markup=kb)
    await call.answer()


@router.callback_query(CarCB.filter(F.action == "status"))
async def change_status(call: CallbackQuery, callback_data: CarCB):
    if callback_data.value not in CAR_STATUS:
        return await call.answer()
    active = await fetchone(
        "SELECT id FROM bookings WHERE car_id = ? AND status = 'active'", (callback_data.id,)
    )
    await execute("UPDATE cars SET status = ? WHERE id = ?", (callback_data.value, callback_data.id))
    text, kb = await car_card(callback_data.id)
    await call.message.edit_text(text, reply_markup=kb)
    if active and callback_data.value != "rented":
        await call.answer(
            f"Статус изменён. Внимание: по брони #{active['id']} машина всё ещё числится в аренде.",
            show_alert=True,
        )
    else:
        await call.answer("Статус изменён")


# ---------- Даты документов ----------
@router.callback_query(CarCB.filter(F.action == "date"))
async def date_start(call: CallbackQuery, callback_data: CarCB, state: FSMContext):
    if callback_data.value not in DOC_FIELDS:
        return await call.answer()
    await state.set_state(CarDate.value)
    await state.update_data(car_id=callback_data.id, field=callback_data.value)
    await call.message.answer(
        f"{DOC_FIELDS[callback_data.value]}: до какой даты?\nНапишите в формате <code>ДД.ММ.ГГГГ</code>",
        reply_markup=cancel_kb(),
    )
    await call.answer()


@router.message(CarDate.value, TEXT_INPUT)
async def date_save(message: Message, state: FSMContext):
    value = parse_date(message.text)
    if not value:
        return await message.answer("Не понял дату. Пример: <code>15.03.2027</code>")
    data = await state.get_data()
    field = data["field"]
    if field not in DOC_FIELDS:  # защита от подстановки в SQL
        return await state.clear()
    await execute(f"UPDATE cars SET {field} = ? WHERE id = ?", (value, data["car_id"]))
    await state.clear()
    text, kb = await car_card(data["car_id"])
    await message.answer("✅ Сохранено\n\n" + text, reply_markup=kb)


# ---------- Добавление машины ----------
@router.callback_query(CarCB.filter(F.action == "add"))
async def add_start(call: CallbackQuery, state: FSMContext):
    await state.set_state(AddCar.name)
    await call.message.answer("Название машины? Например: <code>Chevrolet Cobalt белый</code>",
                              reply_markup=cancel_kb())
    await call.answer()


@router.message(AddCar.name, TEXT_INPUT)
async def add_name(message: Message, state: FSMContext):
    await state.update_data(name=message.text.strip()[:100])
    await state.set_state(AddCar.plate)
    await message.answer("Госномер? Например: <code>01 A 123 BC</code>", reply_markup=cancel_kb())


@router.message(AddCar.plate, TEXT_INPUT)
async def add_plate(message: Message, state: FSMContext):
    await state.update_data(plate=message.text.strip().upper()[:20])
    await state.set_state(AddCar.price)
    await message.answer("Цена за сутки (сум)? Например: <code>350000</code>", reply_markup=cancel_kb())


@router.message(AddCar.price, TEXT_INPUT)
async def add_price(message: Message, state: FSMContext):
    price = parse_amount(message.text)
    if not price:
        return await message.answer("Введите цену цифрами, например <code>350000</code>")
    await state.update_data(price=price)
    await state.set_state(AddCar.deposit)
    await message.answer("Залог (сум)? Если без залога — напишите <code>0</code>", reply_markup=cancel_kb())


@router.message(AddCar.deposit, TEXT_INPUT)
async def add_deposit(message: Message, state: FSMContext):
    deposit = parse_amount(message.text)
    if deposit is None:
        return await message.answer("Введите сумму цифрами или <code>0</code>")
    data = await state.get_data()
    car_id = await execute(
        "INSERT INTO cars (name, plate, price_per_day, deposit, status, created_at) "
        "VALUES (?, ?, ?, ?, 'free', ?)",
        (data["name"], data["plate"], data["price"], deposit, now_str()),
    )
    await state.clear()
    text, kb = await car_card(car_id)
    await message.answer(
        "✅ Машина добавлена! Добавьте фото, описание и коробку — их увидят клиенты. Укажите даты страховки, техосмотра и ТО — бот будет напоминать.\n\n" + text,
        reply_markup=kb,
    )


# ---------- Коробка, фото, описание ----------
@router.callback_query(CarCB.filter(F.action == "trans"))
async def set_transmission(call: CallbackQuery, callback_data: CarCB):
    if callback_data.value not in TRANSMISSION:
        return await call.answer()
    await execute("UPDATE cars SET transmission = ? WHERE id = ?", (callback_data.value, callback_data.id))
    text, kb = await car_card(callback_data.id)
    await call.message.edit_text(text, reply_markup=kb)
    await call.answer(f"Коробка: {TRANSMISSION[callback_data.value]}")


@router.callback_query(CarCB.filter(F.action == "photo"))
async def photo_start(call: CallbackQuery, callback_data: CarCB, state: FSMContext):
    await state.set_state(CarPhoto.photo)
    await state.update_data(car_id=callback_data.id)
    await call.message.answer("Пришлите одно фото машины — его увидят клиенты в каталоге.",
                              reply_markup=cancel_kb())
    await call.answer()


@router.message(CarPhoto.photo, F.photo)
async def photo_save(message: Message, state: FSMContext, bot: Bot):
    data = await state.get_data()
    os.makedirs(os.path.join(FILES_DIR, "cars"), exist_ok=True)
    path = os.path.join(FILES_DIR, "cars", f"{data['car_id']}.jpg")
    await bot.download(message.photo[-1], destination=path)
    await execute("UPDATE cars SET photo = ? WHERE id = ?", (path, data["car_id"]))
    await state.clear()
    text, kb = await car_card(data["car_id"])
    await message.answer("✅ Фото сохранено\n\n" + text, reply_markup=kb)


@router.message(CarPhoto.photo, TEXT_INPUT)
async def photo_wrong(message: Message):
    await message.answer("Нужна фотография (не файл). Или нажмите «Отмена».")


@router.callback_query(CarCB.filter(F.action == "desc"))
async def desc_start(call: CallbackQuery, callback_data: CarCB, state: FSMContext):
    await state.set_state(CarDesc.text)
    await state.update_data(car_id=callback_data.id)
    await call.message.answer(
        "Напишите описание для клиентов. Например:\n"
        "<code>2023 год, кондиционер, расход 7 л/100 км, 5 мест</code>",
        reply_markup=cancel_kb(),
    )
    await call.answer()


@router.message(CarDesc.text, TEXT_INPUT)
async def desc_save(message: Message, state: FSMContext):
    data = await state.get_data()
    await execute("UPDATE cars SET description = ? WHERE id = ?", (message.text.strip()[:500], data["car_id"]))
    await state.clear()
    text, kb = await car_card(data["car_id"])
    await message.answer("✅ Описание сохранено\n\n" + text, reply_markup=kb)
