"""«🔑 Сдать в аренду» из карточки машины: клиент пришёл в офис, оформляем и сразу выдаём.

Шаги: телефон → имя (если клиент новый) → тариф → срок → сумма → залог → подтверждение.
"""
from datetime import timedelta
from html import escape

from aiogram import Bot, F, Router
from aiogram.filters.callback_data import CallbackData
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

import services
from db import fetchone, find_bookings, find_client_by_phone, find_conflict
from i18n import tr
from utils import RATE_TYPE, add_months, car_rates, d, lbl, money, parse_amount, parse_date, rent_days, today

from .bookings import send_booking_card
from .keyboards import CANCEL, MENU_TEXTS, BookingCB, CarCB, ClientCB, cancel_kb

router = Router()
TEXT_INPUT = F.text & ~F.text.in_(MENU_TEXTS)


class RentOut(StatesGroup):
    phone = State()
    name = State()
    rate = State()
    term = State()
    price = State()
    deposit = State()
    confirm = State()


class RentCB(CallbackData, prefix="ro"):
    action: str  # rate | days | months | price | deposit | go
    value: str = ""


def _kb(*rows):
    kb = InlineKeyboardBuilder()
    for text, data, style in rows:
        kb.button(text=text, callback_data=data, **({"style": style} if style else {}))
    return kb


# ---------- Старт ----------
@router.callback_query(CarCB.filter(F.action == "rent"))
async def start(call: CallbackQuery, callback_data: CarCB, state: FSMContext, lang: str):
    car = await fetchone("SELECT * FROM cars WHERE id = ?", (callback_data.id,))
    if not car:
        return await call.answer()
    if car["status"] == "rented":
        return await call.answer(tr(lang, "Машина уже в аренде", "Mashina allaqachon ijarada"), show_alert=True)
    # Сегодня по машине уже есть бронь — выдавать нужно по ней
    t = today()
    clash = await find_conflict(car["id"], t.isoformat(), (t + timedelta(days=1)).isoformat())
    if clash:
        b = await fetchone("SELECT b.*, cl.full_name FROM bookings b JOIN clients cl ON cl.id = b.client_id WHERE b.id = ?",
                           (clash["id"],))
        kb = InlineKeyboardBuilder()
        kb.button(text=tr(lang, f"📄 Открыть бронь #{b['id']}", f"📄 #{b['id']} bronni ochish"),
                  callback_data=BookingCB(action="open", id=b["id"]), style="primary")
        await call.message.answer(
            tr(lang, f"ℹ️ На сегодня у этой машины уже есть бронь #{b['id']}: {escape(b['full_name'])}, "
                     f"{d(b['start_date'])} — {d(b['end_date'])}.\nЕсли это тот клиент — выдайте машину по этой брони.",
               f"ℹ️ Bugun bu mashinada #{b['id']} bron bor: {escape(b['full_name'])}, "
               f"{d(b['start_date'])} — {d(b['end_date'])}.\nAgar shu mijoz bo'lsa — mashinani shu bron bo'yicha bering."),
            reply_markup=kb.as_markup())
        return await call.answer()
    await state.clear()
    await state.set_state(RentOut.phone)
    await state.update_data(car_id=car["id"], car_name=car["name"], plate=car["plate"],
                            price_day=car["price_per_day"], price_month=car["price_per_month"],
                            deposit_default=car["deposit"], rates=car_rates(car))
    await call.message.answer(
        tr(lang, f"🔑 <b>Сдать в аренду: {escape(car['name'])}</b> ({escape(car['plate'])})\n\n"
                 "Телефон клиента? Например <code>+998 90 123 45 67</code>",
           f"🔑 <b>Ijaraga berish: {escape(car['name'])}</b> ({escape(car['plate'])})\n\n"
           "Mijoz telefoni? Masalan <code>+998 90 123 45 67</code>"),
        reply_markup=cancel_kb(lang))
    await call.answer()


