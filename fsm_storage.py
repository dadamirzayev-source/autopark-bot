"""Хранилище шагов диалога (FSM) в SQLite.

По умолчанию aiogram держит шаги в памяти — после перезапуска сервера клиент,
который был посреди бронирования, нажимает дату, а бот молчит. Здесь шаги
сохраняются в той же базе autopark.db и переживают перезапуск.
"""
import json
from typing import Any, Mapping

from aiogram.fsm.state import State
from aiogram.fsm.storage.base import BaseStorage, StorageKey

from db import execute, fetchone

SCHEMA = """
CREATE TABLE IF NOT EXISTS fsm (
    key   TEXT PRIMARY KEY,
    state TEXT,
    data  TEXT NOT NULL DEFAULT '{}'
)
"""


def _key(key: StorageKey) -> str:
    return f"{key.bot_id}:{key.chat_id}:{key.user_id}:{key.thread_id or 0}:{key.business_connection_id or ''}:{key.destiny}"


class SQLiteStorage(BaseStorage):
    def __init__(self):
        self._ready = False

    async def _init(self):
        if not self._ready:
            await execute(SCHEMA)
            self._ready = True

    async def set_state(self, key: StorageKey, state: str | State | None = None) -> None:
        await self._init()
        value = state.state if isinstance(state, State) else state
        await execute(
            "INSERT INTO fsm (key, state) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET state = excluded.state",
            (_key(key), value))

    async def get_state(self, key: StorageKey) -> str | None:
        await self._init()
        row = await fetchone("SELECT state FROM fsm WHERE key = ?", (_key(key),))
        return row["state"] if row else None

    async def set_data(self, key: StorageKey, data: Mapping[str, Any]) -> None:
        await self._init()
        await execute(
            "INSERT INTO fsm (key, data) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET data = excluded.data",
            (_key(key), json.dumps(dict(data), ensure_ascii=False, default=str)))

    async def get_data(self, key: StorageKey) -> dict[str, Any]:
        await self._init()
        row = await fetchone("SELECT data FROM fsm WHERE key = ?", (_key(key),))
        if not row or not row["data"]:
            return {}
        try:
            return json.loads(row["data"])
        except ValueError:
            return {}

    async def close(self) -> None:
        pass
