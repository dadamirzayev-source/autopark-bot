"""Бронирование: даты → телефон → паспорт → права → подтверждение."""
import os
import re
from contextlib import suppress
from datetime import date
from html import escape

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from admin.bookings import notify_admins_new_booking
from config import FILES_DIR, OWNER_PHONE
from db import execute, fetchone, get_or_create_client
from i18n import both, tr
from utils import d, days_word, money, now_str, rent_days, today

from .dates import busy_ranges, build_calendar, can_start, is_busy, latest_end, overlaps
from .keyboards import BTN_CANCEL_TEXT, CANCEL, GREEN, MENU_TEXTS, RED, CalCB, CarViewCB, FlowCB, contact_kb, main_menu

router = Router()


class Book(StatesGroup):
    start = State()
    end = State()
    summary = State()
    phone = State()
    passport = State()
    license = State()
    confirm = State()


def blocked_text(lang):
    return tr(lang, "К сожалению, онлайн-бронирование для вас недоступно. Пожалуйста, свяжитесь с владельцем.",
              "Afsuski, siz uchun onlayn bron qilish mavjud emas. Iltimos, egasi bilan bog'laning.")


async def _calendar_for(state: FSMContext, year: int, month: int, lang: str):
    data = await state.get_data()
    ranges = await busy_ranges(data["car_id"])
    busy = lambda day: is_busy(day, ranges)  # noqa: E731
    if data.get("stage") == "end":
        start = date.fromisoformat(data["start"])
        last = latest_end(start, ranges)
        allowed = lambda day: start < day <= last  # noqa: E731
        return build_calendar(year, month, allowed, busy, marked=start, lang=lang)
    allowed = lambda day: can_start(day, ranges)  # noqa: E731
    return build_calendar(year, month, allowed, busy, lang=lang)


def pick_start_text(lang, car_name):
    return tr(lang, f"<b>📅 {escape(car_name)}</b>\n\nВыберите <b>дату получения</b> машины.\n❌ — машина занята",
              f"<b>📅 {escape(car_name)}</b>\n\nMashinani <b>olish sanasini</b> tanlang.\n❌ — mashina band")


# ---------- Шаг 1: даты ----------
@router.callback_query(CarViewCB.filter(F.action == "book"))
async def book_start(call: CallbackQuery, callback_data: CarViewCB, state: FSMContext, lang: str):
    car = await fetchone("SELECT * FROM cars WHERE id = ? AND status != 'repair'", (callback_data.id,))
    if not car:
        return await call.answer(tr(lang, "Эта машина сейчас недоступна", "Bu mashina hozir mavjud emas"),
                                 show_alert=True)
    client = await get_or_create_client(call.from_user.id, call.from_user.full_name)
    if client["blacklisted"]:
        return await call.answer(blocked_text(lang), show_alert=True)

    await state.clear()
    await state.set_state(Book.start)
    t = today()
    await state.update_data(car_id=car["id"], car_name=car["name"], price=car["price_per_day"],
                            deposit=car["deposit"], stage="start", year=t.year, month=t.month)
    await call.message.answer(pick_start_text(lang, car["name"]),
                              reply_markup=await _calendar_for(state, t.year, t.month, lang))
    await call.answer()


@router.callback_query(CalCB.filter(F.action == "noop"))
async def cal_noop(call: CallbackQuery):
    await call.answer()


@router.callback_query(CalCB.filter(F.action == "nav"), StateFilter(Book.start, Book.end))
async def cal_nav(call: CallbackQuery, callback_data: CalCB, state: FSMContext, lang: str):
    year, month = map(int, callback_data.value.split("-"))
    await state.update_data(year=year, month=month)
    with suppress(TelegramBadRequest):
        await call.message.edit_reply_markup(reply_markup=await _calendar_for(state, year, month, lang))
    await call.answer()