@router.message(RentOut.phone, TEXT_INPUT)
async def got_phone(message: Message, state: FSMContext, lang: str):
    digits = "".join(ch for ch in message.text if ch.isdigit())
    if len(digits) < 9:
        return await message.answer(tr(lang, "Не похоже на номер. Пример: <code>+998 90 123 45 67</code>",
                                       "Raqamga o'xshamayapti. Misol: <code>+998 90 123 45 67</code>"))
    phone = "+" + digits if len(digits) > 9 else "+998" + digits
    await state.update_data(phone=phone)
    client = await find_client_by_phone(phone)
    if client and client["blacklisted"]:
        await state.clear()
        return await message.answer(tr(lang, f"⛔ {escape(client['full_name'])} в чёрном списке — сдать нельзя.\n"
                                             "Если нужно, уберите его из списка в карточке клиента.",
                                       f"⛔ {escape(client['full_name'])} qora ro'yxatda — berib bo'lmaydi.\n"
                                       "Kerak bo'lsa, mijoz kartasida ro'yxatdan chiqaring."))
    if client and client["full_name"]:
        rows = await find_bookings("b.client_id = ?", (client["id"],))
        rentals = len([b for b in rows if b["status"] in ("active", "completed")])
        debt = sum(b["total_price"] - b["paid"] for b in rows
                   if b["status"] in ("active", "completed") and b["total_price"] > b["paid"])
        await state.update_data(name=client["full_name"])
        info = tr(lang, f"👤 Клиент найден: <b>{escape(client['full_name'])}</b> · аренд: {rentals}",
                  f"👤 Mijoz topildi: <b>{escape(client['full_name'])}</b> · ijaralar: {rentals}")
        if debt:
            info += tr(lang, f"\n❗ Долг по прошлым арендам: {money(debt, lang)}", f"\n❗ Oldingi ijaralar qarzi: {money(debt, lang)}")
        await message.answer(info)
        return await ask_rate(message, state, lang)
    await state.set_state(RentOut.name)
    await message.answer(tr(lang, "🆕 Новый клиент. Имя и фамилия?", "🆕 Yangi mijoz. Ismi va familiyasi?"),
                         reply_markup=cancel_kb(lang))


@router.message(RentOut.name, TEXT_INPUT)
async def got_name(message: Message, state: FSMContext, lang: str):
    await state.update_data(name=message.text.strip()[:100])
    await ask_rate(message, state, lang)


# ---------- Тариф и срок ----------
async def ask_rate(message: Message, state: FSMContext, lang: str):
    data = await state.get_data()
    rates = data["rates"]
    if len(rates) == 1:
        await state.update_data(rate=rates[0])
        return await ask_term(message, state, lang)
    await state.set_state(RentOut.rate)
    rows = []
    for r in rates:
        if r == "day":
            text = tr(lang, f"💵 Посуточно — {money(data['price_day'], lang)}/сутки", f"💵 Kunlik — {money(data['price_day'], lang)}/kun")
        elif r == "month":
            text = tr(lang, f"📆 Помесячно — {money(data['price_month'], lang)}/мес.", f"📆 Oylik — {money(data['price_month'], lang)}/oy")
        else:
            text = tr(lang, "🤝 Договорная цена", "🤝 Kelishilgan narx")
        rows.append((text, RentCB(action="rate", value=r), "primary"))
    rows.append((tr(lang, "✖️ Отмена", "✖️ Bekor qilish"), CANCEL, "danger"))
    kb = _kb(*rows)
    kb.adjust(1)
    await message.answer(tr(lang, "Тариф?", "Tarif?"), reply_markup=kb.as_markup())


@router.callback_query(RentCB.filter(F.action == "rate"), RentOut.rate)
async def got_rate(call: CallbackQuery, callback_data: RentCB, state: FSMContext, lang: str):
    if callback_data.value not in ("day", "month", "custom"):
        return await call.answer()
    await state.update_data(rate=callback_data.value)
    await call.message.edit_reply_markup(reply_markup=None)
    await ask_term(call.message, state, lang)
    await call.answer()


