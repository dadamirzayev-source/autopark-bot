"""Приложение Шавката: подтверждение входа с нового телефона и список устройств."""
from contextlib import suppress
from html import escape

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters.callback_data import CallbackData
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from config import ADMIN_IDS, APK_URL, PANEL_URL
from db import execute, fetchall, fetchone
from utils import d

from .keyboards import BTN_APP

router = Router()


class LoginCB(CallbackData, prefix="lg"):
    action: str  # ok | no | off | alloff
    id: int = 0


async def send_login_request(bot: Bot, session_id: int, device: str, ip: str):
    kb = InlineKeyboardBuilder()
    kb.button(text="✅ Разрешить", callback_data=LoginCB(action="ok", id=session_id))
    kb.button(text="⛔ Запретить", callback_data=LoginCB(action="no", id=session_id))
    kb.adjust(2)
    text = (f"📱 <b>Вход в приложение</b>\n\nУстройство: {escape(device)}\nIP: {escape(ip)}\n\n"
            "Если это не вы — нажмите «Запретить».")
    for admin_id in ADMIN_IDS:
        with suppress(Exception):
            await bot.send_message(admin_id, text, reply_markup=kb.as_markup())


@router.callback_query(LoginCB.filter(F.action.in_({"ok", "no"})))
async def login_answer(call: CallbackQuery, callback_data: LoginCB):
    s = await fetchone("SELECT * FROM sessions WHERE id = ?", (callback_data.id,))
    if not s or s["status"] != "pending":
        with suppress(TelegramBadRequest):
            await call.message.edit_text("⌛ Запрос на вход устарел. Нажмите «Войти» в приложении ещё раз.")
        return await call.answer()
    if callback_data.action == "ok":
        await execute("UPDATE sessions SET status = 'ok' WHERE id = ?", (s["id"],))
        text = f"✅ Вход разрешён: {escape(s['device'] or '')}"
    else:
        await execute("UPDATE sessions SET status = 'denied' WHERE id = ?", (s["id"],))
        text = f"⛔ Вход запрещён: {escape(s['device'] or '')}"
    with suppress(TelegramBadRequest):
        await call.message.edit_text(text)
    await call.answer()


async def app_text_kb():
    devices = await fetchall("SELECT * FROM sessions WHERE status = 'ok' ORDER BY id DESC")
    lines = ["<b>📱 Приложение</b>", ""]
    if PANEL_URL:
        lines.append(f"Адрес: {escape(PANEL_URL)}")
    else:
        lines.append("Адрес ещё не настроен — запустите setup.sh на сервере.")
    lines += [f"Скачать APK: {escape(APK_URL)}", "",
              "При первом запуске приложение спросит адрес — вставьте его.",
              "Вход подтверждается здесь кнопкой «✅ Разрешить».", "",
              f"<b>Устройства с доступом: {len(devices)}</b>"]
    kb = InlineKeyboardBuilder()
    for s in devices:
        seen = d(s["last_seen"] or s["created_at"])
        lines.append(f"• {escape(s['device'] or '?')} — был {seen}")
        kb.button(text=f"⛔ Отключить: {(s['device'] or '?')[:30]}", callback_data=LoginCB(action="off", id=s["id"]))
    if devices:
        kb.button(text="⛔ Отключить все устройства", callback_data=LoginCB(action="alloff"))
    kb.adjust(1)
    return "\n".join(lines), kb.as_markup()


@router.message(F.text == BTN_APP)
async def app_menu(message: Message, state: FSMContext):
    await state.clear()
    text, kb = await app_text_kb()
    await message.answer(text, reply_markup=kb, disable_web_page_preview=True)


@router.callback_query(LoginCB.filter(F.action.in_({"off", "alloff"})))
async def device_off(call: CallbackQuery, callback_data: LoginCB):
    if callback_data.action == "alloff":
        await execute("DELETE FROM sessions")
    else:
        await execute("DELETE FROM sessions WHERE id = ?", (callback_data.id,))
    text, kb = await app_text_kb()
    with suppress(TelegramBadRequest):
        await call.message.edit_text(text, reply_markup=kb, disable_web_page_preview=True)
    await call.answer("Устройство отключено")
