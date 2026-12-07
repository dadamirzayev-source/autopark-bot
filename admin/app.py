"""Приложение Шавката: подтверждение входа с нового телефона и список устройств."""
import logging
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
from i18n import both, lang_of, tr
from utils import d

from .keyboards import BTN_APP

router = Router()


class LoginCB(CallbackData, prefix="lg"):
    action: str  # ok | no | off | alloff
    id: int = 0


async def send_login_request(bot: Bot, session_id: int, device: str, ip: str) -> int:
    """Отправляет запрос на вход всем админам. Возвращает, скольким он дошёл."""
    delivered = 0
    for admin_id in ADMIN_IDS:
        lang = await lang_of(admin_id)
        kb = InlineKeyboardBuilder()
        kb.button(text=tr(lang, "✅ Разрешить", "✅ Ruxsat berish"), callback_data=LoginCB(action="ok", id=session_id), style="success")
        kb.button(text=tr(lang, "⛔ Запретить", "⛔ Taqiqlash"), callback_data=LoginCB(action="no", id=session_id), style="danger")
        kb.adjust(2)
        text = tr(lang, f"📱 <b>Вход в приложение</b>\n\nУстройство: {escape(device)}\nIP: {escape(ip)}\n\n"
                        "Если это не вы — нажмите «Запретить».",
                  f"📱 <b>Ilovaga kirish</b>\n\nQurilma: {escape(device)}\nIP: {escape(ip)}\n\n"
                  "Agar bu siz bo'lmasangiz — «Taqiqlash» ni bosing.")
        try:
            await bot.send_message(admin_id, text, reply_markup=kb.as_markup())
            delivered += 1
        except Exception as e:
            logging.warning("Запрос на вход не доставлен админу %s: %s", admin_id, e)
    return delivered


async def send_pin_blocked(bot: Bot, device: str, ip: str):
    """5 неверных PIN подряд — устройство отключено."""
    for admin_id in ADMIN_IDS:
        lang = await lang_of(admin_id)
        text = tr(lang, f"⚠️ <b>5 раз введён неверный PIN</b>\n\nУстройство: {escape(device)}\nIP: {escape(ip)}\n\n"
                        "Доступ с этого устройства отключён. Если это были не вы — проверьте, у кого телефон.",
                  f"⚠️ <b>PIN 5 marta noto'g'ri kiritildi</b>\n\nQurilma: {escape(device)}\nIP: {escape(ip)}\n\n"
                  "Bu qurilmadan kirish o'chirildi. Agar bu siz bo'lmasangiz — telefon kimdaligini tekshiring.")
        with suppress(Exception):
            await bot.send_message(admin_id, text)


@router.callback_query(LoginCB.filter(F.action.in_({"ok", "no"})))
async def login_answer(call: CallbackQuery, callback_data: LoginCB, lang: str):
    s = await fetchone("SELECT * FROM sessions WHERE id = ?", (callback_data.id,))
    if not s or s["status"] != "pending":
        with suppress(TelegramBadRequest):
            await call.message.edit_text(tr(lang, "⌛ Запрос на вход устарел. Нажмите «Войти» в приложении ещё раз.",
                                            "⌛ Kirish so'rovi eskirgan. Ilovada «Kirish» ni yana bosing."))
        return await call.answer()
    dev = escape(s["device"] or "")
    if callback_data.action == "ok":
        await execute("UPDATE sessions SET status = 'ok' WHERE id = ?", (s["id"],))
        text = tr(lang, f"✅ Вход разрешён: {dev}", f"✅ Kirishga ruxsat berildi: {dev}")
    else:
        await execute("UPDATE sessions SET status = 'denied' WHERE id = ?", (s["id"],))
        text = tr(lang, f"⛔ Вход запрещён: {dev}", f"⛔ Kirish taqiqlandi: {dev}")
    with suppress(TelegramBadRequest):
        await call.message.edit_text(text)
    await call.answer()


async def app_text_kb(lang: str):
    devices = await fetchall("SELECT * FROM sessions WHERE status = 'ok' ORDER BY id DESC")
    lines = [tr(lang, "<b>📱 Приложение RentCar</b>", "<b>📱 RentCar ilovasi</b>"), ""]
    if PANEL_URL:
        lines.append(f"{tr(lang, 'Адрес', 'Manzil')}: {escape(PANEL_URL)}")
    else:
        lines.append(tr(lang, "Адрес ещё не настроен — запустите setup.sh на сервере.",
                        "Manzil hali sozlanmagan — serverda setup.sh ni ishga tushiring."))
    lines += [f"{tr(lang, 'Скачать APK', 'APK yuklab olish')}: {escape(APK_URL)}", "",
              tr(lang, "При первом запуске приложение спросит адрес — вставьте его.\n"
                       "Вход подтверждается здесь кнопкой «✅ Разрешить».",
                 "Birinchi ochilganda ilova manzilni so'raydi — uni kiriting.\n"
                 "Kirish shu yerda «✅ Ruxsat berish» tugmasi bilan tasdiqlanadi."), "",
              tr(lang, f"<b>Доступ есть у устройств: {len(devices)}</b>", f"<b>Ruxsat berilgan qurilmalar: {len(devices)}</b>")]
    kb = InlineKeyboardBuilder()
    for s in devices:
        seen = d(s["last_seen"] or s["created_at"])
        lines.append(f"• {escape(s['device'] or '?')} — {tr(lang, 'был', 'oxirgi marta')} {seen}")
        kb.button(text=tr(lang, "⛔ Отключить: ", "⛔ O'chirish: ") + (s["device"] or "?")[:30],
                  callback_data=LoginCB(action="off", id=s["id"]))
    if devices:
        kb.button(text=tr(lang, "⛔ Отключить все устройства", "⛔ Barcha qurilmalarni o'chirish"),
                  callback_data=LoginCB(action="alloff"))
    kb.adjust(1)
    return "\n".join(lines), kb.as_markup()


@router.message(F.text.in_(both(BTN_APP)))
async def app_menu(message: Message, state: FSMContext, lang: str):
    await state.clear()
    text, kb = await app_text_kb(lang)
    await message.answer(text, reply_markup=kb, disable_web_page_preview=True)


@router.callback_query(LoginCB.filter(F.action.in_({"off", "alloff"})))
async def device_off(call: CallbackQuery, callback_data: LoginCB, lang: str):
    if callback_data.action == "alloff":
        await execute("DELETE FROM sessions")
    else:
        await execute("DELETE FROM sessions WHERE id = ?", (callback_data.id,))
    text, kb = await app_text_kb(lang)
    with suppress(TelegramBadRequest):
        await call.message.edit_text(text, reply_markup=kb, disable_web_page_preview=True)
    await call.answer(tr(lang, "Устройство отключено", "Qurilma o'chirildi"))
