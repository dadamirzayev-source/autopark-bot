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

from .keyboards import BTN_CONTACT, MENU_TEXTS, cancel_kb

router = Router()


class Contact(StatesGroup):
    text = State()


@router.message(F.text == BTN_CONTACT)
async def contact_start(message: Message, state: FSMContext):
    await state.clear()
    await get_or_create_client(message.from_user.id, message.from_user.full_name)
    await state.set_state(Contact.text)
    phone = f"\n\n📞 Или позвоните: {escape(OWNER_PHONE)}" if OWNER_PHONE else ""
    await message.answer(f"✍️ Напишите ваш вопрос — владелец ответит здесь.{phone}",
                         reply_markup=cancel_kb())


async def _forward(message: Message, admin_bot: Bot):
    await get_or_create_client(message.from_user.id, message.from_user.full_name)
    await notify_admins_client_message(admin_bot, message.from_user.id,
                                       message.from_user.full_name, message.text)
    await message.answer("✅ Сообщение отправлено владельцу. Ответ придёт сюда.")


@router.message(Contact.text, F.text, ~F.text.in_(MENU_TEXTS))
async def contact_send(message: Message, state: FSMContext, admin_bot: Bot):
    await state.clear()
    await _forward(message, admin_bot)


# Любой обычный текст вне сценариев тоже передаём владельцу —
# так клиент может просто отвечать на сообщения Шавката.
fallback = Router()


@fallback.message(StateFilter(None), F.text, ~F.text.in_(MENU_TEXTS), ~F.text.startswith("/"))
async def any_text(message: Message, admin_bot: Bot):
    await _forward(message, admin_bot)
