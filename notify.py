"""Отправка сообщений клиентам клиенту в бот."""
import logging

from aiogram import Bot

_client_bot: Bot | None = None


def set_client_bot(bot: Bot | None):
    global _client_bot
    _client_bot = bot


async def send_to_client(tg_id: int | None, text: str) -> bool:
    """Возвращает True, если сообщение ушло клиенту."""
    if not _client_bot or not tg_id:
        return False
    try:
        await _client_bot.send_message(tg_id, text)
        return True
    except Exception as e:  # клиент заблокировал бота и т.п.
        logging.warning("Не удалось написать клиенту %s: %s", tg_id, e)
        return False
