"""Мои брони: статус, отмена заявки, продление аренды."""
from contextlib import suppress
from datetime import date, timedelta
from html import escape

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

import services
from admin.keyboards import BookingCB, ExtCB
from config import ADMIN_IDS
from db import execute, fetchone, find_bookings, get_booking
from i18n import both, lang_of, tr
from utils import BOOKING_STATUS, d, days_word, lbl, money, rent_days, tariff_text

from .dates import busy_ranges
from .keyboards import BLUE, BTN_EXTEND, BTN_MY, RED, MyCB

router = Router()


def client_status(code: str, lang: str) -> str:
    if code == "pending":
        return tr(lang, "⏳ Ждёт подтверждения", "⏳ Tasdiq kutilmoqda")
    return lbl(BOOKING_STATUS, code, lang)


def client_card(b: dict, lang: str) -> str:
    lines = [
        f"<b>{tr(lang, 'Бронь', 'Bron')} #{b['id']}</b> — {client_status(b['status'], lang)}",
        f"🚗 {escape(b['car_name'])}",
        f"📅 {d(b['start_date'])} — {d(b['end_date'])} ({rent_days(b['start_date'], b['end_date'])} {days_word(lang)})",
        f"🏷 {tr(lang, 'Тариф', 'Tarif')}: {tariff_text(b, lang)}",
        f"💵 {tr(lang, 'Сумма', 'Summa')}: " + (money(b["total_price"], lang) if b["total_price"]
                                                else tr(lang, "договорная, владелец назовёт", "kelishiladi, egasi aytadi")),
    ]
    left = b["total_price"] - b["paid"]
    paid_l = tr(lang, "Оплачено", "To'langan")
    left_l = tr(lang, "К оплате", "To'lanishi kerak")
    if b["paid"]:
        lines.append(f"✅ {paid_l}: {money(b['paid'], lang)}")
    if left > 0 and b["total_price"] and b["status"] in ("pending", "confirmed", "active", "completed"):
        lines.append(f"💳 {left_l}: {money(left, lang)}")
    if b["deposit"] and b["status"] in ("pending", "confirmed", "active"):
        lines.append(f"🔒 {tr(lang, 'Залог', 'Garov')}: {money(b['deposit'], lang)}")
    return "\n".join(lines)


async def _own_booking(call: CallbackQuery, booking_id: int, lang: str) -> dict | None:
    b = await get_booking(booking_id)
    if not b or b["tg_id"] != call.from_user.id:
        await call.answer(tr(lang, "Бронь не найдена", "Bron topilmadi"), show_alert=True)
        return None
    return b


@router.message(F.text.in_(both(BTN_MY)))
async def my_bookings(message: Message, state: FSMContext, lang: str):
    await state.clear()
    client = await fetchone("SELECT id FROM clients WHERE tg_id = ?", (message.from_user.id,))
    rows = await find_bookings("b.client_id = ?", (client["id"],), order="b.id DESC") if client else []
    current = [b for b in rows if b["status"] in ("pending", "confirmed", "active")]
    history = [b for b in rows if b["status"] not in ("pending", "confirmed", "active")][:5]

    if not rows:
        return await message.answer(tr(lang, "У вас пока нет броней. Нажмите «🚗 Выбрать машину».",
                                       "Sizda hali bronlar yo'q. «🚗 Mashina tanlash» tugmasini bosing."))

    for b in current:
        kb = InlineKeyboardBuilder()
        if b["status"] == "pending":
            kb.button(text=tr(lang, "🚫 Отменить заявку", "🚫 Arizani bekor qilish"),
                      callback_data=MyCB(action="cancel", id=b["id"]), style=RED)
        if b["status"] == "active":
            kb.button(text=tr(lang, "➕ Продлить аренду", "➕ Ijarani uzaytirish"),
                      callback_data=MyCB(action="ext", id=b["id"]), style=BLUE)
        await message.answer(client_card(b, lang),
                             reply_markup=kb.as_markup() if b["status"] in ("pending", "active") else None)

    if history:
        lines = [tr(lang, "<b>История</b>", "<b>Tarix</b>")]
        for b in history:
            lines.append(f"#{b['id']} {escape(b['car_name'])}, {d(b['start_date'])} — {d(b['end_date'])} · "
                         f"{client_status(b['status'], lang)}")
        await message.answer("\n".join(lines))
    elif not current:
        await message.answer(tr(lang, "Активных броней нет.", "Faol bronlar yo'q."))


