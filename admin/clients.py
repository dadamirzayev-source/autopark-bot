from contextlib import suppress
from html import escape

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from config import ADMIN_IDS
from db import execute, fetchall, fetchone, find_bookings
from notify import send_to_client
from utils import BOOKING_STATUS, cut, dm, money, now_str

from .keyboards import BTN_CLIENTS, MENU_TEXTS, BookingCB, ClientCB, MenuCB, cancel_kb

router = Router()

TEXT_INPUT = F.text & ~F.text.in_(MENU_TEXTS)


class ClientStates(StatesGroup):
    search = State()
    write = State()


# ---------- Сообщение от клиента -> Шавкату ----------
async def notify_admins_client_message(admin_bot: Bot, tg_id: int, full_name: str, text: str):
    """Вызывается клиентским ботом (кнопка «Связаться с владельцем»)."""
    client = await fetchone("SELECT * FROM clients WHERE tg_id = ?", (tg_id,))
    if not client:
        client_id = await execute(
            "INSERT INTO clients (tg_id, full_name, created_at) VALUES (?, ?, ?)",
            (tg_id, full_name, now_str()),
        )
        client = await fetchone("SELECT * FROM clients WHERE id = ?", (client_id,))

    kb = InlineKeyboardBuilder()
    kb.button(text="↩️ Ответить", callback_data=ClientCB(action="write", id=client["id"]))
    kb.button(text="👤 Карточка клиента", callback_data=ClientCB(action="open", id=client["id"]))
    kb.adjust(2)
    msg = (f"💬 <b>Сообщение от клиента</b>\n"
           f"{escape(client['full_name'] or full_name)} · {escape(client['phone'] or 'без телефона')}\n\n"
           f"{escape(text)}")
    for admin_id in ADMIN_IDS:
        with suppress(Exception):
            await admin_bot.send_message(admin_id, msg, reply_markup=kb.as_markup())


# ---------- Меню клиентов ----------
@router.message(F.text == BTN_CLIENTS)
async def clients_menu(message: Message, state: FSMContext):
    await state.clear()
    kb = InlineKeyboardBuilder()
    kb.button(text="🔍 Найти клиента", callback_data=MenuCB(section="cl", view="search"))
    kb.button(text="🆕 Последние клиенты", callback_data=MenuCB(section="cl", view="last"))
    kb.button(text="⛔ Чёрный список", callback_data=MenuCB(section="cl", view="black"))
    kb.adjust(1)
    await message.answer("<b>👥 Клиенты</b>", reply_markup=kb.as_markup())


def clients_kb(rows: list[dict]):
    kb = InlineKeyboardBuilder()
    for c in rows[:30]:
        mark = "⛔ " if c["blacklisted"] else ""
        kb.button(text=cut(f"{mark}{c['full_name'] or 'Без имени'} · {c['phone'] or '—'}"),
                  callback_data=ClientCB(action="open", id=c["id"]))
    kb.adjust(1)
    return kb.as_markup()


@router.callback_query(MenuCB.filter(F.section == "cl"))
async def clients_view(call: CallbackQuery, callback_data: MenuCB, state: FSMContext):
    if callback_data.view == "search":
        await state.set_state(ClientStates.search)
        await call.message.answer("Напишите имя или часть номера телефона:", reply_markup=cancel_kb())
        return await call.answer()
    if callback_data.view == "black":
        rows = await fetchall("SELECT * FROM clients WHERE blacklisted = 1 ORDER BY full_name")
        title = f"⛔ Чёрный список: {len(rows)}"
    else:
        rows = await fetchall("SELECT * FROM clients ORDER BY id DESC LIMIT 20")
        title = "🆕 Последние клиенты"
    await call.message.answer(f"<b>{title}</b>" + ("" if rows else "\nПусто"), reply_markup=clients_kb(rows))
    await call.answer()


@router.message(ClientStates.search, TEXT_INPUT)
async def client_search(message: Message, state: FSMContext):
    q = message.text.strip()
    digits = "".join(ch for ch in q if ch.isdigit())
    rows = await fetchall(
        "SELECT * FROM clients WHERE full_name LIKE ? OR (? != '' AND REPLACE(REPLACE(phone, ' ', ''), '-', '') LIKE ?) "
        "ORDER BY full_name LIMIT 30",
        (f"%{q}%", digits, f"%{digits}%"),
    )
    await state.clear()
    if not rows:
        return await message.answer("Никого не нашёл 🤷")
    await message.answer(f"Найдено: {len(rows)}", reply_markup=clients_kb(rows))


