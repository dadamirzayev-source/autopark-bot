import os
from contextlib import suppress
from html import escape

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, FSInputFile, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from config import ADMIN_IDS
from datetime import date, timedelta

from db import execute, fetchone, find_bookings, find_conflict, get_booking
from notify import send_to_client
from utils import booking_card, cut, d, dm, money, short_name, today, tomorrow

from .keyboards import BTN_BOOKINGS, BookingCB, ExtCB, MenuCB, booking_kb, bookings_menu_kb

router = Router()


# ---------- Вспомогательное ----------
async def send_booking_card(bot: Bot, chat_id: int, booking_id: int, header: str = ""):
    b = await get_booking(booking_id)
    if b:
        await bot.send_message(chat_id, header + booking_card(b), reply_markup=booking_kb(b))


async def refresh_card(call: CallbackQuery, booking_id: int):
    b = await get_booking(booking_id)
    if b:
        with suppress(TelegramBadRequest):
            await call.message.edit_text(booking_card(b), reply_markup=booking_kb(b))


async def notify_admins_new_booking(admin_bot: Bot, booking_id: int):
    """Вызывается клиентским ботом, когда клиент оформил бронь."""
    for admin_id in ADMIN_IDS:
        with suppress(Exception):
            await send_booking_card(admin_bot, admin_id, booking_id, header="🔔 <b>Новая бронь!</b>\n\n")


async def car_conflict(b: dict) -> dict | None:
    """Есть ли у этой машины другая бронь на пересекающиеся даты."""
    return await find_conflict(b["car_id"], b["start_date"], b["end_date"], b["id"])


def booking_button_text(b: dict, icon: str = "") -> str:
    text = (f"{icon} #{b['id']} {b['car_name']} · {short_name(b['full_name'])} · "
            f"{dm(b['start_date'])}–{dm(b['end_date'])}")
    return cut(text.strip())


# ---------- Меню броней ----------
@router.message(F.text == BTN_BOOKINGS)
async def bookings_menu(message: Message, state: FSMContext):
    await state.clear()
    t = today().isoformat()
    new = await fetchone("SELECT COUNT(*) AS n FROM bookings WHERE status = 'pending'")
    overdue = await fetchone(
        "SELECT COUNT(*) AS n FROM bookings WHERE status = 'active' AND end_date < ?", (t,)
    )
    await message.answer(
        "<b>📋 Брони</b>\nЧто показать?",
        reply_markup=bookings_menu_kb(new["n"], overdue["n"]),
    )


@router.callback_query(MenuCB.filter(F.section == "bk"))
async def bookings_list(call: CallbackQuery, callback_data: MenuCB):
    view = callback_data.view
    ts = today().isoformat()

    if view == "new":
        title = "🆕 Новые брони (ждут ответа)"
        sections = [("", "", await find_bookings("b.status = 'pending'"))]
    elif view in ("today", "tomorrow"):
        day = ts if view == "today" else tomorrow().isoformat()
        title = f"📅 {'Сегодня' if view == 'today' else 'Завтра'}, {d(day)}"
        sections = [
            ("⬆️ Выдать машину", "⬆️",
             await find_bookings("b.status = 'confirmed' AND b.start_date = ?", (day,))),
            ("⬇️ Принять обратно", "⬇️",
             await find_bookings("b.status = 'active' AND b.end_date = ?", (day,))),
        ]
    elif view == "active":
        title = "🔑 Сейчас в аренде"
        sections = [("", "", await find_bookings("b.status = 'active'", order="b.end_date"))]
    elif view == "upcoming":
        title = "🗓 Предстоящие (подтверждённые)"
        sections = [("", "", await find_bookings(
            "b.status = 'confirmed' AND b.start_date >= ?", (ts,)))]
    else:  # overdue
        title = "⏰ Просрочки возврата"
        sections = [("", "", await find_bookings(
            "b.status = 'active' AND b.end_date < ?", (ts,), order="b.end_date"))]

    kb = InlineKeyboardBuilder()
    lines = [f"<b>{title}</b>"]
    total = 0
    for label, icon, rows in sections:
        total += len(rows)
        if label:
            lines.append(f"{label}: {len(rows)}")
        for b in rows[:30]:
            kb.button(text=booking_button_text(b, icon), callback_data=BookingCB(action="open", id=b["id"]))
    if total == 0:
        lines.append("\nНичего нет 👌")
    else:
        lines.append("\nНажмите на бронь, чтобы открыть:")
    kb.adjust(1)
    await call.message.answer("\n".join(lines), reply_markup=kb.as_markup())
    await call.answer()