async def _free_until(car_id: int) -> str | None:
    """Дата начала ближайшей следующей брони (до неё машину можно сдать) или None."""
    row = await fetchone(
        "SELECT MIN(start_date) AS s FROM bookings WHERE car_id = ? AND status IN ('confirmed', 'active') AND start_date > ?",
        (car_id, today().isoformat()))
    return row["s"] if row and row["s"] else None


async def ask_term(message: Message, state: FSMContext, lang: str):
    data = await state.get_data()
    await state.set_state(RentOut.term)
    limit = await _free_until(data["car_id"])
    await state.update_data(free_until=limit)
    note = (tr(lang, f"\nℹ️ Машина свободна до {d(limit)} (дальше — бронь).", f"\nℹ️ Mashina {d(limit)} gacha bo'sh (keyin — bron).")
            if limit else "")
    if data["rate"] == "month":
        rows = [(f"{m} {tr(lang, 'мес.', 'oy')}" + (f" — {money(m * data['price_month'], lang)}" if data["price_month"] else ""),
                 RentCB(action="months", value=str(m)), "primary") for m in (1, 2, 3, 6, 12)
                if not limit or add_months(today(), m).isoformat() <= limit]
        if not rows:
            await state.clear()
            return await message.answer(tr(lang, f"😔 Машина свободна только до {d(limit)} — меньше месяца. Выберите посуточно.",
                                           f"😔 Mashina faqat {d(limit)} gacha bo'sh — bir oydan kam. Kunlik tanlang."))
        kb = _kb(*rows)
        kb.adjust(1)
        return await message.answer(tr(lang, "На сколько месяцев? (с сегодняшнего дня)", "Necha oyga? (bugundan boshlab)") + note,
                                    reply_markup=kb.as_markup())
    rows = [(f"+{n} {tr(lang, 'дн.', 'kun')}", RentCB(action="days", value=str(n)), "primary") for n in (1, 2, 3, 5, 7, 10, 14, 30)
            if not limit or (today() + timedelta(days=n)).isoformat() <= limit]
    kb = _kb(*rows)
    kb.adjust(4)
    await message.answer(
        tr(lang, "На сколько дней? Нажмите кнопку или напишите дату возврата <code>ДД.ММ.ГГГГ</code>",
           "Necha kunga? Tugmani bosing yoki qaytarish sanasini yozing <code>KK.OO.YYYY</code>") + note,
        reply_markup=kb.as_markup())


async def _set_term(target: Message, state: FSMContext, lang: str, end: str, months: int = 0):
    data = await state.get_data()
    start = today().isoformat()
    if end <= start:
        return await target.answer(tr(lang, "Дата возврата должна быть позже сегодняшней", "Qaytarish sanasi bugundan keyin bo'lishi kerak"))
    if data.get("free_until") and end > data["free_until"]:
        return await target.answer(tr(lang, f"С {d(data['free_until'])} машина забронирована. Выберите дату возврата не позже {d(data['free_until'])}.",
                                      f"{d(data['free_until'])} dan mashina band. Qaytarish sanasini {d(data['free_until'])} dan kech qilmang."))
    days = rent_days(start, end)
    if data["rate"] == "month":
        total = months * data["price_month"]
    elif data["rate"] == "day":
        total = days * data["price_day"]
    else:
        total = 0
    await state.update_data(end=end, months=months, total=total)
    await ask_price(target, state, lang)


@router.callback_query(RentCB.filter(F.action == "days"), RentOut.term)
async def got_days(call: CallbackQuery, callback_data: RentCB, state: FSMContext, lang: str):
    n = int(callback_data.value) if callback_data.value.isdigit() else 1
    await call.message.edit_reply_markup(reply_markup=None)
    await _set_term(call.message, state, lang, (today() + timedelta(days=n)).isoformat())
    await call.answer()