@router.callback_query(CalCB.filter(F.action == "day"), Book.start)
async def pick_start(call: CallbackQuery, callback_data: CalCB, state: FSMContext, lang: str):
    data = await state.get_data()
    day = date.fromisoformat(callback_data.value)
    if not can_start(day, await busy_ranges(data["car_id"])):
        return await call.answer(tr(lang, "Эта дата уже занята, выберите другую", "Bu sana band, boshqasini tanlang"),
                                 show_alert=True)
    await state.update_data(start=day.isoformat(), stage="end")
    await state.set_state(Book.end)
    with suppress(TelegramBadRequest):
        await call.message.edit_text(
            tr(lang, f"<b>📅 {escape(data['car_name'])}</b>\n\nПолучение: <b>{d(day.isoformat())}</b>\n"
                     "Теперь выберите <b>дату возврата</b>.",
               f"<b>📅 {escape(data['car_name'])}</b>\n\nOlish: <b>{d(day.isoformat())}</b>\n"
               "Endi <b>qaytarish sanasini</b> tanlang."),
            reply_markup=await _calendar_for(state, day.year, day.month, lang),
        )
    await call.answer()


@router.callback_query(CalCB.filter(F.action == "day"), Book.end)
async def pick_end(call: CallbackQuery, callback_data: CalCB, state: FSMContext, lang: str):
    data = await state.get_data()
    start = date.fromisoformat(data["start"])
    end = date.fromisoformat(callback_data.value)
    ranges = await busy_ranges(data["car_id"])
    if not (start < end <= latest_end(start, ranges)):
        return await call.answer(tr(lang, "Эту дату выбрать нельзя", "Bu sanani tanlab bo'lmaydi"), show_alert=True)

    days = rent_days(data["start"], end.isoformat())
    total = days * data["price"]
    await state.update_data(end=end.isoformat(), total=total)
    await state.set_state(Book.summary)

    kb = InlineKeyboardBuilder()
    kb.button(text=tr(lang, "✅ Далее", "✅ Davom etish"), callback_data=FlowCB(action="next"), style=GREEN)
    kb.button(text=tr(lang, "📅 Изменить даты", "📅 Sanalarni o'zgartirish"), callback_data=FlowCB(action="dates"))
    kb.adjust(1)
    deposit = ""
    if data["deposit"]:
        deposit = tr(lang, f"🔒 Залог: {money(data['deposit'], lang)} (возвращается)\n",
                     f"🔒 Garov: {money(data['deposit'], lang)} (qaytariladi)\n")
    with suppress(TelegramBadRequest):
        await call.message.edit_text(
            f"<b>🚗 {escape(data['car_name'])}</b>\n\n"
            f"📅 {d(data['start'])} — {d(end.isoformat())} ({days} {days_word(lang)})\n"
            f"💵 {tr(lang, 'Аренда', 'Ijara')}: {days} × {money(data['price'], lang)} = <b>{money(total, lang)}</b>\n"
            + deposit
            + tr(lang, "\nОплата при получении машины.", "\nTo'lov mashinani olganda."),
            reply_markup=kb.as_markup(),
        )
    await call.answer()


@router.callback_query(FlowCB.filter(F.action == "dates"), Book.summary)
async def change_dates(call: CallbackQuery, state: FSMContext, lang: str):
    data = await state.get_data()
    await state.update_data(stage="start")
    await state.set_state(Book.start)
    t = today()
    with suppress(TelegramBadRequest):
        await call.message.edit_text(pick_start_text(lang, data["car_name"]),
                                     reply_markup=await _calendar_for(state, t.year, t.month, lang))
    await call.answer()


# ---------- Шаг 2: данные клиента ----------
@router.callback_query(FlowCB.filter(F.action == "next"), Book.summary)
async def to_client_data(call: CallbackQuery, state: FSMContext, lang: str):
    with suppress(TelegramBadRequest):
        await call.message.edit_reply_markup(reply_markup=None)
    await next_step(call.message, call.from_user.id, state, lang)
    await call.answer()


