"""Два языка: узбекский (uz, латиница) и русский (ru).

Язык каждого пользователя Telegram хранится в таблице langs.
В коде тексты пишутся парой: tr(lang, "по-русски", "o'zbekcha").
"""
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware

from db import execute, fetchone

LANGS = ("uz", "ru")
DEFAULT = "ru"
_cache: dict[int, str] = {}


def tr(lang: str | None, ru: str, uz: str) -> str:
    return uz if lang == "uz" else ru


def both(pair: dict) -> set[str]:
    """Все варианты текста кнопки — для фильтров F.text.in_(...)."""
    return set(pair.values())


async def get_lang(tg_id: int | None) -> str | None:
    """Выбранный язык или None, если человек ещё не выбирал."""
    if not tg_id:
        return None
    if tg_id in _cache:
        return _cache[tg_id]
    row = await fetchone("SELECT lang FROM langs WHERE tg_id = ?", (tg_id,))
    if row:
        _cache[tg_id] = row["lang"]
        return row["lang"]
    return None


async def lang_of(tg_id: int | None) -> str:
    return (await get_lang(tg_id)) or DEFAULT


async def set_lang(tg_id: int, lang: str):
    if lang not in LANGS:
        lang = DEFAULT
    await execute(
        "INSERT INTO langs (tg_id, lang) VALUES (?, ?) ON CONFLICT(tg_id) DO UPDATE SET lang = excluded.lang",
        (tg_id, lang),
    )
    _cache[tg_id] = lang


class LangMiddleware(BaseMiddleware):
    """Кладёт в обработчики lang (язык пользователя) и lang_set (выбирал ли он язык)."""

    async def __call__(self, handler: Callable[..., Awaitable[Any]], event, data: dict):
        user = data.get("event_from_user")
        lang = await get_lang(user.id) if user else None
        data["lang"] = lang or DEFAULT
        data["lang_set"] = lang is not None
        return await handler(event, data)


BTN_LANG = {"ru": "🌐 Til / Язык", "uz": "🌐 Til / Язык"}
LANG_PROMPT = "🇺🇿 Tilni tanlang\n🇷🇺 Выберите язык"
LANG_DONE = {
    "ru": "✅ Язык: русский. Сменить можно в любой момент кнопкой «🌐 Til / Язык» или командой /lang.",
    "uz": "✅ Til: o'zbekcha. Tilni istalgan vaqtda «🌐 Til / Язык» tugmasi yoki /lang buyrug'i orqali o'zgartirishingiz mumkin.",
}
