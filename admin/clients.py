from contextlib import suppress
from html import escape

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from config import ADMIN_IDS
from db import execute, fetchall, fetchone, find_bookings
from i18n import both, lang_of, tr
from notify import send_to_client
from utils import BOOKING_STATUS, cut, dm, lbl, money, now_str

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
        client_id = await execute("INSERT INTO clients (tg_id, full_name, created_at) VALUES (?, ?, ?)",
                                  (tg_id, full_name, now_str()))
        client = await fetchone("SELECT * FROM clients WHERE id = ?", (client_id,))

    for admin_id in ADMIN_IDS:
        al = await lang_of(admin_id)
        kb = InlineKeyboardBuilder()
        kb.button(text=tr(al, "↩️ Ответить", "↩️ Javob berish"), callback_data=ClientCB(action="write", id=client["id"]))
        kb.button(text=tr(al, "👤 Карточка клиента", "👤 Mijoz kartasi"), callback_data=ClientCB(action="open", id=client["id"]))
        kb.adjust(2)
        msg = (tr(al, "💬 <b>Сообщение от клиента</b>\n", "💬 <b>Mijozdan xabar</b>\n")
               + f"{escape(client['full_name'] or full_name)} · "
               + escape(client["phone"] or tr(al, "без телефона", "telefonsiz")) + f"\n\n{escape(text)}")
        with suppress(Exception):
            await admin_bot.send_message(admin_id, msg, reply_markup=kb.as_markup())


# ---------- Меню клиентов ----------
@router.message(F.text.in_(both(BTN_CLIENTS)))
async def clients_menu(message: Message, state: FSMContext, lang: str):
    await state.clear()
    kb = InlineKeyboardBuilder()
    kb.button(text=tr(lang, "🔍 Найти клиента", "🔍 Mijozni qidirish"), callback_data=MenuCB(section="cl", view="search"))
    kb.button(text=tr(lang, "🆕 Последние клиенты", "🆕 Oxirgi mijozlar"), callback_data=MenuCB(section="cl", view="last"))
    kb.button(text=tr(lang, "⛔ Чёрный список", "⛔ Qora ro'yxat"), callback_data=MenuCB(section="cl", view="black"))
    kb.adjust(1)
    await message.answer(tr(lang, "<b>👥 Клиенты</b>", "<b>👥 Mijozlar</b>"), reply_markup=kb.as_markup())


def clients_kb(rows: list[dict], lang: str):
    kb = InlineKeyboardBuilder()
    for c in rows[:30]:
        mark = "⛔ " if c["blacklisted"] else ""
        kb.button(text=cut(f"{mark}{c['full_name'] or tr(lang, 'Без имени', 'Ismsiz')} · {c['phone'] or '—'}"),
                  callback_data=ClientCB(action="open", id=c["id"]))
    kb.adjust(1)
    return kb.as_markup()


@router.callback_query(MenuCB.filter(F.section == "cl"))
async def clients_view(call: CallbackQuery, callback_data: MenuCB, state: FSMContext, lang: str):
    if callback_data.view == "search":
        await state.set_state(ClientStates.search)
        await call.message.answer(tr(lang, "Напишите имя или часть номера телефона:",
                                     "Ism yoki telefon raqamining bir qismini yozing:"), reply_markup=cancel_kb(lang))
        return await call.answer()
    if callback_data.view == "black":
        rows = await fetchall("SELECT * FROM clients WHERE blacklisted = 1 ORDER BY full_name")
        title = tr(lang, f"⛔ Чёрный список: {len(rows)}", f"⛔ Qora ro'yxat: {len(rows)}")
    else:
        rows = await fetchall("SELECT * FROM clients ORDER BY id DESC LIMIT 20")
        title = tr(lang, "🆕 Последние клиенты", "🆕 Oxirgi mijozlar")
    await call.message.answer(f"<b>{title}</b>" + ("" if rows else tr(lang, "\nПусто", "\nBo'sh")),
                              reply_markup=clients_kb(rows, lang))
    await call.answer()