@router.callback_query(BookingCB.filter(F.action == "open"))
async def open_booking(call: CallbackQuery, callback_data: BookingCB, bot: Bot):
    await send_booking_card(bot, call.message.chat.id, callback_data.id)
    await call.answer()


# ---------- Действия с бронью ----------
@router.callback_query(BookingCB.filter(F.action == "accept"))
async def accept(call: CallbackQuery, callback_data: BookingCB):
    b = await get_booking(callback_data.id)
    if not b or b["status"] != "pending":
        return await call.answer("Эта бронь уже обработана", show_alert=True)
    conflict = await car_conflict(b)
    if conflict:
        return await call.answer(
            f"Машина уже занята бронью #{conflict['id']} "
            f"({d(conflict['start_date'])} — {d(conflict['end_date'])}). "
            "Отклоните эту бронь или предложите клиенту другую машину.",
            show_alert=True,
        )
    await execute("UPDATE bookings SET status = 'confirmed' WHERE id = ?", (b["id"],))
    await send_to_client(
        b["tg_id"],
        f"✅ Ваша бронь #{b['id']} подтверждена!\n\n"
        f"🚗 {escape(b['car_name'])}\n📅 {d(b['start_date'])} — {d(b['end_date'])}\n"
        f"💵 Сумма: {money(b['total_price'])}"
        + (f"\n🔒 Залог: {money(b['deposit'])}" if b["deposit"] else "")
        + "\n\nОплата при получении машины (наличные или перевод на карту).",
    )
    await refresh_card(call, b["id"])
    await call.answer("Бронь подтверждена, клиенту отправлено уведомление")


@router.callback_query(BookingCB.filter(F.action == "reject"))
async def reject(call: CallbackQuery, callback_data: BookingCB):
    b = await get_booking(callback_data.id)
    if not b or b["status"] != "pending":
        return await call.answer("Эта бронь уже обработана", show_alert=True)
    await execute("UPDATE bookings SET status = 'rejected' WHERE id = ?", (b["id"],))
    await send_to_client(
        b["tg_id"],
        f"😔 К сожалению, бронь #{b['id']} ({escape(b['car_name'])}, "
        f"{d(b['start_date'])} — {d(b['end_date'])}) не подтверждена.\n"
        "Выберите другие даты или машину, либо свяжитесь с владельцем.",
    )
    await refresh_card(call, b["id"])
    await call.answer("Бронь отклонена")


@router.callback_query(BookingCB.filter(F.action == "cancel"))
async def cancel_booking(call: CallbackQuery, callback_data: BookingCB):
    b = await get_booking(callback_data.id)
    if not b or b["status"] != "confirmed":
        return await call.answer("Отменить можно только подтверждённую бронь", show_alert=True)
    await execute("UPDATE bookings SET status = 'cancelled' WHERE id = ?", (b["id"],))
    await send_to_client(b["tg_id"], f"🚫 Бронь #{b['id']} ({escape(b['car_name'])}) отменена.")
    await refresh_card(call, b["id"])
    await call.answer("Бронь отменена")


@router.callback_query(BookingCB.filter(F.action == "issue"))
async def issue(call: CallbackQuery, callback_data: BookingCB):
    b = await get_booking(callback_data.id)
    if not b or b["status"] != "confirmed":
        return await call.answer("Выдать можно только подтверждённую бронь", show_alert=True)
    busy = await fetchone(
        "SELECT id FROM bookings WHERE car_id = ? AND status = 'active' AND id != ?",
        (b["car_id"], b["id"]),
    )
    if busy:
        return await call.answer(
            f"Машина ещё не возвращена по брони #{busy['id']}. Сначала отметьте возврат.",
            show_alert=True,
        )
    await execute("UPDATE bookings SET status = 'active' WHERE id = ?", (b["id"],))
    await execute("UPDATE cars SET status = 'rented' WHERE id = ?", (b["car_id"],))
    await send_to_client(
        b["tg_id"],
        f"🔑 Машина {escape(b['car_name'])} выдана. Счастливого пути!\n"
        f"Вернуть нужно {d(b['end_date'])}.",
    )
    await refresh_card(call, b["id"])
    debt = b["total_price"] - b["paid"]
    if debt > 0:
        await call.answer(f"Машина выдана. Внимание: не оплачено {money(debt)}", show_alert=True)
    else:
        await call.answer("Машина выдана")


