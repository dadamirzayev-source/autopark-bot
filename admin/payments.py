from html import escape

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from db import debtors, execute, fetchall, find_bookings, get_booking
from utils import METHOD, booking_card, d, money, now_str, parse_amount

from .bookings import booking_button_text
from .keyboards import BTN_PAYMENTS, CANCEL, MENU_TEXTS, BookingCB, MenuCB, PayCB, booking_kb

router = Router()


class PayStates(StatesGroup):
    amount = State()


KIND_TITLE = {"rent": "Оплата аренды", "deposit_in": "Приём залога"}


def default_amount(b: dict, kind: str) -> int:
    if kind == "rent":
        return max(b["total_price"] - b["paid"], 0)
    return b["deposit"]


# ---------- Меню оплат ----------
@router.message(F.text == BTN_PAYMENTS)
async def payments_menu(message: Message, state: FSMContext):
    await state.clear()
    kb = InlineKeyboardBuilder()
    kb.button(text="❗ Должники", callback_data=MenuCB(section="pay", view="debtors"))
    kb.button(text="🔒 Залоги на руках", callback_data=MenuCB(section="pay", view="deposits"))
    kb.button(text="🧾 Последние оплаты", callback_data=MenuCB(section="pay", view="last"))
    kb.adjust(1)
    await message.answer(
        "<b>💰 Оплаты</b>\n\nЧтобы записать оплату, откройте бронь и нажмите «💵 Записать оплату».",
        reply_markup=kb.as_markup(),
    )


@router.callback_query(MenuCB.filter(F.section == "pay"))
async def payments_view(call: CallbackQuery, callback_data: MenuCB):
    kb = InlineKeyboardBuilder()
    view = callback_data.view

    if view == "debtors":
        rows = await debtors()
        total = sum(r["total_price"] - r["paid"] for r in rows)
        text = f"<b>❗ Должники: {len(rows)}</b>\nОбщий долг: <b>{money(total)}</b>"
        for b in rows[:30]:
            kb.button(
                text=f"{money(b['total_price'] - b['paid'])} · " + booking_button_text(b)[:40],
                callback_data=BookingCB(action="open", id=b["id"]),
            )
    elif view == "deposits":
        rows = [r for r in await find_bookings("b.deposit_status = 'held'") if r["deposit_held"] > 0]
        total = sum(r["deposit_held"] for r in rows)
        text = f"<b>🔒 Залоги на руках: {len(rows)}</b>\nВсего: <b>{money(total)}</b>"
        for b in rows[:30]:
            kb.button(
                text=f"{money(b['deposit_held'])} · " + booking_button_text(b)[:40],
                callback_data=BookingCB(action="open", id=b["id"]),
            )
    else:
        rows = await fetchall(
            """SELECT p.*, c.name AS car_name, cl.full_name
               FROM payments p
               JOIN bookings b ON b.id = p.booking_id
               JOIN cars c ON c.id = b.car_id
               JOIN clients cl ON cl.id = b.client_id
               ORDER BY p.id DESC LIMIT 15"""
        )
        kinds = {"rent": "аренда", "deposit_in": "залог +", "deposit_out": "залог −"}
        lines = ["<b>🧾 Последние оплаты</b>"]
        for p in rows:
            lines.append(
                f"{d(p['created_at'])} · {money(p['amount'])} · {kinds[p['kind']]} · "
                f"{METHOD[p['method']]}\n   #{p['booking_id']} {escape(p['car_name'])}, "
                f"{escape(p['full_name'])}"
            )
        if not rows:
            lines.append("Пока пусто")
        text = "\n".join(lines)

    kb.adjust(1)
    await call.message.answer(text, reply_markup=kb.as_markup())
    await call.answer()


# ---------- Запись оплаты / залога ----------
@router.callback_query(PayCB.filter(F.action == "start"))
async def pay_start(call: CallbackQuery, callback_data: PayCB):
    i, kind = callback_data.id, callback_data.kind
    kb = InlineKeyboardBuilder()
    kb.button(text="💵 Наличные", callback_data=PayCB(action="method", id=i, kind=kind, method="cash"))
    kb.button(text="💳 Карта", callback_data=PayCB(action="method", id=i, kind=kind, method="card"))
    kb.button(text="✖️ Отмена", callback_data=CANCEL)
    kb.adjust(2, 1)
    await call.message.answer(
        f"<b>{KIND_TITLE[kind]}</b> по брони #{i}\nКак получили деньги?",
        reply_markup=kb.as_markup(),
    )
    await call.answer()


