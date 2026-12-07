import os
from contextlib import suppress
from html import escape

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, FSInputFile, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

import services
from config import ADMIN_IDS
from db import fetchone, find_bookings, get_booking
from i18n import both, lang_of, tr
from utils import booking_card, cut, d, dm, money, parse_amount, short_name, today, tomorrow, tariff_text

from .keyboards import BTN_BOOKINGS, MENU_TEXTS, BookingCB, ExtCB, MenuCB, booking_kb, bookings_menu_kb, cancel_kb

router = Router()


# ---------- Вспомогательное ----------
async def send_booking_card(bot: Bot, chat_id: int, booking_id: int, lang: str, header: str = ""):
    b = await get_booking(booking_id)
    if b:
        await bot.send_message(chat_id, header + booking_card(b, lang), reply_markup=booking_kb(b, lang))


async def refresh_card(call: CallbackQuery, booking_id: int, lang: str, header: str = ""):
    b = await get_booking(booking_id)
    if b:
        with suppress(TelegramBadRequest):
            await call.message.edit_text(header + booking_card(b, lang), reply_markup=booking_kb(b, lang))


async def notify_admins_new_booking(admin_bot: Bot, booking_id: int):
    """Вызывается клиентским ботом, когда клиент оформил бронь."""
    for admin_id in ADMIN_IDS:
        al = await lang_of(admin_id)
        with suppress(Exception):
            await send_booking_card(admin_bot, admin_id, booking_id, al,
                                    header=tr(al, "🔔 <b>Новая бронь!</b>\n\n", "🔔 <b>Yangi bron!</b>\n\n"))


def booking_button_text(b: dict, icon: str = "") -> str:
    text = (f"{icon} #{b['id']} {b['car_name']} · {short_name(b['full_name'])} · "
            f"{dm(b['start_date'])}–{dm(b['end_date'])}")
    return cut(text.strip())


async def _run(call: CallbackQuery, fn, booking_id: int, lang: str, *args):
    """Выполняет операцию и показывает результат; ошибки — во всплывающем окне."""
    try:
        msg = await fn(booking_id, *args, lang=lang)
    except services.ServiceError as e:
        await call.answer(str(e), show_alert=True)
        return None
    return msg


# ---------- Меню броней ----------
@router.message(F.text.in_(both(BTN_BOOKINGS)))
async def bookings_menu(message: Message, state: FSMContext, lang: str):
    await state.clear()
    t = today().isoformat()
    new = await fetchone("SELECT COUNT(*) AS n FROM bookings WHERE status = 'pending'")
    overdue = await fetchone("SELECT COUNT(*) AS n FROM bookings WHERE status = 'active' AND end_date < ?", (t,))
    await message.answer(tr(lang, "<b>📋 Брони</b>\nЧто показать?", "<b>📋 Bronlar</b>\nNimani ko'rsatay?"),
                         reply_markup=bookings_menu_kb(new["n"], overdue["n"], lang))


@router.callback_query(MenuCB.filter(F.section == "bk"))
async def bookings_list(call: CallbackQuery, callback_data: MenuCB, lang: str):
    view = callback_data.view
    ts = today().isoformat()

    if view == "new":
        title = tr(lang, "🆕 Новые брони (ждут ответа)", "🆕 Yangi bronlar (javob kutmoqda)")
        sections = [("", "", await find_bookings("b.status = 'pending'"))]
    elif view in ("today", "tomorrow"):
        day = ts if view == "today" else tomorrow().isoformat()
        title = f"📅 {tr(lang, 'Сегодня', 'Bugun') if view == 'today' else tr(lang, 'Завтра', 'Ertaga')}, {d(day)}"
        sections = [
            (tr(lang, "⬆️ Выдать машину", "⬆️ Mashina berish"), "⬆️",
             await find_bookings("b.status = 'confirmed' AND b.start_date = ?", (day,))),
            (tr(lang, "⬇️ Принять обратно", "⬇️ Qaytarib olish"), "⬇️",
             await find_bookings("b.status = 'active' AND b.end_date = ?", (day,))),
        ]
    elif view == "active":
        title = tr(lang, "🔑 Сейчас в аренде", "🔑 Hozir ijarada")
        sections = [("", "", await find_bookings("b.status = 'active'", order="b.end_date"))]
    elif view == "upcoming":
        title = tr(lang, "🗓 Предстоящие (подтверждённые)", "🗓 Kelgusi (tasdiqlangan)")
        sections = [("", "", await find_bookings("b.status = 'confirmed' AND b.start_date >= ?", (ts,)))]
    else:  # overdue
        title = tr(lang, "⏰ Просрочки возврата", "⏰ Qaytarish kechikkanlar")
        sections = [("", "", await find_bookings("b.status = 'active' AND b.end_date < ?", (ts,), order="b.end_date"))]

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
        lines.append(tr(lang, "\nНичего нет 👌", "\nHech narsa yo'q 👌"))
    else:
        lines.append(tr(lang, "\nНажмите на бронь, чтобы открыть:", "\nOchish uchun bronni bosing:"))
    kb.adjust(1)
    await call.message.answer("\n".join(lines), reply_markup=kb.as_markup())
    await call.answer()


