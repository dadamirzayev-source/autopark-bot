from aiogram import Router

from . import app, bookings, cars, clients, common, payments, rentout, reports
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
        rentout.router,
        clients.router,
        reports.router,
        app.router,
    )
    return admin