async def next_step(message: Message, tg_id: int, state: FSMContext, lang: str):
    """Спрашивает то, чего ещё нет: телефон, паспорт, права. Потом — подтверждение."""
    client = await fetchone("SELECT * FROM clients WHERE tg_id = ?", (tg_id,))
    if not client["phone"]:
        await state.set_state(Book.phone)
        return await message.answer(
            tr(lang, "📱 Отправьте номер телефона — нажмите кнопку ниже или напишите номер.",
               "📱 Telefon raqamingizni yuboring — pastdagi tugmani bosing yoki raqamni yozing."),
            reply_markup=contact_kb(lang),
        )
    if not (client["passport_photo"] and os.path.exists(client["passport_photo"])):
        await state.set_state(Book.passport)
        return await message.answer(tr(lang, "🪪 Пришлите фото <b>паспорта</b> (страница с фото).",
                                       "🪪 <b>Pasportingiz</b> rasmini yuboring (rasmli sahifa)."))
    if not (client["license_photo"] and os.path.exists(client["license_photo"])):
        await state.set_state(Book.license)
        return await message.answer(tr(lang, "🚘 Теперь фото <b>водительского удостоверения</b>.",
                                       "🚘 Endi <b>haydovchilik guvohnomasi</b> rasmini yuboring."))

    data = await state.get_data()
    await state.set_state(Book.confirm)
    kb = InlineKeyboardBuilder()
    kb.button(text=tr(lang, "✅ Отправить заявку", "✅ Arizani yuborish"), callback_data=FlowCB(action="confirm"), style=GREEN)
    kb.button(text=tr(lang, "✖️ Отмена", "✖️ Bekor qilish"), callback_data=CANCEL, style=RED)
    kb.adjust(1)
    deposit = (tr(lang, f" + залог {money(data['deposit'], lang)}", f" + garov {money(data['deposit'], lang)}")
               if data["deposit"] else "")
    await message.answer(
        tr(lang, "<b>Проверьте заявку</b>", "<b>Arizani tekshiring</b>") + "\n\n"
        f"🚗 {escape(data['car_name'])}\n"
        f"📅 {d(data['start'])} — {d(data['end'])}\n"
        f"💵 {money(data['total'], lang)}{deposit}\n"
        f"👤 {escape(client['full_name'])}, {escape(client['phone'])}\n"
        + tr(lang, "🪪 Документы: загружены ✅\n\nПосле отправки владелец подтвердит бронь, и вам придёт сообщение.",
             "🪪 Hujjatlar: yuklangan ✅\n\nYuborganingizdan so'ng egasi bronni tasdiqlaydi va sizga xabar keladi."),
        reply_markup=kb.as_markup(),
    )


@router.message(Book.phone, F.contact)
async def got_contact(message: Message, state: FSMContext, lang: str):
    if message.contact.user_id and message.contact.user_id != message.from_user.id:
        return await message.answer(tr(lang, "Пожалуйста, отправьте свой номер кнопкой ниже.",
                                       "Iltimos, o'z raqamingizni pastdagi tugma orqali yuboring."))
    phone = message.contact.phone_number
    if not phone.startswith("+"):
        phone = "+" + phone
    name = " ".join(filter(None, [message.contact.first_name, message.contact.last_name]))
    await execute(
        "UPDATE clients SET phone = ?, full_name = CASE WHEN full_name = '' THEN ? ELSE full_name END "
        "WHERE tg_id = ?",
        (phone, name, message.from_user.id),
    )
    await message.answer(tr(lang, "Спасибо! ✅", "Rahmat! ✅"), reply_markup=main_menu(lang))
    await next_step(message, message.from_user.id, state, lang)


@router.message(Book.phone, F.text, ~F.text.in_(MENU_TEXTS))
async def got_phone_text(message: Message, state: FSMContext, lang: str):
    digits = re.sub(r"\D", "", message.text)
    if len(digits) < 9 or len(digits) > 15:
        return await message.answer(tr(lang, "Не похоже на номер. Пример: <code>+998 90 123 45 67</code>",
                                       "Raqamga o'xshamayapti. Misol: <code>+998 90 123 45 67</code>"))
    phone = "+" + digits if len(digits) > 9 else "+998" + digits
    await execute("UPDATE clients SET phone = ? WHERE tg_id = ?", (phone, message.from_user.id))
    await message.answer(tr(lang, "Спасибо! ✅", "Rahmat! ✅"), reply_markup=main_menu(lang))
    await next_step(message, message.from_user.id, state, lang)


