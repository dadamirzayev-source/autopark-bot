from aiogram import Router

from . import booking, catalog, common, contact, my


def build_router() -> Router:
    root = Router(name="client")
    # Порядок важен: кнопки меню раньше сценариев, «любой текст владельцу» — последним
    root.include_routers(
        common.router,
        catalog.router,
        my.router,
        contact.router,
        booking.router,
        contact.fallback,
    )
    return root
