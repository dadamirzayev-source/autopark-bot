from aiogram.filters.callback_data import CallbackData
from aiogram.types import KeyboardButton, ReplyKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

BTN_CATALOG = "🚗 Выбрать машину"
BTN_MY = "📋 Мои брони"
BTN_CONTACT = "💬 Связаться с владельцем"
BTN_RULES = "ℹ️ Условия аренды"
BTN_CANCEL_TEXT = "✖️ Отмена"

MENU_TEXTS = {BTN_CATALOG, BTN_MY, BTN_CONTACT, BTN_RULES, BTN_CANCEL_TEXT}


def main_menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=BTN_CATALOG)],
            [KeyboardButton(text=BTN_MY), KeyboardButton(text=BTN_CONTACT)],
            [KeyboardButton(text=BTN_RULES)],
        ],
        resize_keyboard=True,
    )


def contact_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📱 Отправить мой номер", request_contact=True)],
            [KeyboardButton(text=BTN_CANCEL_TEXT)],
        ],
        resize_keyboard=True,
        one_time_keyboard=True,
    )


class CarViewCB(CallbackData, prefix="cv"):
    action: str  # open | book | list
    id: int = 0


class CalCB(CallbackData, prefix="cal"):
    action: str  # day | nav | noop
    value: str = ""


class FlowCB(CallbackData, prefix="bf"):
    action: str  # next | dates | confirm


class MyCB(CallbackData, prefix="my"):
    action: str  # cancel | ext | extdays
    id: int
    days: int = 0


CANCEL = "c_cancel"


def cancel_kb():
    kb = InlineKeyboardBuilder()
    kb.button(text="✖️ Отмена", callback_data=CANCEL)
    return kb.as_markup()
