"""PIN-код и биометрия для приложения.

Каждое устройство (сессия) после подтверждения в Telegram задаёт свой PIN.
Сервер хранит только хеш PIN и хеш ключа биометрии.
Приложение закрывается, если не использовалось APP_LOCK_MINUTES минут.
После PIN_MAX_FAILS неверных PIN подряд устройство отключается.
"""
import asyncio
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta

from config import TZ
from db import execute, fetchone

APP_LOCK_MINUTES = 5
PIN_MAX_FAILS = 5
_ITER = 60_000

SESSION_EXTRA_COLUMNS = {
    "pin_hash": "TEXT",
    "pin_salt": "TEXT",
    "bio_hash": "TEXT",
    "pin_fails": "INTEGER NOT NULL DEFAULT 0",
    "unlocked_at": "TEXT",
    "wa_id": "TEXT",
    "wa_pub": "TEXT",
    "wa_count": "INTEGER NOT NULL DEFAULT 0",
}


def _now() -> datetime:
    return datetime.now(TZ).replace(tzinfo=None)


def _ts(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def _hash_pin(pin: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(salt), _ITER).hex()


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def valid_pin(pin) -> bool:
    return isinstance(pin, str) and len(pin) == 4 and pin.isdigit()


def lock_state(s: dict) -> str:
    """setup — PIN ещё не задан; locked — нужно ввести PIN; unlocked — можно работать."""
    if not s.get("pin_hash"):
        return "setup"
    ua = s.get("unlocked_at")
    if not ua or ua < _ts(_now() - timedelta(minutes=APP_LOCK_MINUTES)):
        return "locked"
    return "unlocked"


async def touch(s: dict):
    """Отмечает активность: продлевает разблокировку (не чаще раза в 20 секунд)."""
    if not s.get("unlocked_at") or s["unlocked_at"] < _ts(_now() - timedelta(seconds=20)):
        await execute("UPDATE sessions SET unlocked_at = ? WHERE id = ?", (_ts(_now()), s["id"]))


async def set_pin(s: dict, pin: str) -> str:
    """Задаёт (или меняет) PIN. Возвращает новый ключ для биометрии."""
    salt = secrets.token_hex(16)
    pin_hash = await asyncio.get_running_loop().run_in_executor(None, _hash_pin, pin, salt)
    bio_key = secrets.token_urlsafe(32)
    await execute(
        "UPDATE sessions SET pin_hash = ?, pin_salt = ?, bio_hash = ?, pin_fails = 0, unlocked_at = ? WHERE id = ?",
        (pin_hash, salt, _sha(bio_key), _ts(_now()), s["id"]))
    return bio_key


async def new_bio_key(s: dict) -> str:
    """Новый ключ для входа по отпечатку (старый перестаёт работать)."""
    bio_key = secrets.token_urlsafe(32)
    await execute("UPDATE sessions SET bio_hash = ? WHERE id = ?", (_sha(bio_key), s["id"]))
    return bio_key


async def check_pin(s: dict, pin: str) -> tuple[bool, int]:
    """(верно?, сколько попыток осталось). При исчерпании попыток сессия удаляется."""
    if not s.get("pin_hash") or not valid_pin(pin):
        ok = False
    else:
        h = await asyncio.get_running_loop().run_in_executor(None, _hash_pin, pin, s["pin_salt"])
        ok = hmac.compare_digest(h, s["pin_hash"])
    if ok:
        await execute("UPDATE sessions SET pin_fails = 0, unlocked_at = ? WHERE id = ?", (_ts(_now()), s["id"]))
        return True, PIN_MAX_FAILS
    fails = (s.get("pin_fails") or 0) + 1
    left = PIN_MAX_FAILS - fails
    if left <= 0:
        await execute("DELETE FROM sessions WHERE id = ?", (s["id"],))
        return False, 0
    await execute("UPDATE sessions SET pin_fails = ? WHERE id = ?", (fails, s["id"]))
    return False, left


async def check_bio(s: dict, key: str) -> bool:
    if not s.get("bio_hash") or not isinstance(key, str) or len(key) > 200:
        return False
    if hmac.compare_digest(_sha(key), s["bio_hash"]):
        await execute("UPDATE sessions SET pin_fails = 0, unlocked_at = ? WHERE id = ?", (_ts(_now()), s["id"]))
        return True
    return False


async def unlock_now(s: dict):
    await execute("UPDATE sessions SET pin_fails = 0, unlocked_at = ? WHERE id = ?", (_ts(_now()), s["id"]))


async def lock(s: dict):
    await execute("UPDATE sessions SET unlocked_at = NULL WHERE id = ?", (s["id"],))


async def reload(session_id: int) -> dict | None:
    return await fetchone("SELECT * FROM sessions WHERE id = ?", (session_id,))
