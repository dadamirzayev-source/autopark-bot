from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message

from . import app, bookings, cars, clients, common, payments, reports
from .filters import IsAdmin


def build_router() -> Router:
    """Меню управления. Срабатывает только для ADMIN_IDS."""
    admin = Router(name="admin")
    admin.message.filter(IsAdmin())
    admin.callback_query.filter(IsAdmin())
    admin.include_routers(
        common.router,
        bookings.router,
        payments.router,
        cars.router,
        clients.router,
        reports.router,
        app.router,
    )
    return admin


def build_myid_router() -> Router:
    """/myid доступна всем — чтобы Шавкат узнал свой ID при настройке."""
    router = Router(name="myid")

    @router.message(Command("myid"))
    async def my_id(message: Message):
        await message.answer(f"Ваш Telegram ID: <code>{message.from_user.id}</code>")

    return router
