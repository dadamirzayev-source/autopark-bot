"""Выбор языка: при первом входе, по кнопке «🌐 Til / Язык» и командой /lang.
Работает и для клиентов, и для Шавката."""
from contextlib import suppress
from html import escape

from aiogram import F, Router
from aiogram.dispatcher.event.bases import SkipHandler
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.filters.callback_data import CallbackData
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from config import ADMIN_IDS, BRAND_NAME
from i18n import BTN_LANG, LANG_DONE, LANG_PROMPT, both, set_lang

router = Router(name="lang")


class LangCB(CallbackData, prefix="lang"):
    lang: str


def lang_kb():
    kb = InlineKeyboardBuilder()
    kb.button(text="🇺🇿 O'zbekcha", callback_data=LangCB(lang="uz"), style="primary")
    kb.button(text="🇷🇺 Русский", callback_data=LangCB(lang="ru"), style="primary")
    kb.adjust(2)
    return kb.as_markup()


@router.message(Command("myid"))
async def my_id(message: Message):
    await message.answer(f"Telegram ID: <code>{message.from_user.id}</code>")


@router.message(CommandStart(deep_link=True, magic=F.args.startswith("link_")))
async def link_from_office(message: Message, command: CommandObject, state: FSMContext, lang: str, lang_set: bool):
    """Клиент из офиса отсканировал QR-код: привязываем его Telegram к карточке."""
    from db import attach_telegram, fetchone
    user = message.from_user
    await state.clear()
    if user.id in ADMIN_IDS:
        return await message.answer("ℹ️ Bu havola mijoz uchun — uni mijoz skanerlashi kerak.\n"
                                    "ℹ️ Это ссылка для клиента — её должен отсканировать клиент.")
    token = (command.args or "")[5:]
    client = await fetchone("SELECT * FROM clients WHERE link_token = ?", (token,)) if token else None
    if not client:
        await message.answer("⚠️ Havola eskirgan. Ofisdan yangisini so'rang.\n⚠️ Ссылка устарела. Попросите новую в офисе.")
    else:
        await attach_telegram(client["id"], user.id, user.full_name)
        await message.answer(f"✅ <b>{escape(BRAND_NAME)}</b>\n\n"
                             "Siz botga ulandingiz: bronlaringiz va eslatmalar shu yerda bo'ladi.\n"
                             "Вы подключены к боту: здесь ваши брони и напоминания.")
    if not lang_set:
        return await message.answer(LANG_PROMPT, reply_markup=lang_kb())
    from client.keyboards import main_menu
    from client.texts import WELCOME
    await message.answer(WELCOME[lang].format(name=escape(user.first_name or ""), brand=escape(BRAND_NAME)),
                         reply_markup=main_menu(lang))


@router.message(Command("lang"))
@router.message(F.text.in_(both(BTN_LANG)))
async def ask_lang(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(LANG_PROMPT, reply_markup=lang_kb())


@router.message()
async def first_time(message: Message, lang_set: bool):
    """Пока человек не выбрал язык — сначала просим выбрать."""
    if lang_set:
        raise SkipHandler()
    await message.answer(LANG_PROMPT, reply_markup=lang_kb())


@router.callback_query(LangCB.filter())
async def chosen(call: CallbackQuery, callback_data: LangCB, state: FSMContext):
    lang = callback_data.lang if callback_data.lang in ("uz", "ru") else "ru"
    await set_lang(call.from_user.id, lang)
    await state.clear()
    with suppress(TelegramBadRequest):
        await call.message.edit_text(LANG_DONE[lang])
    user = call.from_user
    if user.id in ADMIN_IDS:
        from admin.common import help_text
        from admin.keyboards import main_menu
        await call.message.answer(help_text(lang), reply_markup=main_menu(lang))
    else:
        from client.keyboards import main_menu
        from client.texts import WELCOME
        from db import get_or_create_client
        await get_or_create_client(user.id, user.full_name)
        await call.message.answer(WELCOME[lang].format(name=escape(user.first_name or ""), brand=escape(BRAND_NAME)),
                                  reply_markup=main_menu(lang))
    await call.answer()


# ---------- Устаревшие кнопки ----------
# Если кнопку не обработал ни один раздел (старое сообщение, шаг уже закрыт) —
# не молчим, а объясняем и предлагаем начать заново.
stale_router = Router(name="stale")


@stale_router.callback_query()
async def stale_button(call: CallbackQuery, state: FSMContext, lang: str):
    await state.clear()
    await call.answer("⌛ " + ("Bu tugma eskirgan. Qaytadan boshlang 👇" if lang == "uz"
                              else "Эта кнопка устарела. Начните заново 👇"), show_alert=True)
    if call.from_user.id in ADMIN_IDS:
        from admin.keyboards import main_menu
    else:
        from client.keyboards import main_menu
    with suppress(TelegramBadRequest):
        await call.message.edit_reply_markup(reply_markup=None)
    await call.message.answer("👇", reply_markup=main_menu(lang))
