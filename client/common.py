from html import escape

from config import BRAND_NAME

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from db import get_or_create_client
from i18n import both, tr

from .keyboards import BTN_CANCEL_TEXT, BTN_RULES, CANCEL, main_menu
from .texts import RULES, WELCOME

router = Router()


@router.message(CommandStart())
async def start(message: Message, state: FSMContext, lang: str):
    await state.clear()
    await get_or_create_client(message.from_user.id, message.from_user.full_name)
    await message.answer(WELCOME[lang].format(name=escape(message.from_user.first_name or ""), brand=escape(BRAND_NAME)),
                         reply_markup=main_menu(lang))


@router.message(Command("cancel"))
@router.message(F.text.in_(both(BTN_CANCEL_TEXT)))
async def cancel_msg(message: Message, state: FSMContext, lang: str):
    await state.clear()
    await message.answer(tr(lang, "Отменено", "Bekor qilindi"), reply_markup=main_menu(lang))


@router.callback_query(F.data == CANCEL)
async def cancel_cb(call: CallbackQuery, state: FSMContext, lang: str):
    await state.clear()
    text = tr(lang, "Отменено", "Bekor qilindi")
    if call.message.photo:
        await call.message.answer(text, reply_markup=main_menu(lang))
    else:
        await call.message.edit_text(text)
    await call.answer()


@router.message(F.text.in_(both(BTN_RULES)))
async def rules(message: Message, state: FSMContext, lang: str):
    await state.clear()
    await message.answer(RULES[lang].format(brand=escape(BRAND_NAME)), reply_markup=main_menu(lang))