@router.message(Book.phone, F.text.in_(both(BTN_CANCEL_TEXT)))
async def phone_cancel(message: Message, state: FSMContext, lang: str):
    await state.clear()
    await message.answer(tr(lang, "Бронирование отменено", "Bron qilish bekor qilindi"), reply_markup=main_menu(lang))


async def _save_document(message: Message, bot: Bot, kind: str, lang: str) -> bool:
    file = None
    if message.photo:
        file = message.photo[-1]
    elif message.document and (message.document.mime_type or "").startswith("image/"):
        file = message.document
    if not file:
        await message.answer(tr(lang, "Нужна фотография документа 📷", "Hujjat rasmi kerak 📷"))
        return False
    client = await fetchone("SELECT id FROM clients WHERE tg_id = ?", (message.from_user.id,))
    folder = os.path.join(FILES_DIR, "clients")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"{client['id']}_{kind}.jpg")
    await bot.download(file, destination=path)
    column = "passport_photo" if kind == "passport" else "license_photo"
    await execute(f"UPDATE clients SET {column} = ? WHERE id = ?", (path, client["id"]))
    return True


@router.message(Book.passport)
async def got_passport(message: Message, state: FSMContext, bot: Bot, lang: str):
    if await _save_document(message, bot, "passport", lang):
        await next_step(message, message.from_user.id, state, lang)


@router.message(Book.license)
async def got_license(message: Message, state: FSMContext, bot: Bot, lang: str):
    if await _save_document(message, bot, "license", lang):
        await next_step(message, message.from_user.id, state, lang)


# ---------- Шаг 3: отправка заявки ----------
@router.callback_query(FlowCB.filter(F.action == "confirm"), Book.confirm)
async def confirm(call: CallbackQuery, state: FSMContext, admin_bot: Bot, lang: str):
    data = await state.get_data()
    client = await fetchone("SELECT * FROM clients WHERE tg_id = ?", (call.from_user.id,))
    if client["blacklisted"]:
        await state.clear()
        return await call.message.edit_text(blocked_text(lang))

    start, end = date.fromisoformat(data["start"]), date.fromisoformat(data["end"])
    if overlaps(start, end, await busy_ranges(data["car_id"])):
        await state.clear()
        return await call.message.edit_text(tr(
            lang, "😔 Пока вы оформляли заявку, эти даты заняли. Выберите другие даты или другую машину.",
            "😔 Siz ariza to'ldirayotganingizda bu sanalar band bo'lib qoldi. Boshqa sana yoki mashinani tanlang."))

    booking_id = await execute(
        "INSERT INTO bookings (car_id, client_id, start_date, end_date, total_price, deposit, "
        "status, created_at) VALUES (?, ?, ?, ?, ?, ?, 'pending', ?)",
        (data["car_id"], client["id"], data["start"], data["end"], data["total"],
         data["deposit"], now_str()),
    )
    await state.clear()
    phone = ""
    if OWNER_PHONE:
        phone = tr(lang, f"Срочный вопрос — звоните: {escape(OWNER_PHONE)}",
                   f"Shoshilinch savol bo'lsa — qo'ng'iroq qiling: {escape(OWNER_PHONE)}")
    await call.message.edit_text(
        tr(lang, f"✅ <b>Заявка #{booking_id} отправлена!</b>\n\nВладелец проверит её и подтвердит. Ответ придёт сюда.\n",
           f"✅ <b>#{booking_id} ariza yuborildi!</b>\n\nEgasi uni tekshirib tasdiqlaydi. Javob shu yerga keladi.\n")
        + phone
    )
    await notify_admins_new_booking(admin_bot, booking_id)
    await call.answer()


# Подсказка, если клиент пишет текст, когда нужно нажать кнопку
@router.message(StateFilter(Book.start, Book.end, Book.summary, Book.confirm), ~F.text.in_(MENU_TEXTS))
async def use_buttons(message: Message, lang: str):
    await message.answer(tr(lang, "Пожалуйста, используйте кнопки выше 👆 или нажмите «Отмена».",
                            "Iltimos, yuqoridagi tugmalardan foydalaning 👆 yoki «Bekor qilish» ni bosing."))