@router.callback_query(RentCB.filter(F.action == "months"), RentOut.term)
async def got_months(call: CallbackQuery, callback_data: RentCB, state: FSMContext, lang: str):
    m = int(callback_data.value) if callback_data.value.isdigit() else 1
    await call.message.edit_reply_markup(reply_markup=None)
    await _set_term(call.message, state, lang, add_months(today(), m).isoformat(), months=m)
    await call.answer()


@router.message(RentOut.term, TEXT_INPUT)
async def got_end_text(message: Message, state: FSMContext, lang: str):
    data = await state.get_data()
    if data["rate"] == "month":
        return await message.answer(tr(lang, "Выберите срок кнопкой выше 👆", "Muddatni yuqoridagi tugma bilan tanlang 👆"))
    end = parse_date(message.text)
    if not end:
        return await message.answer(tr(lang, "Не понял дату. Пример: <code>15.12.2026</code>", "Sana tushunarsiz. Misol: <code>15.12.2026</code>"))
    await _set_term(message, state, lang, end)


# ---------- Сумма и залог ----------
async def ask_price(message: Message, state: FSMContext, lang: str):
    data = await state.get_data()
    await state.set_state(RentOut.price)
    kb = InlineKeyboardBuilder()
    if data["total"]:
        kb.button(text=f"✅ {money(data['total'], lang)}", callback_data=RentCB(action="price", value=str(data["total"])),
                  style="success")
    kb.button(text=tr(lang, "✖️ Отмена", "✖️ Bekor qilish"), callback_data=CANCEL, style="danger")
    kb.adjust(1)
    term = f"{d(today().isoformat())} — {d(data['end'])}"
    await message.answer(
        tr(lang, f"📅 {term}\n💵 Сумма за весь срок? Нажмите кнопку или напишите сумму в $, например <code>350</code>",
           f"📅 {term}\n💵 Butun muddat uchun summa? Tugmani bosing yoki summani $ da yozing, masalan <code>350</code>"),
        reply_markup=kb.as_markup())


async def _set_price(target: Message, state: FSMContext, lang: str, amount: int):
    await state.update_data(total=amount)
    data = await state.get_data()
    await state.set_state(RentOut.deposit)
    kb = InlineKeyboardBuilder()
    if data["deposit_default"]:
        kb.button(text=f"✅ {money(data['deposit_default'], lang)}", callback_data=RentCB(action="deposit", value=str(data["deposit_default"])),
                  style="success")
    kb.button(text=tr(lang, "Без залога", "Garovsiz"), callback_data=RentCB(action="deposit", value="0"))
    kb.adjust(1)
    await target.answer(tr(lang, "🔒 Залог? Нажмите кнопку или напишите сумму в $",
                           "🔒 Garov? Tugmani bosing yoki summani $ da yozing"), reply_markup=kb.as_markup())


@router.callback_query(RentCB.filter(F.action == "price"), RentOut.price)
async def got_price_btn(call: CallbackQuery, callback_data: RentCB, state: FSMContext, lang: str):
    await call.message.edit_reply_markup(reply_markup=None)
    await _set_price(call.message, state, lang, int(callback_data.value))
    await call.answer()


@router.message(RentOut.price, TEXT_INPUT)
async def got_price_text(message: Message, state: FSMContext, lang: str):
    amount = parse_amount(message.text)
    if not amount:
        return await message.answer(tr(lang, "Введите сумму цифрами, например <code>350</code>", "Summani raqam bilan kiriting, masalan <code>350</code>"))
    await _set_price(message, state, lang, amount)


