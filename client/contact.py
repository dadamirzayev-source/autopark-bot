"""Связь с владельцем. Ответы Шавката приходят клиенту через этот же бот."""
from html import escape

from aiogram import Bot, F, Router
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import Message

from admin.clients import notify_admins_client_message
from config import OWNER_PHONE
from db import get_or_create_client
from i18n import both, tr

from .keyboards import BTN_CONTACT, BTN_CONTACT_OLD, MENU_TEXTS, cancel_kb

router = Router()


class Contact(StatesGroup):
    text = State()


@router.message(F.text.in_(both(BTN_CONTACT) | both(BTN_CONTACT_OLD)))
async def contact_start(message: Message, state: FSMContext, lang: str):
    await state.clear()
    await get_or_create_client(message.from_user.id, message.from_user.full_name)
    await state.set_state(Contact.text)
    phone = ""
    if OWNER_PHONE:
        phone = tr(lang, f"\n\n📞 Или позвоните: {escape(OWNER_PHONE)}", f"\n\n📞 Yoki qo'ng'iroq qiling: {escape(OWNER_PHONE)}")
    await message.answer(tr(lang, "✍️ Напишите ваш вопрос — владелец ответит здесь.",
                            "✍️ Savolingizni yozing — egasi shu yerda javob beradi.") + phone,
                         reply_markup=cancel_kb(lang))


async def _forward(message: Message, admin_bot: Bot, lang: str):
    await get_or_create_client(message.from_user.id, message.from_user.full_name)
    await notify_admins_client_message(admin_bot, message.from_user.id,
                                       message.from_user.full_name, message.text)
    await message.answer(tr(lang, "✅ Сообщение отправлено владельцу. Ответ придёт сюда.",
                            "✅ Xabar egasiga yuborildi. Javob shu yerga keladi."))


@router.message(Contact.text, F.text, ~F.text.in_(MENU_TEXTS))
async def contact_send(message: Message, state: FSMContext, admin_bot: Bot, lang: str):
    await state.clear()
    await _forward(message, admin_bot, lang)


# Любой обычный текст вне сценариев тоже передаём владельцу —
# так клиент может просто отвечать на сообщения Шавката.
fallback = Router()


@fallback.message(StateFilter(None), F.text, ~F.text.in_(MENU_TEXTS), ~F.text.startswith("/"))
async def any_text(message: Message, admin_bot: Bot, lang: str):
    await _forward(message, admin_bot, lang)