@router.message(F.text.in_(both(BTN_EXTEND)))
async def extend_menu(message: Message, state: FSMContext, lang: str):
    """Кнопка «🔄 Продлить аренду» в главном меню."""
    await state.clear()
    client = await fetchone("SELECT id FROM clients WHERE tg_id = ?", (message.from_user.id,))
    rows = await find_bookings("b.client_id = ? AND b.status = 'active'", (client["id"],)) if client else []
    if not rows:
        return await message.answer(tr(lang, "Сейчас у вас нет машины в аренде — продлевать нечего.\n"
                                             "Забронировать машину: «🚗 Выбрать машину».",
                                       "Hozir sizda ijaradagi mashina yo'q — uzaytiradigan narsa yo'q.\n"
                                       "Mashina bron qilish: «🚗 Mashina tanlash»."))
    for b in rows:
        kb = InlineKeyboardBuilder()
        for days in (1, 2, 3, 5, 7):
            kb.button(text=f"+{days} {tr(lang, 'дн.', 'kun')}", callback_data=MyCB(action="extdays", id=b["id"], days=days),
                      style=BLUE)
        kb.adjust(5)
        await message.answer(client_card(b, lang) + "\n\n" + tr(lang, "На сколько дней продлить?", "Necha kunga uzaytiramiz?"),
                             reply_markup=kb.as_markup())


@router.callback_query(MyCB.filter(F.action == "cancel"))
async def cancel_request(call: CallbackQuery, callback_data: MyCB, admin_bot: Bot, lang: str):
    b = await _own_booking(call, callback_data.id, lang)
    if not b:
        return
    if b["status"] != "pending":
        return await call.answer(tr(lang, "Заявку уже обработали. Для отмены свяжитесь с владельцем.",
                                    "Ariza allaqachon ko'rib chiqilgan. Bekor qilish uchun egasi bilan bog'laning."),
                                 show_alert=True)
    await execute("UPDATE bookings SET status = 'cancelled' WHERE id = ?", (b["id"],))
    await call.message.edit_text(tr(lang, f"🚫 Заявка #{b['id']} отменена.", f"🚫 #{b['id']} ariza bekor qilindi."))
    await call.answer()

    for admin_id in ADMIN_IDS:
        al = await lang_of(admin_id)
        kb = InlineKeyboardBuilder()
        kb.button(text=tr(al, "📄 Открыть", "📄 Ochish"), callback_data=BookingCB(action="open", id=b["id"]))
        with suppress(Exception):
            await admin_bot.send_message(
                admin_id,
                tr(al, f"🚫 Клиент {escape(b['full_name'])} отменил заявку #{b['id']}",
                   f"🚫 Mijoz {escape(b['full_name'])} #{b['id']} arizani bekor qildi")
                + f" ({escape(b['car_name'])}, {d(b['start_date'])} — {d(b['end_date'])})",
                reply_markup=kb.as_markup(),
            )


@router.callback_query(MyCB.filter(F.action == "ext"))
async def extend_ask(call: CallbackQuery, callback_data: MyCB, lang: str):
    b = await _own_booking(call, callback_data.id, lang)
    if not b:
        return
    if b["status"] != "active":
        return await call.answer(tr(lang, "Продлить можно только текущую аренду", "Faqat joriy ijarani uzaytirish mumkin"),
                                 show_alert=True)
    kb = InlineKeyboardBuilder()
    for days in (1, 2, 3, 5, 7):
        kb.button(text=f"+{days} {tr(lang, 'дн.', 'kun')}", callback_data=MyCB(action="extdays", id=b["id"], days=days))
    # помесячная аренда: days < 0 означает «на N месяцев»
    for m in ((1, 2, 3) if b.get("rate_type") == "month" else ()):
        kb.button(text=f"+{m} {tr(lang, 'мес.', 'oy')}", callback_data=MyCB(action="extdays", id=b["id"], days=-m))
    kb.adjust(5, 3)
    await call.message.answer(
        tr(lang, f"На сколько дней продлить? Сейчас возврат {d(b['end_date'])}.",
           f"Necha kunga uzaytiramiz? Hozir qaytarish sanasi: {d(b['end_date'])}."),
        reply_markup=kb.as_markup())
    await call.answer()


