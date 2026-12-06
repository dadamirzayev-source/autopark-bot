from aiogram.filters import BaseFilter
from aiogram.types import CallbackQuery, Message

from config import ADMIN_IDS


class IsAdmin(BaseFilter):
    def __init__(self, inverted: bool = False):
        self.inverted = inverted

    async def __call__(self, event: Message | CallbackQuery) -> bool:
        user = event.from_user
        ok = bool(user and user.id in ADMIN_IDS)
        return not ok if self.inverted else ok