@router.message(ClientStates.search, TEXT_INPUT)
async def client_search(message: Message, state: FSMContext, lang: str):
    q = message.text.strip()
    digits = "".join(ch for ch in q if ch.isdigit())
    rows = await fetchall(
        "SELECT * FROM clients WHERE full_name LIKE ? OR (? != '' AND REPLACE(REPLACE(phone, ' ', ''), '-', '') LIKE ?) "
        "ORDER BY full_name LIMIT 30", (f"%{q}%", digits, f"%{digits}%"))
    await state.clear()
    if not rows:
        return await message.answer(tr(lang, "Никого не нашёл 🤷", "Hech kim topilmadi 🤷"))
    await message.answer(tr(lang, f"Найдено: {len(rows)}", f"Topildi: {len(rows)}"), reply_markup=clients_kb(rows, lang))


# ---------- Карточка клиента ----------
async def client_card(client_id: int, lang: str):
    c = await fetchone("SELECT * FROM clients WHERE id = ?", (client_id,))
    if not c:
        return None, None
    bookings = await find_bookings("b.client_id = ?", (client_id,), order="b.start_date DESC")
    done = [b for b in bookings if b["status"] in ("active", "completed")]
    paid = sum(b["paid"] for b in bookings)
    debt = sum(b["total_price"] - b["paid"] for b in bookings
               if b["status"] in ("active", "completed") and b["total_price"] > b["paid"])

    lines = [
        f"<b>👤 {escape(c['full_name'] or tr(lang, 'Без имени', 'Ismsiz'))}</b>",
        f"📞 {escape(c['phone'] or '—')}",
        tr(lang, f"Аренд: {len(done)} · Оплачено всего: {money(paid, lang)}",
           f"Ijaralar: {len(done)} · Jami to'langan: {money(paid, lang)}"),
    ]
    if debt:
        lines.append(f"❗ {tr(lang, 'Долг', 'Qarz')}: <b>{money(debt, lang)}</b>")
    if c["blacklisted"]:
        lines.append(tr(lang, "\n⛔ <b>В ЧЁРНОМ СПИСКЕ</b>", "\n⛔ <b>QORA RO'YXATDA</b>"))
    if bookings:
        lines.append(tr(lang, "\nПоследние брони:", "\nOxirgi bronlar:"))

    kb = InlineKeyboardBuilder()
    for b in bookings[:5]:
        kb.button(text=cut(f"#{b['id']} {b['car_name']} · {dm(b['start_date'])}–{dm(b['end_date'])} · "
                           f"{lbl(BOOKING_STATUS, b['status'], lang)}"),
                  callback_data=BookingCB(action="open", id=b["id"]))
    if c["tg_id"]:
        kb.button(text=tr(lang, "💬 Написать", "💬 Yozish"), callback_data=ClientCB(action="write", id=client_id))
    else:
        kb.button(text=tr(lang, "🔗 Ссылка на бот для клиента", "🔗 Mijoz uchun bot havolasi"),
                  callback_data=ClientCB(action="link", id=client_id))
    if c["blacklisted"]:
        kb.button(text=tr(lang, "✅ Убрать из чёрного списка", "✅ Qora ro'yxatdan chiqarish"),
                  callback_data=ClientCB(action="unblock", id=client_id))
    else:
        kb.button(text=tr(lang, "⛔ В чёрный список", "⛔ Qora ro'yxatga"), callback_data=ClientCB(action="block", id=client_id))
    kb.adjust(1)
    return "\n".join(lines), kb.as_markup()


@router.callback_query(ClientCB.filter(F.action == "open"))
async def open_client(call: CallbackQuery, callback_data: ClientCB, lang: str):
    text, kb = await client_card(callback_data.id, lang)
    if text:
        await call.message.answer(text, reply_markup=kb)
    await call.answer()


