from html import escape

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

import services
from db import debtors, fetchall, find_bookings, get_booking
from i18n import both, tr
from utils import METHOD, booking_card, d, lbl, money, parse_amount

from .bookings import booking_button_text
from .keyboards import BTN_PAYMENTS, CANCEL, MENU_TEXTS, BookingCB, MenuCB, PayCB, booking_kb

router = Router()


class PayStates(StatesGroup):
    amount = State()


def kind_title(kind: str, lang: str) -> str:
    if kind == "rent":
        return tr(lang, "Оплата аренды", "Ijara to'lovi")
    return tr(lang, "Приём залога", "Garovni qabul qilish")


def default_amount(b: dict, kind: str) -> int:
    if kind == "rent":
        return max(b["total_price"] - b["paid"], 0)
    return b["deposit"]


# ---------- Меню оплат ----------
@router.message(F.text.in_(both(BTN_PAYMENTS)))
async def payments_menu(message: Message, state: FSMContext, lang: str):
    await state.clear()
    kb = InlineKeyboardBuilder()
    kb.button(text=tr(lang, "❗ Должники", "❗ Qarzdorlar"), callback_data=MenuCB(section="pay", view="debtors"))
    kb.button(text=tr(lang, "🔒 Залоги на руках", "🔒 Qo'ldagi garovlar"), callback_data=MenuCB(section="pay", view="deposits"))
    kb.button(text=tr(lang, "🧾 Последние оплаты", "🧾 Oxirgi to'lovlar"), callback_data=MenuCB(section="pay", view="last"))
    kb.adjust(1)
    await message.answer(
        tr(lang, "<b>💰 Оплаты</b>\n\nЧтобы записать оплату, откройте бронь и нажмите «💵 Записать оплату».",
           "<b>💰 To'lovlar</b>\n\nTo'lovni yozish uchun bronni oching va «💵 To'lovni yozish» tugmasini bosing."),
        reply_markup=kb.as_markup(),
    )


@router.callback_query(MenuCB.filter(F.section == "pay"))
async def payments_view(call: CallbackQuery, callback_data: MenuCB, lang: str):
    kb = InlineKeyboardBuilder()
    view = callback_data.view

    if view == "debtors":
        rows = await debtors()
        total = sum(r["total_price"] - r["paid"] for r in rows)
        text = tr(lang, f"<b>❗ Должники: {len(rows)}</b>\nОбщий долг: <b>{money(total, lang)}</b>",
                  f"<b>❗ Qarzdorlar: {len(rows)}</b>\nUmumiy qarz: <b>{money(total, lang)}</b>")
        for b in rows[:30]:
            kb.button(text=f"{money(b['total_price'] - b['paid'], lang)} · " + booking_button_text(b)[:40],
                      callback_data=BookingCB(action="open", id=b["id"]))
    elif view == "deposits":
        rows = [r for r in await find_bookings("b.deposit_status = 'held'") if r["deposit_held"] > 0]
        total = sum(r["deposit_held"] for r in rows)
        text = tr(lang, f"<b>🔒 Залоги на руках: {len(rows)}</b>\nВсего: <b>{money(total, lang)}</b>",
                  f"<b>🔒 Qo'ldagi garovlar: {len(rows)}</b>\nJami: <b>{money(total, lang)}</b>")
        for b in rows[:30]:
            kb.button(text=f"{money(b['deposit_held'], lang)} · " + booking_button_text(b)[:40],
                      callback_data=BookingCB(action="open", id=b["id"]))
    else:
        rows = await fetchall(
            """SELECT p.*, c.name AS car_name, cl.full_name
               FROM payments p
               JOIN bookings b ON b.id = p.booking_id
               JOIN cars c ON c.id = b.car_id
               JOIN clients cl ON cl.id = b.client_id
               ORDER BY p.id DESC LIMIT 15""")
        kinds = {"rent": tr(lang, "аренда", "ijara"), "deposit_in": tr(lang, "залог +", "garov +"),
                 "deposit_out": tr(lang, "залог −", "garov −")}
        lines = [tr(lang, "<b>🧾 Последние оплаты</b>", "<b>🧾 Oxirgi to'lovlar</b>")]
        for p in rows:
            lines.append(f"{d(p['created_at'])} · {money(p['amount'], lang)} · {kinds[p['kind']]} · "
                         f"{lbl(METHOD, p['method'], lang)}\n   #{p['booking_id']} {escape(p['car_name'])}, "
                         f"{escape(p['full_name'])}")
        if not rows:
            lines.append(tr(lang, "Пока пусто", "Hozircha bo'sh"))
        text = "\n".join(lines)

    kb.adjust(1)
    await call.message.answer(text, reply_markup=kb.as_markup())
    await call.answer()


