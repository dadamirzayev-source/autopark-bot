"""Отправка сообщений клиентам — на языке, который выбрал клиент."""
import logging
from typing import Callable

from aiogram import Bot

_client_bot: Bot | None = None


def set_client_bot(bot: Bot | None):
    global _client_bot
    _client_bot = bot


async def send_to_client(tg_id: int | None, text: str | Callable[[str], str], reply_markup=None) -> bool:
    """text — готовый текст или функция lang -> текст. True, если сообщение ушло."""
    if not _client_bot or not tg_id:
        return False
    if callable(text):
        from i18n import lang_of
        text = text(await lang_of(tg_id))
    try:
        await _client_bot.send_message(tg_id, text, reply_markup=reply_markup)
        return True
    except Exception as e:  # клиент заблокировал бота и т.п.
        logging.warning("Не удалось написать клиенту %s: %s", tg_id, e)
        return False