@router.callback_query(ClientCB.filter(F.action.in_({"block", "unblock"})))
async def toggle_black(call: CallbackQuery, callback_data: ClientCB, lang: str):
    value = 1 if callback_data.action == "block" else 0
    await execute("UPDATE clients SET blacklisted = ? WHERE id = ?", (value, callback_data.id))
    text, kb = await client_card(callback_data.id, lang)
    await call.message.edit_text(text, reply_markup=kb)
    await call.answer(tr(lang, "Добавлен в чёрный список", "Qora ro'yxatga qo'shildi") if value
                      else tr(lang, "Убран из чёрного списка", "Qora ro'yxatdan chiqarildi"))


# ---------- Написать клиенту ----------
@router.callback_query(ClientCB.filter(F.action == "write"))
async def write_start(call: CallbackQuery, callback_data: ClientCB, state: FSMContext, lang: str):
    c = await fetchone("SELECT * FROM clients WHERE id = ?", (callback_data.id,))
    if not c or not c["tg_id"]:
        return await call.answer(tr(lang, "У клиента нет Telegram — позвоните по телефону",
                                    "Mijozda Telegram yo'q — telefon orqali qo'ng'iroq qiling"), show_alert=True)
    await state.set_state(ClientStates.write)
    await state.update_data(client_id=c["id"])
    name = escape(c["full_name"] or tr(lang, "клиента", "mijoz"))
    await call.message.answer(tr(lang, f"Напишите сообщение для {name}. Клиент получит его в боте.",
                                 f"{name} uchun xabar yozing. Mijoz uni botda oladi."), reply_markup=cancel_kb(lang))
    await call.answer()


@router.message(ClientStates.write, TEXT_INPUT)
async def write_send(message: Message, state: FSMContext, lang: str):
    data = await state.get_data()
    await state.clear()
    c = await fetchone("SELECT * FROM clients WHERE id = ?", (data["client_id"],))
    text = escape(message.text)
    ok = await send_to_client(c["tg_id"], lambda cl: tr(cl, "💬 <b>Сообщение от владельца:</b>\n\n",
                                                        "💬 <b>Egasidan xabar:</b>\n\n") + text)
    if ok:
        await message.answer(tr(lang, "✅ Отправлено", "✅ Yuborildi"))
    else:
        await message.answer(
            tr(lang, "❌ Не удалось отправить. Возможно, клиент ещё не писал боту или заблокировал бота. Позвоните: ",
               "❌ Yuborib bo'lmadi. Ehtimol, mijoz botga hali yozmagan yoki botni bloklagan. Qo'ng'iroq qiling: ")
            + escape(c["phone"] or tr(lang, "номер не указан", "raqam ko'rsatilmagan")))


@router.callback_query(ClientCB.filter(F.action == "link"))
async def client_link(call: CallbackQuery, callback_data: ClientCB, bot: Bot, lang: str):
    """Клиент из офиса: ссылка, по которой его Telegram привяжется к карточке. Перешлите её клиенту."""
    from db import link_token
    c = await fetchone("SELECT * FROM clients WHERE id = ?", (callback_data.id,))
    if not c:
        return await call.answer()
    if c["tg_id"]:
        return await call.answer(tr(lang, "Клиент уже подключён к боту", "Mijoz botga ulangan"), show_alert=True)
    me = await bot.get_me()
    url = f"https://t.me/{me.username}?start=link_{await link_token(c['id'])}"
    await call.message.answer(tr(lang, "Перешлите это сообщение клиенту (или покажите QR-код в приложении):",
                                 "Bu xabarni mijozga yuboring (yoki ilovada QR-kodni ko'rsating):"))
    await call.message.answer(
        f"🚗 <b>{escape(c['full_name'] or '')}</b>\n\n"
        f"Botimizga ulaning — broningiz va eslatmalar shu yerda:\n"
        f"Подключитесь к нашему боту — здесь ваша бронь и напоминания:\n\n{url}",
        disable_web_page_preview=True)
    await call.answer()