@router.callback_query(BookingCB.filter(F.action == "open"))
async def open_booking(call: CallbackQuery, callback_data: BookingCB, bot: Bot, lang: str):
    await send_booking_card(bot, call.message.chat.id, callback_data.id, lang)
    await call.answer()


# ---------- Действия с бронью ----------
ACTIONS = {
    "accept": services.accept, "reject": services.reject, "cancel": services.cancel,
    "issue": services.issue, "return": services.return_car,
}


@router.callback_query(BookingCB.filter(F.action.in_(set(ACTIONS))))
async def booking_action(call: CallbackQuery, callback_data: BookingCB, lang: str):
    msg = await _run(call, ACTIONS[callback_data.action], callback_data.id, lang)
    if msg is None:
        return
    await refresh_card(call, callback_data.id, lang)
    long_msg = len(msg) > 60
    await call.answer(msg, show_alert=long_msg)


@router.callback_query(BookingCB.filter(F.action == "docs"))
async def docs(call: CallbackQuery, callback_data: BookingCB, lang: str):
    b = await get_booking(callback_data.id)
    if not b:
        return await call.answer()
    missing = []
    for label, path in ((tr(lang, "Паспорт", "Pasport"), b["passport_photo"]),
                        (tr(lang, "Права", "Guvohnoma"), b["license_photo"])):
        if path and os.path.exists(path):
            await call.message.answer_photo(FSInputFile(path), caption=f"{label} — {escape(b['full_name'])}")
        else:
            missing.append(label)
    if missing:
        await call.message.answer(tr(lang, "Не загружено: ", "Yuklanmagan: ") + ", ".join(missing))
    await call.answer()


# ---------- Продление аренды: Шавкат сам или по запросу клиента ----------
def _ext_options_kb(b: dict, lang: str):
    kb = InlineKeyboardBuilder()
    if b.get("rate_type") == "month":
        for m in (1, 2, 3):
            kb.button(text=f"+{m} {tr(lang, 'мес.', 'oy')}", callback_data=ExtCB(action="q", id=b["id"], days=0, months=m))
    for n in (1, 3, 7, 14):
        kb.button(text=f"+{n} {tr(lang, 'дн.', 'kun')}", callback_data=ExtCB(action="q", id=b["id"], days=n))
    if b.get("rate_type") != "month":
        kb.button(text=f"+1 {tr(lang, 'мес.', 'oy')}", callback_data=ExtCB(action="q", id=b["id"], days=0, months=1))
        kb.adjust(4, 1)
    else:
        kb.adjust(3, 4)
    return kb.as_markup()


@router.callback_query(BookingCB.filter(F.action == "extend"))
async def extension_menu(call: CallbackQuery, callback_data: BookingCB, lang: str):
    b = await get_booking(callback_data.id)
    if not b or b["status"] not in ("confirmed", "active"):
        return await call.answer(tr(lang, "Продлить можно только подтверждённую или текущую аренду",
                                    "Faqat tasdiqlangan yoki joriy ijarani uzaytirish mumkin"), show_alert=True)
    free = await services.free_until(b)
    text = tr(lang, f"⏩ <b>Продление брони #{b['id']}</b>\n{escape(b['car_name'])} · {escape(b['full_name'])}\n"
                    f"Сейчас возврат: <b>{d(b['end_date'])}</b>",
              f"⏩ <b>#{b['id']} bronni uzaytirish</b>\n{escape(b['car_name'])} · {escape(b['full_name'])}\n"
              f"Hozir qaytarish: <b>{d(b['end_date'])}</b>")
    if free:
        text += tr(lang, f"\nℹ️ Машина свободна до {d(free)} (дальше бронь)", f"\nℹ️ Mashina {d(free)} gacha bo'sh (keyin bron)")
    await call.message.answer(text + tr(lang, "\n\nНа сколько продлить?", "\n\nQancha muddatga uzaytiramiz?"),
                              reply_markup=_ext_options_kb(b, lang))
    await call.answer()