# ---------- Запись оплаты / залога ----------
@router.callback_query(PayCB.filter(F.action == "start"))
async def pay_start(call: CallbackQuery, callback_data: PayCB, lang: str):
    i, kind = callback_data.id, callback_data.kind
    kb = InlineKeyboardBuilder()
    kb.button(text=tr(lang, "💵 Наличные", "💵 Naqd"), callback_data=PayCB(action="method", id=i, kind=kind, method="cash"))
    kb.button(text=tr(lang, "💳 Карта", "💳 Karta"), callback_data=PayCB(action="method", id=i, kind=kind, method="card"))
    kb.button(text=tr(lang, "✖️ Отмена", "✖️ Bekor qilish"), callback_data=CANCEL)
    kb.adjust(2, 1)
    await call.message.answer(
        f"<b>{kind_title(kind, lang)}</b> — #{i}\n" + tr(lang, "Как получили деньги?", "Pul qanday olindi?"),
        reply_markup=kb.as_markup())
    await call.answer()


@router.callback_query(PayCB.filter(F.action == "method"))
async def pay_method(call: CallbackQuery, callback_data: PayCB, state: FSMContext, lang: str):
    b = await get_booking(callback_data.id)
    if not b:
        return await call.answer()
    kind, method = callback_data.kind, callback_data.method
    default = default_amount(b, kind)

    await state.set_state(PayStates.amount)
    await state.update_data(booking_id=b["id"], kind=kind, method=method)

    kb = InlineKeyboardBuilder()
    if default > 0:
        kb.button(text=f"✅ {money(default, lang)}", callback_data=PayCB(action="quick", id=b["id"], kind=kind, method=method))
    kb.button(text=tr(lang, "✖️ Отмена", "✖️ Bekor qilish"), callback_data=CANCEL)
    kb.adjust(1)
    await call.message.edit_text(
        f"<b>{kind_title(kind, lang)}</b> — #{b['id']} ({lbl(METHOD, method, lang)})\n\n"
        + tr(lang, "Нажмите кнопку с суммой или напишите сумму цифрами, например <code>500000</code>",
             "Summa tugmasini bosing yoki summani raqam bilan yozing, masalan <code>500000</code>"),
        reply_markup=kb.as_markup())
    await call.answer()


@router.callback_query(PayCB.filter(F.action == "quick"))
async def pay_quick(call: CallbackQuery, callback_data: PayCB, state: FSMContext, lang: str):
    b = await get_booking(callback_data.id)
    if not b:
        return await call.answer()
    amount = default_amount(b, callback_data.kind)
    if amount <= 0:
        await state.clear()
        return await call.answer(tr(lang, "Нечего записывать — всё уже оплачено", "Yozadigan narsa yo'q — hammasi to'langan"),
                                 show_alert=True)
    await call.message.edit_reply_markup(reply_markup=None)
    await save_payment(call.message, state, b["id"], callback_data.kind, callback_data.method, amount, lang)
    await call.answer()


@router.message(PayStates.amount, F.text, ~F.text.in_(MENU_TEXTS))
async def pay_amount(message: Message, state: FSMContext, lang: str):
    amount = parse_amount(message.text)
    if not amount:
        return await message.answer(tr(lang, "Введите сумму цифрами, например <code>500000</code>",
                                       "Summani raqam bilan kiriting, masalan <code>500000</code>"))
    data = await state.get_data()
    await save_payment(message, state, data["booking_id"], data["kind"], data["method"], amount, lang)


async def save_payment(target: Message, state: FSMContext, booking_id: int, kind: str,
                       method: str, amount: int, lang: str):
    await state.clear()
    try:
        msg = await services.add_payment(booking_id, kind, method, amount, lang=lang)
    except services.ServiceError as e:
        return await target.answer(f"❌ {e}")
    b = await get_booking(booking_id)
    await target.answer(f"✅ {msg} ({lbl(METHOD, method, lang)})\n\n" + booking_card(b, lang),
                        reply_markup=booking_kb(b, lang))


# ---------- Возврат залога ----------
@router.callback_query(PayCB.filter(F.action == "deposit_out"))
async def deposit_out(call: CallbackQuery, callback_data: PayCB, lang: str):
    b = await get_booking(callback_data.id)
    if not b or b["deposit_held"] <= 0:
        return await call.answer(tr(lang, "Залог по этой брони не числится", "Bu bron bo'yicha garov yo'q"), show_alert=True)
    kb = InlineKeyboardBuilder()
    kb.button(text=tr(lang, "✅ Да, вернул", "✅ Ha, qaytardim"), callback_data=PayCB(action="deposit_out_ok", id=b["id"]))
    kb.button(text=tr(lang, "✖️ Отмена", "✖️ Bekor qilish"), callback_data=CANCEL)
    kb.adjust(2)
    await call.message.answer(
        tr(lang, f"Вернуть клиенту {escape(b['full_name'])} залог <b>{money(b['deposit_held'], lang)}</b>?",
           f"Mijoz {escape(b['full_name'])} ga <b>{money(b['deposit_held'], lang)}</b> garovni qaytarasizmi?"),
        reply_markup=kb.as_markup())
    await call.answer()


@router.callback_query(PayCB.filter(F.action == "deposit_out_ok"))
async def deposit_out_ok(call: CallbackQuery, callback_data: PayCB, lang: str):
    try:
        msg = await services.deposit_out(callback_data.id, lang=lang)
    except services.ServiceError as e:
        return await call.answer(str(e), show_alert=True)
    b = await get_booking(callback_data.id)
    await call.message.edit_text(f"↩️ {msg}\n\n" + booking_card(b, lang), reply_markup=booking_kb(b, lang))
    await call.answer()
