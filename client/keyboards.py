from aiogram.filters.callback_data import CallbackData
from aiogram.types import KeyboardButton, ReplyKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from i18n import BTN_LANG, both, tr

BTN_CATALOG = {"ru": "🚗 Выбрать машину", "uz": "🚗 Mashina tanlash"}
BTN_MY = {"ru": "📋 Мои брони", "uz": "📋 Mening bronlarim"}
BTN_CONTACT = {"ru": "💬 Связаться с владельцем", "uz": "💬 Egasi bilan bog'lanish"}
BTN_RULES = {"ru": "ℹ️ Условия аренды", "uz": "ℹ️ Ijara shartlari"}
BTN_CANCEL_TEXT = {"ru": "✖️ Отмена", "uz": "✖️ Bekor qilish"}

MENU_TEXTS = set().union(*(both(b) for b in (BTN_CATALOG, BTN_MY, BTN_CONTACT, BTN_RULES,
                                              BTN_CANCEL_TEXT, BTN_LANG)))


def main_menu(lang: str) -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=BTN_CATALOG[lang])],
            [KeyboardButton(text=BTN_MY[lang]), KeyboardButton(text=BTN_CONTACT[lang])],
            [KeyboardButton(text=BTN_RULES[lang]), KeyboardButton(text=BTN_LANG[lang])],
        ],
        resize_keyboard=True,
    )


def contact_kb(lang: str) -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=tr(lang, "📱 Отправить мой номер", "📱 Raqamimni yuborish"), request_contact=True)],
            [KeyboardButton(text=BTN_CANCEL_TEXT[lang])],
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


def cancel_kb(lang: str):
    kb = InlineKeyboardBuilder()
    kb.button(text=tr(lang, "✖️ Отмена", "✖️ Bekor qilish"), callback_data=CANCEL)
    return kb.as_markup()