@router.callback_query(ExtCB.filter(F.action == "q"))
async def extension_quote(call: CallbackQuery, callback_data: ExtCB, lang: str):
    from datetime import date, timedelta
    b = await get_booking(callback_data.id)
    if not b:
        return await call.answer()
    end = "" if callback_data.months else (date.fromisoformat(b["end_date"]) + timedelta(days=callback_data.days)).isoformat()
    try:
        q = await services.extension_quote(b["id"], end, callback_data.months, lang)
    except services.ServiceError as e:
        return await call.answer(str(e), show_alert=True)
    if q["free_until"] and q["new_end"] > q["free_until"]:
        return await call.answer(tr(lang, f"Нельзя: с {d(q['free_until'])} машина забронирована",
                                    f"Bo'lmaydi: {d(q['free_until'])} dan mashina band"), show_alert=True)
    kb = InlineKeyboardBuilder()
    kb.button(text=tr(lang, f"✅ Продлить до {d(q['new_end'])}", f"✅ {d(q['new_end'])} gacha uzaytirish"),
              callback_data=ExtCB(action="ok", id=b["id"], days=callback_data.days, months=callback_data.months), style="success")
    kb.button(text=tr(lang, "↩️ Другой срок", "↩️ Boshqa muddat"), callback_data=BookingCB(action="extend", id=b["id"]))
    kb.adjust(1)
    extra = money(q["extra"], lang) if q["extra"] else tr(lang, "не указана (договорная) — потом «✏️ Изменить цену»",
                                                          "kiritilmagan (kelishilgan) — keyin «✏️ Narxni o'zgartirish»")
    with suppress(TelegramBadRequest):
        await call.message.edit_text(
            tr(lang, f"⏩ <b>Бронь #{b['id']}</b> · {escape(b['car_name'])}\n"
                     f"Возврат: {d(b['end_date'])} → <b>{d(q['new_end'])}</b>\nДоплата: <b>{extra}</b>",
               f"⏩ <b>#{b['id']} bron</b> · {escape(b['car_name'])}\n"
               f"Qaytarish: {d(b['end_date'])} → <b>{d(q['new_end'])}</b>\nQo'shimcha to'lov: <b>{extra}</b>"),
            reply_markup=kb.as_markup())
    await call.answer()


@router.callback_query(ExtCB.filter(F.action == "ok"))
async def extension_ok(call: CallbackQuery, callback_data: ExtCB, lang: str):
    msg = await _run(call, services.extend, callback_data.id, lang, callback_data.days, callback_data.months)
    if msg is None:
        return
    await refresh_card(call, callback_data.id, lang, header=f"✅ {msg}\n\n")
    await call.answer(msg)


@router.callback_query(ExtCB.filter(F.action == "no"))
async def extension_no(call: CallbackQuery, callback_data: ExtCB, lang: str):
    msg = await _run(call, services.extend_refuse, callback_data.id, lang)
    if msg is None:
        return
    with suppress(TelegramBadRequest):
        await call.message.edit_text(call.message.html_text + tr(lang, "\n\n❌ <b>Отказано</b>", "\n\n❌ <b>Rad etildi</b>"))
    await call.answer(msg)


# ---------- Цена брони: договорная, скидка ----------
class PriceStates(StatesGroup):
    amount = State()


@router.callback_query(BookingCB.filter(F.action == "price"))
async def price_start(call: CallbackQuery, callback_data: BookingCB, state: FSMContext, lang: str):
    b = await get_booking(callback_data.id)
    if not b:
        return await call.answer()
    await state.set_state(PriceStates.amount)
    await state.update_data(booking_id=b["id"])
    current = money(b["total_price"], lang) if b["total_price"] else tr(lang, "не указана", "kiritilmagan")
    await call.message.answer(
        tr(lang, f"💵 <b>Цена брони #{b['id']}</b> за весь срок ({tariff_text(b, lang)}, {d(b['start_date'])} — "
                 f"{d(b['end_date'])})\nСейчас: {current}\n\nНапишите сумму цифрами, например <code>350</code>",
           f"💵 <b>#{b['id']} bron narxi</b> butun muddat uchun ({tariff_text(b, lang)}, {d(b['start_date'])} — "
           f"{d(b['end_date'])})\nHozir: {current}\n\nSummani raqam bilan yozing, masalan <code>350</code>"),
        reply_markup=cancel_kb(lang))
    await call.answer()


@router.message(PriceStates.amount, F.text, ~F.text.in_(MENU_TEXTS))
async def price_save(message: Message, state: FSMContext, bot: Bot, lang: str):
    amount = parse_amount(message.text)
    if not amount:
        return await message.answer(tr(lang, "Введите сумму цифрами, например <code>350</code>",
                                       "Summani raqam bilan kiriting, masalan <code>350</code>"))
    data = await state.get_data()
    await state.clear()
    try:
        msg = await services.set_price(data["booking_id"], amount, lang=lang)
    except services.ServiceError as e:
        return await message.answer(f"❌ {e}")
    await send_booking_card(bot, message.chat.id, data["booking_id"], lang, header=f"✅ {msg}\n\n")