@router.callback_query(MyCB.filter(F.action == "extdays"))
async def extend_request(call: CallbackQuery, callback_data: MyCB, admin_bot: Bot, lang: str):
    b = await _own_booking(call, callback_data.id, lang)
    if not b or b["status"] != "active":
        return await call.answer(tr(lang, "Продлить можно только текущую аренду", "Faqat joriy ijarani uzaytirish mumkin"),
                                 show_alert=True)
    months = -callback_data.days if callback_data.days < 0 else 0
    old_end = date.fromisoformat(b["end_date"])
    try:
        q = await services.extension_quote(b["id"], "" if months else (old_end + timedelta(days=callback_data.days)).isoformat(),
                                           months, lang)
    except services.ServiceError as e:
        return await call.answer(str(e), show_alert=True)
    new_end = date.fromisoformat(q["new_end"])
    days = q["days"]

    ranges = await busy_ranges(b["car_id"], exclude_id=b["id"])
    blocking = [s for s, e in ranges if s < new_end and e > old_end]
    if blocking:
        first = min(blocking)
        max_days = (first - old_end).days
        msg = tr(lang, f"😔 С {d(first.isoformat())} машина уже забронирована.",
                 f"😔 {d(first.isoformat())} dan mashina band qilingan.")
        if max_days > 0:
            msg += tr(lang, f" Можно продлить максимум на {max_days} дн.", f" Ko'pi bilan {max_days} kunga uzaytirish mumkin.")
        else:
            msg += tr(lang, " Продлить не получится.", " Uzaytirib bo'lmaydi.")
        return await call.message.edit_text(msg)

    extra = q["extra"]
    term = (lambda l: tr(l, f"+{months} мес.", f"+{months} oy")) if months else (lambda l: f"+{days} {tr(l, 'дн.', 'kun')}")

    for admin_id in ADMIN_IDS:
        al = await lang_of(admin_id)
        extra_l = tr(al, "Доплата", "Qo'shimcha to'lov")
        kb = InlineKeyboardBuilder()
        kb.button(text=tr(al, "✅ Продлить", "✅ Uzaytirish"), callback_data=ExtCB(action="ok", id=b["id"], days=0 if months else days, months=months))
        kb.button(text=tr(al, "❌ Отказать", "❌ Rad etish"), callback_data=ExtCB(action="no", id=b["id"], days=days, months=months))
        kb.adjust(2)
        with suppress(Exception):
            await admin_bot.send_message(
                admin_id,
                tr(al, "➕ <b>Запрос на продление</b>", "➕ <b>Uzaytirish so'rovi</b>") + "\n\n"
                f"{tr(al, 'Бронь', 'Bron')} #{b['id']} · {escape(b['car_name'])}\n"
                f"👤 {escape(b['full_name'])}, {escape(b['phone'] or '—')}\n"
                f"📅 {tr(al, 'Возврат', 'Qaytarish')}: {d(b['end_date'])} → <b>{d(new_end.isoformat())}</b> "
                f"({term(al)})\n"
                f"💵 {extra_l}: {money(extra, al)}",
                reply_markup=kb.as_markup(),
            )
    await call.message.edit_text(
        tr(lang, f"⏳ Запрос на продление до {d(new_end.isoformat())} отправлен владельцу.\n"
                 + (f"Доплата составит {money(extra, lang)}. " if extra else "") + "Ответ придёт сюда.",
           f"⏳ {d(new_end.isoformat())} gacha uzaytirish so'rovi egasiga yuborildi.\n"
           + (f"Qo'shimcha to'lov: {money(extra, lang)}. " if extra else "") + "Javob shu yerga keladi."))
    await call.answer()