@router.callback_query(PayCB.filter(F.action == "method"))
async def pay_method(call: CallbackQuery, callback_data: PayCB, state: FSMContext):
    b = await get_booking(callback_data.id)
    if not b:
        return await call.answer()
    kind, method = callback_data.kind, callback_data.method
    default = default_amount(b, kind)

    await state.set_state(PayStates.amount)
    await state.update_data(booking_id=b["id"], kind=kind, method=method)

    kb = InlineKeyboardBuilder()
    if default > 0:
        kb.button(
            text=f"✅ {money(default)}",
            callback_data=PayCB(action="quick", id=b["id"], kind=kind, method=method),
        )
    kb.button(text="✖️ Отмена", callback_data=CANCEL)
    kb.adjust(1)
    await call.message.edit_text(
        f"<b>{KIND_TITLE[kind]}</b> по брони #{b['id']} ({METHOD[method]})\n\n"
        "Нажмите кнопку с суммой или напишите сумму цифрами, например <code>500000</code>",
        reply_markup=kb.as_markup(),
    )
    await call.answer()


@router.callback_query(PayCB.filter(F.action == "quick"))
async def pay_quick(call: CallbackQuery, callback_data: PayCB, state: FSMContext):
    b = await get_booking(callback_data.id)
    if not b:
        return await call.answer()
    amount = default_amount(b, callback_data.kind)
    if amount <= 0:
        await state.clear()
        return await call.answer("Нечего записывать — всё уже оплачено", show_alert=True)
    await call.message.edit_reply_markup(reply_markup=None)
    await save_payment(call.message, state, b["id"], callback_data.kind, callback_data.method, amount)
    await call.answer()


@router.message(PayStates.amount, F.text, ~F.text.in_(MENU_TEXTS))
async def pay_amount(message: Message, state: FSMContext):
    amount = parse_amount(message.text)
    if not amount:
        return await message.answer("Введите сумму цифрами, например <code>500000</code>")
    data = await state.get_data()
    await save_payment(message, state, data["booking_id"], data["kind"], data["method"], amount)


async def save_payment(target: Message, state: FSMContext, booking_id: int, kind: str,
                       method: str, amount: int):
    await execute(
        "INSERT INTO payments (booking_id, amount, method, kind, created_at) VALUES (?, ?, ?, ?, ?)",
        (booking_id, amount, method, kind, now_str()),
    )
    if kind == "deposit_in":
        await execute("UPDATE bookings SET deposit_status = 'held' WHERE id = ?", (booking_id,))
    await state.clear()
    b = await get_booking(booking_id)
    await target.answer(
        f"✅ Записано: <b>{money(amount)}</b> ({METHOD[method]})\n\n" + booking_card(b),
        reply_markup=booking_kb(b),
    )


# ---------- Возврат залога ----------
@router.callback_query(PayCB.filter(F.action == "deposit_out"))
async def deposit_out(call: CallbackQuery, callback_data: PayCB):
    b = await get_booking(callback_data.id)
    if not b or b["deposit_held"] <= 0:
        return await call.answer("Залог по этой брони не числится", show_alert=True)
    kb = InlineKeyboardBuilder()
    kb.button(text="✅ Да, вернул", callback_data=PayCB(action="deposit_out_ok", id=b["id"]))
    kb.button(text="✖️ Отмена", callback_data=CANCEL)
    kb.adjust(2)
    await call.message.answer(
        f"Вернуть клиенту {escape(b['full_name'])} залог <b>{money(b['deposit_held'])}</b>?",
        reply_markup=kb.as_markup(),
    )
    await call.answer()


@router.callback_query(PayCB.filter(F.action == "deposit_out_ok"))
async def deposit_out_ok(call: CallbackQuery, callback_data: PayCB):
    b = await get_booking(callback_data.id)
    if not b or b["deposit_held"] <= 0:
        return await call.answer("Залог уже возвращён", show_alert=True)
    await execute(
        "INSERT INTO payments (booking_id, amount, method, kind, created_at) "
        "VALUES (?, ?, 'cash', 'deposit_out', ?)",
        (b["id"], b["deposit_held"], now_str()),
    )
    await execute("UPDATE bookings SET deposit_status = 'returned' WHERE id = ?", (b["id"],))
    b = await get_booking(b["id"])
    await call.message.edit_text("↩️ Залог возвращён\n\n" + booking_card(b), reply_markup=booking_kb(b))
    await call.answer()