# ---------- Карточка клиента ----------
async def client_card(client_id: int):
    c = await fetchone("SELECT * FROM clients WHERE id = ?", (client_id,))
    if not c:
        return None, None
    bookings = await find_bookings("b.client_id = ?", (client_id,), order="b.start_date DESC")
    done = [b for b in bookings if b["status"] in ("active", "completed")]
    paid = sum(b["paid"] for b in bookings)
    debt = sum(b["total_price"] - b["paid"] for b in bookings
               if b["status"] in ("active", "completed") and b["total_price"] > b["paid"])

    lines = [
        f"<b>👤 {escape(c['full_name'] or 'Без имени')}</b>",
        f"📞 {escape(c['phone'] or '—')}",
        f"Аренд: {len(done)} · Оплачено всего: {money(paid)}",
    ]
    if debt:
        lines.append(f"❗ Долг: <b>{money(debt)}</b>")
    if c["blacklisted"]:
        lines.append("\n⛔ <b>В ЧЁРНОМ СПИСКЕ</b>")
    if bookings:
        lines.append("\nПоследние брони:")

    kb = InlineKeyboardBuilder()
    for b in bookings[:5]:
        kb.button(
            text=cut(f"#{b['id']} {b['car_name']} · {dm(b['start_date'])}–{dm(b['end_date'])} · "
                     f"{BOOKING_STATUS[b['status']]}"),
            callback_data=BookingCB(action="open", id=b["id"]),
        )
    kb.button(text="💬 Написать", callback_data=ClientCB(action="write", id=client_id))
    if c["blacklisted"]:
        kb.button(text="✅ Убрать из чёрного списка", callback_data=ClientCB(action="unblock", id=client_id))
    else:
        kb.button(text="⛔ В чёрный список", callback_data=ClientCB(action="block", id=client_id))
    kb.adjust(1)
    return "\n".join(lines), kb.as_markup()


@router.callback_query(ClientCB.filter(F.action == "open"))
async def open_client(call: CallbackQuery, callback_data: ClientCB):
    text, kb = await client_card(callback_data.id)
    if text:
        await call.message.answer(text, reply_markup=kb)
    await call.answer()


@router.callback_query(ClientCB.filter(F.action.in_({"block", "unblock"})))
async def toggle_black(call: CallbackQuery, callback_data: ClientCB):
    value = 1 if callback_data.action == "block" else 0
    await execute("UPDATE clients SET blacklisted = ? WHERE id = ?", (value, callback_data.id))
    text, kb = await client_card(callback_data.id)
    await call.message.edit_text(text, reply_markup=kb)
    await call.answer("Добавлен в чёрный список" if value else "Убран из чёрного списка")


# ---------- Написать клиенту ----------
@router.callback_query(ClientCB.filter(F.action == "write"))
async def write_start(call: CallbackQuery, callback_data: ClientCB, state: FSMContext):
    c = await fetchone("SELECT * FROM clients WHERE id = ?", (callback_data.id,))
    if not c or not c["tg_id"]:
        return await call.answer("У клиента нет Telegram — позвоните по телефону", show_alert=True)
    await state.set_state(ClientStates.write)
    await state.update_data(client_id=c["id"])
    await call.message.answer(
        f"Напишите сообщение для {escape(c['full_name'] or 'клиента')}. Клиент получит его в боте.",
        reply_markup=cancel_kb(),
    )
    await call.answer()


@router.message(ClientStates.write, TEXT_INPUT)
async def write_send(message: Message, state: FSMContext):
    data = await state.get_data()
    await state.clear()
    c = await fetchone("SELECT * FROM clients WHERE id = ?", (data["client_id"],))
    ok = await send_to_client(c["tg_id"], f"💬 <b>Сообщение от владельца:</b>\n\n{escape(message.text)}")
    if ok:
        await message.answer("✅ Отправлено")
    else:
        await message.answer(
            "❌ Не удалось отправить. Возможно, клиент ещё не писал боту "
            "или клиент заблокировал бота. Позвоните: "
            + escape(c["phone"] or "номер не указан")
        )
