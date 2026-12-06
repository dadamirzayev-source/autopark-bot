from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from i18n import tr

from .keyboards import CANCEL, main_menu

router = Router()


def help_text(lang: str) -> str:
    if lang == "uz":
        return (
            "<b>Avtopark boshqaruv paneli</b>\n\n"
            "🔔 <b>Bugun</b> — kimga mashina berish, kimdan qabul qilish, kechikishlar, hujjatlar\n"
            "📋 <b>Bronlar</b> — yangi bronlar, qabul qilish/rad etish, mashinani berish va qaytarish\n"
            "🚗 <b>Mashinalar</b> — holati, sug'urta/texnik ko'rik/texxizmat sanalari, mashina qo'shish\n"
            "💰 <b>To'lovlar</b> — qarzdorlar, garovlar, oxirgi to'lovlar\n"
            "👥 <b>Mijozlar</b> — qidirish, qora ro'yxat, mijozga yozish\n"
            "📊 <b>Hisobotlar</b> — kun, hafta, oy bo'yicha daromad\n"
            "📱 <b>Ilova</b> — panel manzili, APK, qurilmalar\n"
            "🌐 <b>Til</b> — tilni o'zgartirish\n\n"
            "Har kuni ertalab 9:00 da bot xulosa yuboradi, 20:00 da esa kechikishlarni tekshiradi.\n"
            "/cancel — joriy kiritishni bekor qilish"
        )
    return (
        "<b>Панель управления автопарком</b>\n\n"
        "🔔 <b>Сегодня</b> — кого выдать, кого принять, просрочки, документы\n"
        "📋 <b>Брони</b> — новые брони, принять/отклонить, выдача и возврат машины\n"
        "🚗 <b>Машины</b> — статусы, даты страховки/техосмотра/ТО, добавить машину\n"
        "💰 <b>Оплаты</b> — должники, залоги, последние оплаты\n"
        "👥 <b>Клиенты</b> — поиск, чёрный список, написать клиенту\n"
        "📊 <b>Отчёты</b> — доход за день, неделю, месяц\n"
        "📱 <b>Приложение</b> — адрес панели, APK, устройства\n"
        "🌐 <b>Язык</b> — сменить язык\n\n"
        "Каждое утро в 9:00 бот присылает сводку, а в 20:00 — проверку просрочек.\n"
        "/cancel — отменить текущий ввод"
    )


@router.message(CommandStart())
@router.message(Command("menu"))
@router.message(Command("help"))
async def start(message: Message, state: FSMContext, lang: str):
    await state.clear()
    await message.answer(help_text(lang), reply_markup=main_menu(lang))


@router.message(Command("cancel"))
async def cancel_cmd(message: Message, state: FSMContext, lang: str):
    await state.clear()
    await message.answer(tr(lang, "Отменено", "Bekor qilindi"), reply_markup=main_menu(lang))


@router.callback_query(F.data == CANCEL)
async def cancel_cb(call: CallbackQuery, state: FSMContext, lang: str):
    await state.clear()
    await call.message.edit_text(tr(lang, "Отменено", "Bekor qilindi"))
    await call.answer()
