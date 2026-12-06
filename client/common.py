from html import escape

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from db import get_or_create_client

from .keyboards import BTN_CANCEL_TEXT, BTN_RULES, CANCEL, main_menu
from .texts import RULES, WELCOME

router = Router()


@router.message(CommandStart())
async def start(message: Message, state: FSMContext):
    await state.clear()
    await get_or_create_client(message.from_user.id, message.from_user.full_name)
    await message.answer(WELCOME.format(name=escape(message.from_user.first_name or "")),
                         reply_markup=main_menu())


@router.message(Command("cancel"))
@router.message(F.text == BTN_CANCEL_TEXT)
async def cancel_msg(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Отменено", reply_markup=main_menu())


@router.callback_query(F.data == CANCEL)
async def cancel_cb(call: CallbackQuery, state: FSMContext):
    await state.clear()
    if call.message.photo:
        await call.message.answer("Отменено", reply_markup=main_menu())
    else:
        await call.message.edit_text("Отменено")
    await call.answer()


@router.message(F.text == BTN_RULES)
async def rules(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(RULES, reply_markup=main_menu())