async def _set_deposit(target: Message, state: FSMContext, lang: str, amount: int):
    await state.update_data(deposit=amount)
    data = await state.get_data()
    await state.set_state(RentOut.confirm)
    tariff = lbl(RATE_TYPE, data["rate"], lang) + (f", {data['months']} {tr(lang, 'мес.', 'oy')}" if data["months"] else "")
    kb = InlineKeyboardBuilder()
    kb.button(text=tr(lang, "🔑 Оформить и выдать машину", "🔑 Rasmiylashtirish va berish"), callback_data=RentCB(action="go"),
              style="success")
    kb.button(text=tr(lang, "✖️ Отмена", "✖️ Bekor qilish"), callback_data=CANCEL, style="danger")
    kb.adjust(1)
    await target.answer(
        tr(lang, "<b>Проверьте</b>", "<b>Tekshiring</b>") + "\n\n"
        f"🚗 {escape(data['car_name'])} ({escape(data['plate'])})\n"
        f"👤 {escape(data['name'])}, {escape(data['phone'])}\n"
        f"📅 {d(today().isoformat())} — {d(data['end'])}\n"
        f"🏷 {tr(lang, 'Тариф', 'Tarif')}: {tariff}\n"
        f"💵 {tr(lang, 'Сумма', 'Summa')}: <b>{money(data['total'], lang)}</b>\n"
        f"🔒 {tr(lang, 'Залог', 'Garov')}: {money(amount, lang) if amount else tr(lang, 'без залога', 'garovsiz')}",
        reply_markup=kb.as_markup())


@router.callback_query(RentCB.filter(F.action == "deposit"), RentOut.deposit)
async def got_deposit_btn(call: CallbackQuery, callback_data: RentCB, state: FSMContext, lang: str):
    await call.message.edit_reply_markup(reply_markup=None)
    await _set_deposit(call.message, state, lang, int(callback_data.value) if callback_data.value.isdigit() else 0)
    await call.answer()


@router.message(RentOut.deposit, TEXT_INPUT)
async def got_deposit_text(message: Message, state: FSMContext, lang: str):
    amount = parse_amount(message.text)
    if amount is None:
        return await message.answer(tr(lang, "Введите сумму цифрами или <code>0</code>", "Summani raqam bilan yoki <code>0</code> kiriting"))
    await _set_deposit(message, state, lang, amount)


# ---------- Оформление и выдача ----------
@router.callback_query(RentCB.filter(F.action == "go"), RentOut.confirm)
async def go(call: CallbackQuery, state: FSMContext, bot: Bot, lang: str):
    data = await state.get_data()
    await state.clear()
    await call.message.edit_reply_markup(reply_markup=None)
    try:
        bid = await services.create_booking(
            data["car_id"], data["name"], data["phone"], today().isoformat(), data["end"],
            data["total"], data["deposit"], lang=lang, rate_type=data["rate"], months=data["months"])
        msg = await services.issue(bid, lang=lang)
    except services.ServiceError as e:
        await call.answer()
        return await call.message.answer(f"❌ {e}")
    await send_booking_card(bot, call.message.chat.id, bid, lang, header=f"🔑 <b>{msg}</b>\n\n")
    b = await fetchone("SELECT client_id FROM bookings WHERE id = ?", (bid,))
    c = await fetchone("SELECT tg_id FROM clients WHERE id = ?", (b["client_id"],))
    if not c["tg_id"]:
        kb = InlineKeyboardBuilder()
        kb.button(text=tr(lang, "🔗 Ссылка на бот для клиента", "🔗 Mijoz uchun bot havolasi"),
                  callback_data=ClientCB(action="link", id=b["client_id"]), style="primary")
        await call.message.answer(
            tr(lang, "💡 Запишите оплату и залог кнопками в карточке выше.\n"
                     "Чтобы клиент получал напоминания о возврате — отправьте ему ссылку на бот:",
               "💡 To'lov va garovni yuqoridagi kartadagi tugmalar bilan yozing.\n"
               "Mijoz qaytarish haqida eslatma olishi uchun — unga bot havolasini yuboring:"),
            reply_markup=kb.as_markup())
    await call.answer()
