from aiogram.filters.callback_data import CallbackData
from aiogram.types import KeyboardButton, ReplyKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from config import BRAND_NAME
from i18n import BTN_LANG, both, tr

BTN_CATALOG = {"ru": "🚗 Выбрать машину", "uz": "🚗 Mashina tanlash"}
BTN_EXTEND = {"ru": "🔄 Продлить аренду", "uz": "🔄 Ijarani uzaytirish"}
BTN_MY = {"ru": "📋 Мои брони", "uz": "📋 Mening bronlarim"}
BTN_CONTACT = {"ru": f"💬 Связаться с {BRAND_NAME}", "uz": f"💬 {BRAND_NAME} bilan bog'lanish"}
# старое название — кнопки у клиентов, которые ещё не обновили меню
BTN_CONTACT_OLD = {"ru": "💬 Связь с владельцем", "uz": "💬 Egasi bilan aloqa"}
BTN_RULES = {"ru": "ℹ️ Условия", "uz": "ℹ️ Shartlar"}
BTN_CANCEL_TEXT = {"ru": "✖️ Отмена", "uz": "✖️ Bekor qilish"}

MENU_TEXTS = set().union(*(both(b) for b in (BTN_CATALOG, BTN_EXTEND, BTN_MY, BTN_CONTACT, BTN_CONTACT_OLD, BTN_RULES,
                                              BTN_CANCEL_TEXT, BTN_LANG)))


# Цвет кнопок (Bot API 9.4+): "primary" — синий, "success" — зелёный, "danger" — красный.
# В старых версиях Telegram кнопки просто будут обычного цвета.
BLUE, GREEN, RED = "primary", "success", "danger"


def main_menu(lang: str) -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=BTN_CATALOG[lang], style=BLUE), KeyboardButton(text=BTN_MY[lang], style=BLUE)],
            [KeyboardButton(text=BTN_EXTEND[lang], style=BLUE), KeyboardButton(text=BTN_RULES[lang], style=BLUE)],
            [KeyboardButton(text=BTN_CONTACT[lang], style=GREEN)],
            [KeyboardButton(text=BTN_LANG[lang])],
        ],
        resize_keyboard=True,
        input_field_placeholder=tr(lang, "Выберите действие 👇", "Amalni tanlang 👇"),
    )


def contact_kb(lang: str) -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=tr(lang, "📱 Отправить мой номер", "📱 Raqamimni yuborish"), request_contact=True, style=GREEN)],
            [KeyboardButton(text=BTN_CANCEL_TEXT[lang], style=RED)],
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


class PickCB(CallbackData, prefix="pk"):
    what: str   # rate | months
    value: str


class MyCB(CallbackData, prefix="my"):
    action: str  # cancel | ext | extdays
    id: int
    days: int = 0


CANCEL = "c_cancel"


def cancel_kb(lang: str):
    kb = InlineKeyboardBuilder()
    kb.button(text=tr(lang, "✖️ Отмена", "✖️ Bekor qilish"), callback_data=CANCEL, style=RED)
    return kb.as_markup()
