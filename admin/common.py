from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from .keyboards import CANCEL, main_menu

router = Router()

HELP = (
    "<b>Панель управления автопарком</b>\n\n"
    "🔔 <b>Сегодня</b> — кого выдать, кого принять, просрочки, документы\n"
    "📋 <b>Брони</b> — новые брони, принять/отклонить, выдача и возврат машины\n"
    "🚗 <b>Машины</b> — статусы, даты страховки/техосмотра/ТО, добавить машину\n"
    "💰 <b>Оплаты</b> — должники, залоги, последние оплаты\n"
    "👥 <b>Клиенты</b> — поиск, чёрный список, написать клиенту\n"
    "📊 <b>Отчёты</b> — доход за день, неделю, месяц\n"
    "📱 <b>Приложение</b> — адрес панели, APK, устройства\n\n"
    "Каждое утро в 9:00 бот присылает сводку, а в 20:00 — проверку просрочек.\n"
    "/cancel — отменить текущий ввод"
)


@router.message(CommandStart())
@router.message(Command("menu"))
async def start(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(HELP, reply_markup=main_menu())


@router.message(Command("help"))
async def help_cmd(message: Message):
    await message.answer(HELP, reply_markup=main_menu())


@router.message(Command("cancel"))
async def cancel_cmd(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Отменено", reply_markup=main_menu())


@router.callback_query(F.data == CANCEL)
async def cancel_cb(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await call.message.edit_text("Отменено")
    await call.answer()
