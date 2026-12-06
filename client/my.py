"""Мои брони: статус, отмена заявки, продление аренды."""
from contextlib import suppress
from datetime import date, timedelta
from html import escape

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from admin.keyboards import BookingCB, ExtCB
from config import ADMIN_IDS
from db import execute, fetchone, find_bookings, get_booking
from utils import BOOKING_STATUS, d, money, rent_days

from .dates import busy_ranges
from .keyboards import BTN_MY, MyCB

router = Router()

CLIENT_STATUS = {**BOOKING_STATUS, "pending": "⏳ Ждёт подтверждения"}


def client_card(b: dict) -> str:
    lines = [
        f"<b>Бронь #{b['id']}</b> — {CLIENT_STATUS.get(b['status'], b['status'])}",
        f"🚗 {escape(b['car_name'])}",
        f"📅 {d(b['start_date'])} — {d(b['end_date'])} ({rent_days(b['start_date'], b['end_date'])} сут.)",
        f"💵 Сумма: {money(b['total_price'])}",
    ]
    left = b["total_price"] - b["paid"]
    if b["paid"]:
        lines.append(f"✅ Оплачено: {money(b['paid'])}")
    if left > 0 and b["status"] in ("pending", "confirmed", "active", "completed"):
        lines.append(f"💳 К оплате: {money(left)}")
    if b["deposit"] and b["status"] in ("pending", "confirmed", "active"):
        lines.append(f"🔒 Залог: {money(b['deposit'])}")
    return "\n".join(lines)


async def _own_booking(call: CallbackQuery, booking_id: int) -> dict | None:
    b = await get_booking(booking_id)
    if not b or b["tg_id"] != call.from_user.id:
        await call.answer("Бронь не найдена", show_alert=True)
        return None
    return b


@router.message(F.text == BTN_MY)
async def my_bookings(message: Message, state: FSMContext):
    await state.clear()
    client = await fetchone("SELECT id FROM clients WHERE tg_id = ?", (message.from_user.id,))
    rows = await find_bookings("b.client_id = ?", (client["id"],), order="b.id DESC") if client else []
    current = [b for b in rows if b["status"] in ("pending", "confirmed", "active")]
    history = [b for b in rows if b["status"] not in ("pending", "confirmed", "active")][:5]

    if not rows:
        return await message.answer("У вас пока нет броней. Нажмите «🚗 Выбрать машину».")

    for b in current:
        kb = InlineKeyboardBuilder()
        if b["status"] == "pending":
            kb.button(text="🚫 Отменить заявку", callback_data=MyCB(action="cancel", id=b["id"]))
        if b["status"] == "active":
            kb.button(text="➕ Продлить аренду", callback_data=MyCB(action="ext", id=b["id"]))
        await message.answer(client_card(b), reply_markup=kb.as_markup() if b["status"] in ("pending", "active") else None)

    if history:
        lines = ["<b>История</b>"]
        for b in history:
            lines.append(f"#{b['id']} {escape(b['car_name'])}, {d(b['start_date'])} — {d(b['end_date'])} · "
                         f"{CLIENT_STATUS[b['status']]}")
        await message.answer("\n".join(lines))
    elif not current:
        await message.answer("Активных броней нет.")


@router.callback_query(MyCB.filter(F.action == "cancel"))
async def cancel_request(call: CallbackQuery, callback_data: MyCB, admin_bot: Bot):
    b = await _own_booking(call, callback_data.id)
    if not b:
        return
    if b["status"] != "pending":
        return await call.answer("Заявку уже обработали. Для отмены свяжитесь с владельцем.", show_alert=True)
    await execute("UPDATE bookings SET status = 'cancelled' WHERE id = ?", (b["id"],))
    await call.message.edit_text(f"🚫 Заявка #{b['id']} отменена.")
    await call.answer()

    kb = InlineKeyboardBuilder()
    kb.button(text="📄 Открыть", callback_data=BookingCB(action="open", id=b["id"]))
    for admin_id in ADMIN_IDS:
        with suppress(Exception):
            await admin_bot.send_message(
                admin_id,
                f"🚫 Клиент {escape(b['full_name'])} отменил заявку #{b['id']} "
                f"({escape(b['car_name'])}, {d(b['start_date'])} — {d(b['end_date'])})",
                reply_markup=kb.as_markup(),
            )


@router.callback_query(MyCB.filter(F.action == "ext"))
async def extend_ask(call: CallbackQuery, callback_data: MyCB):
    b = await _own_booking(call, callback_data.id)
    if not b:
        return
    if b["status"] != "active":
        return await call.answer("Продлить можно только текущую аренду", show_alert=True)
    kb = InlineKeyboardBuilder()
    for days in (1, 2, 3, 5, 7):
        kb.button(text=f"+{days} дн.", callback_data=MyCB(action="extdays", id=b["id"], days=days))
    kb.adjust(5)
    await call.message.answer(
        f"На сколько дней продлить? Сейчас возврат {d(b['end_date'])}.", reply_markup=kb.as_markup()
    )
    await call.answer()


@router.callback_query(MyCB.filter(F.action == "extdays"))
async def extend_request(call: CallbackQuery, callback_data: MyCB, admin_bot: Bot):
    b = await _own_booking(call, callback_data.id)
    if not b or b["status"] != "active":
        return await call.answer("Продлить можно только текущую аренду", show_alert=True)
    days = callback_data.days
    old_end = date.fromisoformat(b["end_date"])
    new_end = old_end + timedelta(days=days)

    ranges = await busy_ranges(b["car_id"], exclude_id=b["id"])
    blocking = [s for s, e in ranges if s < new_end and e > old_end]
    if blocking:
        first = min(blocking)
        max_days = (first - old_end).days
        msg = f"😔 С {d(first.isoformat())} машина уже забронирована."
        msg += f" Можно продлить максимум на {max_days} дн." if max_days > 0 else " Продлить не получится."
        return await call.message.edit_text(msg)

    car = await fetchone("SELECT price_per_day FROM cars WHERE id = ?", (b["car_id"],))
    extra = car["price_per_day"] * days

    kb = InlineKeyboardBuilder()
    kb.button(text="✅ Продлить", callback_data=ExtCB(action="ok", id=b["id"], days=days))
    kb.button(text="❌ Отказать", callback_data=ExtCB(action="no", id=b["id"], days=days))
    kb.adjust(2)
    for admin_id in ADMIN_IDS:
        with suppress(Exception):
            await admin_bot.send_message(
                admin_id,
                f"➕ <b>Запрос на продление</b>\n\n"
                f"Бронь #{b['id']} · {escape(b['car_name'])}\n"
                f"👤 {escape(b['full_name'])}, {escape(b['phone'] or '—')}\n"
                f"📅 Возврат: {d(b['end_date'])} → <b>{d(new_end.isoformat())}</b> (+{days} дн.)\n"
                f"💵 Доплата: {money(extra)}",
                reply_markup=kb.as_markup(),
            )
    await call.message.edit_text(
        f"⏳ Запрос на продление до {d(new_end.isoformat())} отправлен владельцу.\n"
        f"Доплата составит {money(extra)}. Ответ придёт сюда."
    )
    await call.answer()
