"""Запуск бота. Один бот: Шавкат (ADMIN_IDS) видит меню управления, остальные — меню клиента."""
import asyncio
import logging
import os

from aiogram import Bot, Dispatcher, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode

import notify
from admin import build_router as build_admin_router
from admin.filters import IsAdmin
from admin.reminders import scheduler as admin_scheduler
from client import build_router as build_client_router
from client.reminders import client_scheduler
from config import ADMIN_IDS, BOT_TOKEN, FILES_DIR
from db import init_db
from fsm_storage import SQLiteStorage
from i18n import LangMiddleware
from lang_router import router as lang_router
from lang_router import stale_router
from web.server import start_web


async def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if not BOT_TOKEN:
        raise SystemExit("Укажите BOT_TOKEN в файле .env")
    if not ADMIN_IDS:
        logging.warning("ADMIN_IDS пуст — меню управления никому не доступно. "
                        "Шавкат: напишите боту /myid и впишите ID в .env")

    await init_db()
    os.makedirs(FILES_DIR, exist_ok=True)

    bot = Bot(BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    notify.set_client_bot(bot)  # сообщения клиентам идут через этот же бот

    client_router = build_client_router()
    client_router.message.filter(IsAdmin(inverted=True))
    client_router.callback_query.filter(IsAdmin(inverted=True))

    root = Router(name="root")
    root.include_routers(lang_router, build_admin_router(), client_router, stale_router)

    dp = Dispatcher(storage=SQLiteStorage())  # шаги диалогов переживают перезапуск сервера
    dp.message.outer_middleware(LangMiddleware())
    dp.callback_query.outer_middleware(LangMiddleware())
    dp["admin_bot"] = bot  # уведомления Шавкату тоже через этот бот
    dp.include_router(root)

    try:
        await asyncio.gather(
            dp.start_polling(bot, handle_signals=False),
            admin_scheduler(bot),
            client_scheduler(bot),
            start_web(bot),
        )
    finally:
        await bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