@router.callback_query(BookingCB.filter(F.action == "return"))
async def returned(call: CallbackQuery, callback_data: BookingCB):
    b = await get_booking(callback_data.id)
    if not b or b["status"] != "active":
        return await call.answer("Эта бронь не в аренде", show_alert=True)
    await execute("UPDATE bookings SET status = 'completed' WHERE id = ?", (b["id"],))
    await execute(
        "UPDATE cars SET status = 'free' WHERE id = ? AND status = 'rented'", (b["car_id"],)
    )
    await send_to_client(b["tg_id"], "🏁 Спасибо, что выбрали нас! Будем рады видеть вас снова.")
    await refresh_card(call, b["id"])

    notes = []
    debt = b["total_price"] - b["paid"]
    if debt > 0:
        notes.append(f"не оплачено {money(debt)}")
    if b["deposit_status"] == "held":
        notes.append(f"не забудьте вернуть залог {money(b['deposit_held'])}")
    if notes:
        await call.answer("Машина принята. Внимание: " + "; ".join(notes), show_alert=True)
    else:
        await call.answer("Машина принята, аренда завершена")


@router.callback_query(BookingCB.filter(F.action == "docs"))
async def docs(call: CallbackQuery, callback_data: BookingCB):
    b = await get_booking(callback_data.id)
    if not b:
        return await call.answer()
    missing = []
    for label, path in (("Паспорт", b["passport_photo"]), ("Права", b["license_photo"])):
        if path and os.path.exists(path):
            await call.message.answer_photo(
                FSInputFile(path), caption=f"{label} — {escape(b['full_name'])}"
            )
        else:
            missing.append(label)
    if missing:
        await call.message.answer("Не загружено: " + ", ".join(missing))
    await call.answer()


# ---------- Продление аренды (запрос приходит из клиентского бота) ----------
@router.callback_query(ExtCB.filter(F.action == "ok"))
async def extension_ok(call: CallbackQuery, callback_data: ExtCB):
    b = await get_booking(callback_data.id)
    if not b or b["status"] != "active":
        return await call.answer("Аренда уже не активна", show_alert=True)
    days = callback_data.days
    new_end = (date.fromisoformat(b["end_date"]) + timedelta(days=days)).isoformat()
    conflict = await find_conflict(b["car_id"], b["end_date"], new_end, b["id"])
    if conflict:
        return await call.answer(
            f"Нельзя: машина забронирована с {d(conflict['start_date'])} (бронь #{conflict['id']})",
            show_alert=True,
        )
    car = await fetchone("SELECT price_per_day FROM cars WHERE id = ?", (b["car_id"],))
    extra = car["price_per_day"] * days
    await execute(
        "UPDATE bookings SET end_date = ?, total_price = total_price + ? WHERE id = ?",
        (new_end, extra, b["id"]),
    )
    await send_to_client(
        b["tg_id"],
        f"✅ Аренда продлена до {d(new_end)}.\nДоплата: {money(extra)} — при встрече с владельцем.",
    )
    b = await get_booking(b["id"])
    with suppress(TelegramBadRequest):
        await call.message.edit_text(
            f"✅ Продлено на {days} дн. (+{money(extra)})\n\n" + booking_card(b),
            reply_markup=booking_kb(b),
        )
    await call.answer("Аренда продлена")


@router.callback_query(ExtCB.filter(F.action == "no"))
async def extension_no(call: CallbackQuery, callback_data: ExtCB):
    b = await get_booking(callback_data.id)
    if b:
        await send_to_client(
            b["tg_id"],
            f"😔 Продлить аренду {escape(b['car_name'])} не получится. "
            f"Пожалуйста, верните машину {d(b['end_date'])}.",
        )
    with suppress(TelegramBadRequest):
        await call.message.edit_text(call.message.html_text + "\n\n❌ <b>Отказано</b>")
    await call.answer("Клиенту отправлен отказ")
