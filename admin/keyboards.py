from aiogram.filters.callback_data import CallbackData
from aiogram.types import KeyboardButton, ReplyKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

# ---------- Главное меню ----------
BTN_TODAY = "🔔 Сегодня"
BTN_BOOKINGS = "📋 Брони"
BTN_CARS = "🚗 Машины"
BTN_PAYMENTS = "💰 Оплаты"
BTN_CLIENTS = "👥 Клиенты"
BTN_REPORTS = "📊 Отчёты"
BTN_APP = "📱 Приложение"

MENU_TEXTS = {BTN_TODAY, BTN_BOOKINGS, BTN_CARS, BTN_PAYMENTS, BTN_CLIENTS, BTN_REPORTS, BTN_APP}


def main_menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=BTN_TODAY)],
            [KeyboardButton(text=BTN_BOOKINGS), KeyboardButton(text=BTN_CARS)],
            [KeyboardButton(text=BTN_PAYMENTS), KeyboardButton(text=BTN_CLIENTS)],
            [KeyboardButton(text=BTN_REPORTS), KeyboardButton(text=BTN_APP)],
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
    """Запрос клиента на продление аренды."""
    action: str  # ok | no
    id: int
    days: int


CANCEL = "cancel"


def cancel_kb():
    kb = InlineKeyboardBuilder()
    kb.button(text="✖️ Отмена", callback_data=CANCEL)
    return kb.as_markup()


# ---------- Брони ----------
def bookings_menu_kb(new_count: int, overdue_count: int):
    kb = InlineKeyboardBuilder()
    kb.button(text=f"🆕 Новые ({new_count})", callback_data=MenuCB(section="bk", view="new"))
    kb.button(text="📅 Сегодня", callback_data=MenuCB(section="bk", view="today"))
    kb.button(text="📅 Завтра", callback_data=MenuCB(section="bk", view="tomorrow"))
    kb.button(text="🔑 Сейчас в аренде", callback_data=MenuCB(section="bk", view="active"))
    kb.button(text="🗓 Предстоящие", callback_data=MenuCB(section="bk", view="upcoming"))
    kb.button(text=f"⏰ Просрочки ({overdue_count})", callback_data=MenuCB(section="bk", view="overdue"))
    kb.adjust(1, 2, 2, 1)
    return kb.as_markup()


def booking_kb(b: dict):
    kb = InlineKeyboardBuilder()
    s, i = b["status"], b["id"]
    debt = b["total_price"] - b["paid"]

    if s == "pending":
        kb.button(text="✅ Принять", callback_data=BookingCB(action="accept", id=i))
        kb.button(text="❌ Отклонить", callback_data=BookingCB(action="reject", id=i))
    if s == "confirmed":
        kb.button(text="🔑 Выдать машину", callback_data=BookingCB(action="issue", id=i))
    if s == "active":
        kb.button(text="🏁 Машина возвращена", callback_data=BookingCB(action="return", id=i))
    if s in ("confirmed", "active", "completed") and debt > 0:
        kb.button(text="💵 Записать оплату", callback_data=PayCB(action="start", id=i, kind="rent"))
    if s in ("confirmed", "active") and b["deposit_status"] == "none" and b["deposit"] > 0:
        kb.button(text="🔒 Залог принят", callback_data=PayCB(action="start", id=i, kind="deposit_in"))
    if b["deposit_status"] == "held" and s in ("active", "completed", "cancelled"):
        kb.button(text="↩️ Залог возвращён", callback_data=PayCB(action="deposit_out", id=i))
    kb.button(text="📄 Документы клиента", callback_data=BookingCB(action="docs", id=i))
    kb.button(text="💬 Написать клиенту", callback_data=ClientCB(action="write", id=b["client_id"]))
    if s == "confirmed":
        kb.button(text="🚫 Отменить бронь", callback_data=BookingCB(action="cancel", id=i))

    if s == "pending":
        kb.adjust(2, 1)
    else:
        kb.adjust(1)
    return kb.as_markup()
