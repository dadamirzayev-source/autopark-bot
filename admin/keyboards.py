from aiogram.filters.callback_data import CallbackData
from aiogram.types import KeyboardButton, ReplyKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from i18n import BTN_LANG, both, tr

# ---------- Главное меню ----------
BTN_TODAY = {"ru": "🔔 Сегодня", "uz": "🔔 Bugun"}
BTN_BOOKINGS = {"ru": "📋 Брони", "uz": "📋 Bronlar"}
BTN_CARS = {"ru": "🚗 Машины", "uz": "🚗 Mashinalar"}
BTN_PAYMENTS = {"ru": "💰 Оплаты", "uz": "💰 To'lovlar"}
BTN_CLIENTS = {"ru": "👥 Клиенты", "uz": "👥 Mijozlar"}
BTN_REPORTS = {"ru": "📊 Отчёты", "uz": "📊 Hisobotlar"}
BTN_APP = {"ru": "📱 Приложение", "uz": "📱 Ilova"}

MENU_TEXTS = set().union(*(both(b) for b in (BTN_TODAY, BTN_BOOKINGS, BTN_CARS, BTN_PAYMENTS,
                                              BTN_CLIENTS, BTN_REPORTS, BTN_APP, BTN_LANG)))


def main_menu(lang: str) -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=BTN_TODAY[lang])],
            [KeyboardButton(text=BTN_BOOKINGS[lang]), KeyboardButton(text=BTN_CARS[lang])],
            [KeyboardButton(text=BTN_PAYMENTS[lang]), KeyboardButton(text=BTN_CLIENTS[lang])],
            [KeyboardButton(text=BTN_REPORTS[lang]), KeyboardButton(text=BTN_APP[lang])],
            [KeyboardButton(text=BTN_LANG[lang])],
        ],
        resize_keyboard=True,
    )


# ---------- Callback data ----------
class MenuCB(CallbackData, prefix="m"):
    section: str
    view: str


class BookingCB(CallbackData, prefix="b"):
    action: str
    id: int


class CarCB(CallbackData, prefix="c"):
    action: str
    id: int = 0
    value: str = ""


class PayCB(CallbackData, prefix="p"):
    action: str
    id: int
    kind: str = "rent"
    method: str = ""


class ClientCB(CallbackData, prefix="cl"):
    action: str
    id: int


class ReportCB(CallbackData, prefix="r"):
    period: str


class ExtCB(CallbackData, prefix="ext"):
    """Продление аренды: запрос клиента или Шавкат сам."""
    action: str  # q (показать расчёт) | ok | no
    id: int
    days: int
    months: int = 0


CANCEL = "cancel"


def cancel_kb(lang: str):
    kb = InlineKeyboardBuilder()
    kb.button(text=tr(lang, "✖️ Отмена", "✖️ Bekor qilish"), callback_data=CANCEL)
    return kb.as_markup()


# ---------- Брони ----------
def bookings_menu_kb(new_count: int, overdue_count: int, lang: str):
    kb = InlineKeyboardBuilder()
    kb.button(text=tr(lang, f"🆕 Новые ({new_count})", f"🆕 Yangi ({new_count})"),
              callback_data=MenuCB(section="bk", view="new"))
    kb.button(text=tr(lang, "📅 Сегодня", "📅 Bugun"), callback_data=MenuCB(section="bk", view="today"))
    kb.button(text=tr(lang, "📅 Завтра", "📅 Ertaga"), callback_data=MenuCB(section="bk", view="tomorrow"))
    kb.button(text=tr(lang, "🔑 Сейчас в аренде", "🔑 Hozir ijarada"), callback_data=MenuCB(section="bk", view="active"))
    kb.button(text=tr(lang, "🗓 Предстоящие", "🗓 Kelgusi"), callback_data=MenuCB(section="bk", view="upcoming"))
    kb.button(text=tr(lang, f"⏰ Просрочки ({overdue_count})", f"⏰ Kechikkanlar ({overdue_count})"),
              callback_data=MenuCB(section="bk", view="overdue"))
    kb.adjust(1, 2, 2, 1)
    return kb.as_markup()


def booking_kb(b: dict, lang: str = "ru"):
    kb = InlineKeyboardBuilder()
    s, i = b["status"], b["id"]
    debt = b["total_price"] - b["paid"]

    if s == "pending":
        kb.button(text=tr(lang, "✅ Принять", "✅ Qabul qilish"), callback_data=BookingCB(action="accept", id=i), style="success")
        kb.button(text=tr(lang, "❌ Отклонить", "❌ Rad etish"), callback_data=BookingCB(action="reject", id=i), style="danger")
    if s == "confirmed":
        kb.button(text=tr(lang, "🔑 Выдать машину", "🔑 Mashinani berish"), callback_data=BookingCB(action="issue", id=i), style="primary")
    if s == "active":
        kb.button(text=tr(lang, "🏁 Машина возвращена", "🏁 Mashina qaytarildi"),
                  callback_data=BookingCB(action="return", id=i), style="primary")
    if s in ("confirmed", "active"):
        kb.button(text=tr(lang, "⏩ Продлить аренду", "⏩ Ijarani uzaytirish"), callback_data=BookingCB(action="extend", id=i))
    if s in ("pending", "confirmed", "active"):
        if not b["total_price"]:
            kb.button(text=tr(lang, "💵 Указать цену", "💵 Narxni kiritish"), callback_data=BookingCB(action="price", id=i),
                      style="primary")
        else:
            kb.button(text=tr(lang, "✏️ Изменить цену", "✏️ Narxni o'zgartirish"), callback_data=BookingCB(action="price", id=i))
    if s in ("confirmed", "active", "completed") and debt > 0:
        kb.button(text=tr(lang, "💵 Записать оплату", "💵 To'lovni yozish"),
                  callback_data=PayCB(action="start", id=i, kind="rent"))
    if s in ("confirmed", "active") and b["deposit_status"] == "none" and b["deposit"] > 0:
        kb.button(text=tr(lang, "🔒 Залог принят", "🔒 Garov olindi"),
                  callback_data=PayCB(action="start", id=i, kind="deposit_in"))
    if b["deposit_status"] == "held" and s in ("active", "completed", "cancelled"):
        kb.button(text=tr(lang, "↩️ Залог возвращён", "↩️ Garov qaytarildi"), callback_data=PayCB(action="deposit_out", id=i))
    kb.button(text=tr(lang, "📄 Документы клиента", "📄 Mijoz hujjatlari"), callback_data=BookingCB(action="docs", id=i))
    kb.button(text=tr(lang, "💬 Написать клиенту", "💬 Mijozga yozish"), callback_data=ClientCB(action="write", id=b["client_id"]))
    if s == "confirmed":
        kb.button(text=tr(lang, "🚫 Отменить бронь", "🚫 Bronni bekor qilish"), callback_data=BookingCB(action="cancel", id=i), style="danger")

    if s == "pending":
        kb.adjust(2, 1)
    else:
        kb.adjust(1)
    return kb.as_markup()
