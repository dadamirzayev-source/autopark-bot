"""Общая база данных. Её используют админ-бот, клиентский бот и (через API) APK."""
import aiosqlite

from config import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS cars (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    name             TEXT    NOT NULL,
    plate            TEXT    NOT NULL,
    price_per_day    INTEGER NOT NULL DEFAULT 0,
    deposit          INTEGER NOT NULL DEFAULT 0,
    status           TEXT    NOT NULL DEFAULT 'free',   -- free | rented | repair
    insurance_until  TEXT,
    inspection_until TEXT,
    service_until    TEXT,
    created_at       TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS clients (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    tg_id          INTEGER UNIQUE,
    full_name      TEXT    NOT NULL DEFAULT '',
    phone          TEXT,
    passport_photo TEXT,          -- путь к файлу на сервере
    license_photo  TEXT,          -- путь к файлу на сервере
    blacklisted    INTEGER NOT NULL DEFAULT 0,
    created_at     TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS bookings (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    car_id         INTEGER NOT NULL REFERENCES cars(id),
    client_id      INTEGER NOT NULL REFERENCES clients(id),
    start_date     TEXT    NOT NULL,
    end_date       TEXT    NOT NULL,
    total_price    INTEGER NOT NULL DEFAULT 0,
    deposit        INTEGER NOT NULL DEFAULT 0,
    deposit_status TEXT    NOT NULL DEFAULT 'none', -- none | held | returned
    status         TEXT    NOT NULL DEFAULT 'pending',
        -- pending | confirmed | active | completed | rejected | cancelled
    comment        TEXT,
    created_at     TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS payments (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    booking_id INTEGER NOT NULL REFERENCES bookings(id),
    amount     INTEGER NOT NULL,
    method     TEXT    NOT NULL,  -- cash | card
    kind       TEXT    NOT NULL,  -- rent | deposit_in | deposit_out
    created_at TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS expenses (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    car_id     INTEGER REFERENCES cars(id),   -- NULL = общий расход
    category   TEXT    NOT NULL,
    amount     INTEGER NOT NULL,
    note       TEXT,
    date       TEXT    NOT NULL,
    created_at TEXT    NOT NULL
);

-- Продления аренды (история)
CREATE TABLE IF NOT EXISTS extensions (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    booking_id INTEGER NOT NULL REFERENCES bookings(id),
    old_end    TEXT    NOT NULL,
    new_end    TEXT    NOT NULL,
    extra      INTEGER NOT NULL DEFAULT 0,
    created_at TEXT    NOT NULL
);

-- Акт выдачи / приёма машины: пробег, топливо, фото
CREATE TABLE IF NOT EXISTS acts (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    booking_id INTEGER NOT NULL REFERENCES bookings(id),
    kind       TEXT    NOT NULL,              -- issue | return
    mileage    INTEGER,
    fuel       TEXT,
    note       TEXT,
    photos     TEXT    NOT NULL DEFAULT '[]', -- JSON-список путей к файлам
    created_at TEXT    NOT NULL
);

-- Устройства, вошедшие в приложение (вход подтверждает Шавкат в Telegram)
CREATE TABLE IF NOT EXISTS sessions (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    token      TEXT    UNIQUE NOT NULL,
    device     TEXT,
    ip         TEXT,
    status     TEXT    NOT NULL DEFAULT 'pending', -- pending | ok | denied
    created_at TEXT    NOT NULL,
    last_seen  TEXT
);

-- Выбранный язык каждого пользователя Telegram (клиенты и Шавкат)
CREATE TABLE IF NOT EXISTS langs (
    tg_id INTEGER PRIMARY KEY,
    lang  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_bookings_status ON bookings(status);
CREATE INDEX IF NOT EXISTS idx_expenses_date  ON expenses(date);
CREATE INDEX IF NOT EXISTS idx_bookings_car    ON bookings(car_id);
CREATE INDEX IF NOT EXISTS idx_payments_bk     ON payments(booking_id);
"""

BOOKING_SELECT = """
SELECT b.*,
       c.name  AS car_name,
       c.plate AS plate,
       cl.full_name      AS full_name,
       cl.phone          AS phone,
       cl.tg_id          AS tg_id,
       cl.blacklisted    AS blacklisted,
       cl.passport_photo AS passport_photo,
       cl.license_photo  AS license_photo,
       COALESCE((SELECT SUM(p.amount) FROM payments p
                 WHERE p.booking_id = b.id AND p.kind = 'rent'), 0) AS paid,
       COALESCE((SELECT SUM(CASE WHEN p.kind = 'deposit_in'  THEN p.amount
                                 WHEN p.kind = 'deposit_out' THEN -p.amount
                                 ELSE 0 END)
                 FROM payments p WHERE p.booking_id = b.id), 0) AS deposit_held
FROM bookings b
JOIN cars    c  ON c.id  = b.car_id
JOIN clients cl ON cl.id = b.client_id
"""


async def _connect():
    db = await aiosqlite.connect(DB_PATH)
    db.row_factory = aiosqlite.Row
    await db.execute("PRAGMA foreign_keys = ON")
    return db


# Колонки, добавленные позже: для старых баз добавляются автоматически
CAR_EXTRA_COLUMNS = {
    "transmission": "TEXT",  # auto | manual
    "description": "TEXT",
    "photo": "TEXT",         # путь к файлу на сервере
    "price_per_month": "INTEGER NOT NULL DEFAULT 0",   # 0 — помесячной аренды нет
    "price_negotiable": "INTEGER NOT NULL DEFAULT 0",  # 1 — можно по договорной цене
    "color": "TEXT",          # код из utils.CAR_COLORS
    "tg_file_id": "TEXT",     # картинка уже загружена в Telegram — шлём по id, мгновенно
    "tg_file_key": "TEXT",    # для какой картинки этот id (путь + время изменения)
}

CLIENT_EXTRA_COLUMNS = {
    "link_token": "TEXT",  # для ссылки/QR «подключиться к боту» (клиент из офиса)
}

BOOKING_EXTRA_COLUMNS = {
    "rate_type": "TEXT NOT NULL DEFAULT 'day'",  # day | month | custom (договорная)
    "months": "INTEGER NOT NULL DEFAULT 0",       # для помесячной аренды
}


async def init_db():
    db = await _connect()
    try:
        await db.executescript(SCHEMA)
        async with db.execute("PRAGMA table_info(cars)") as cur:
            existing = {row["name"] for row in await cur.fetchall()}
        for col, col_type in CAR_EXTRA_COLUMNS.items():
            if col not in existing:
                await db.execute(f"ALTER TABLE cars ADD COLUMN {col} {col_type}")
        async with db.execute("PRAGMA table_info(clients)") as cur:
            existing_c = {row["name"] for row in await cur.fetchall()}
        for col, col_type in CLIENT_EXTRA_COLUMNS.items():
            if col not in existing_c:
                await db.execute(f"ALTER TABLE clients ADD COLUMN {col} {col_type}")
        async with db.execute("PRAGMA table_info(bookings)") as cur:
            existing_b = {row["name"] for row in await cur.fetchall()}
        for col, col_type in BOOKING_EXTRA_COLUMNS.items():
            if col not in existing_b:
                await db.execute(f"ALTER TABLE bookings ADD COLUMN {col} {col_type}")
        # Колонки PIN-кода и биометрии в sessions
        from web.pinlock import SESSION_EXTRA_COLUMNS
        async with db.execute("PRAGMA table_info(sessions)") as cur:
            existing_s = {row["name"] for row in await cur.fetchall()}
        for col, col_type in SESSION_EXTRA_COLUMNS.items():
            if col not in existing_s:
                await db.execute(f"ALTER TABLE sessions ADD COLUMN {col} {col_type}")
        # Старые записи: русские названия -> коды (для двух языков)
        for code, ru in (("fuel", "Бензин"), ("repair", "Ремонт"), ("parts", "Запчасти"), ("wash", "Мойка"),
                         ("insurance", "Страховка"), ("fine", "Штраф"), ("tax", "Налог"), ("other", "Другое")):
            await db.execute("UPDATE expenses SET category = ? WHERE category = ?", (code, ru))
        await db.execute("UPDATE acts SET fuel = '0' WHERE fuel = 'Пусто'")
        await db.execute("UPDATE acts SET fuel = 'full' WHERE fuel = 'Полный'")
        await db.commit()
    finally:
        await db.close()


async def fetchall(sql: str, params=()) -> list[dict]:
    db = await _connect()
    try:
        async with db.execute(sql, params) as cur:
            return [dict(r) for r in await cur.fetchall()]
    finally:
        await db.close()


async def fetchone(sql: str, params=()) -> dict | None:
    db = await _connect()
    try:
        async with db.execute(sql, params) as cur:
            row = await cur.fetchone()
            return dict(row) if row else None
    finally:
        await db.close()


async def execute(sql: str, params=()) -> int:
    db = await _connect()
    try:
        cur = await db.execute(sql, params)
        await db.commit()
        return cur.lastrowid
    finally:
        await db.close()


async def get_booking(booking_id: int) -> dict | None:
    return await fetchone(BOOKING_SELECT + " WHERE b.id = ?", (booking_id,))


async def find_bookings(where: str, params=(), order: str = "b.start_date, b.id") -> list[dict]:
    return await fetchall(f"{BOOKING_SELECT} WHERE {where} ORDER BY {order}", params)


async def find_conflict(car_id: int, start: str, end: str, exclude_id: int = 0) -> dict | None:
    """Другая подтверждённая/активная бронь машины, пересекающаяся с [start, end).
    День возврата одной брони может быть днём выдачи следующей."""
    return await fetchone(
        """SELECT id, start_date, end_date FROM bookings
           WHERE car_id = ? AND id != ? AND status IN ('confirmed', 'active')
             AND start_date < ? AND end_date > ?
           ORDER BY start_date LIMIT 1""",
        (car_id, exclude_id, end, start),
    )


async def get_or_create_client(tg_id: int, full_name: str) -> dict:
    client = await fetchone("SELECT * FROM clients WHERE tg_id = ?", (tg_id,))
    if client:
        return client
    from utils import now_str

    client_id = await execute(
        "INSERT INTO clients (tg_id, full_name, created_at) VALUES (?, ?, ?)",
        (tg_id, full_name or "", now_str()),
    )
    return await fetchone("SELECT * FROM clients WHERE id = ?", (client_id,))


def phone_digits(phone: str | None) -> str:
    """Последние 9 цифр номера — так одинаково сравниваются +998 90..., 90..., 998-90-..."""
    digits = "".join(ch for ch in (phone or "") if ch.isdigit())
    return digits[-9:]


async def find_client_by_phone(phone: str, exclude_id: int = 0) -> dict | None:
    tail = phone_digits(phone)
    if len(tail) < 9:
        return None
    return await fetchone(
        "SELECT * FROM clients WHERE id != ? AND REPLACE(REPLACE(REPLACE(REPLACE(phone, ' ', ''), '-', ''), '+', ''), "
        "'(', '') LIKE ? ORDER BY id LIMIT 1", (exclude_id, f"%{tail}"))


async def merge_clients(keep_id: int, drop_id: int) -> dict:
    """Переносит брони и данные клиента drop в keep и удаляет drop.
    Нужно, когда клиент из офиса потом сам пришёл в бот."""
    keep = await fetchone("SELECT * FROM clients WHERE id = ?", (keep_id,))
    drop = await fetchone("SELECT * FROM clients WHERE id = ?", (drop_id,))
    if not keep or not drop or keep_id == drop_id:
        return keep
    await execute("UPDATE bookings SET client_id = ? WHERE client_id = ?", (keep_id, drop_id))
    for col in ("phone", "passport_photo", "license_photo"):
        if not keep[col] and drop[col]:
            await execute(f"UPDATE clients SET {col} = ? WHERE id = ?", (drop[col], keep_id))
    if (not keep["full_name"]) and drop["full_name"]:
        await execute("UPDATE clients SET full_name = ? WHERE id = ?", (drop["full_name"], keep_id))
    if drop["blacklisted"]:
        await execute("UPDATE clients SET blacklisted = 1 WHERE id = ?", (keep_id,))
    tg = drop["tg_id"]
    await execute("DELETE FROM clients WHERE id = ?", (drop_id,))
    if tg and not keep["tg_id"]:
        await execute("UPDATE clients SET tg_id = ? WHERE id = ?", (tg, keep_id))
    return await fetchone("SELECT * FROM clients WHERE id = ?", (keep_id,))


async def link_token(client_id: int) -> str:
    import secrets
    c = await fetchone("SELECT link_token FROM clients WHERE id = ?", (client_id,))
    if c and c["link_token"]:
        return c["link_token"]
    token = secrets.token_urlsafe(9)
    await execute("UPDATE clients SET link_token = ? WHERE id = ?", (token, client_id))
    return token


async def attach_telegram(client_id: int, tg_id: int, full_name: str = "") -> dict:
    """Привязывает Telegram к клиенту (по ссылке из офиса). Если у этого Telegram уже была
    своя карточка — объединяет их в карточку из офиса."""
    other = await fetchone("SELECT * FROM clients WHERE tg_id = ? AND id != ?", (tg_id, client_id))
    if other:
        await execute("UPDATE clients SET tg_id = NULL WHERE id = ?", (other["id"],))
        await merge_clients(client_id, other["id"])
    await execute("UPDATE clients SET tg_id = ?, link_token = NULL WHERE id = ?", (tg_id, client_id))
    c = await fetchone("SELECT * FROM clients WHERE id = ?", (client_id,))
    if not c["full_name"] and full_name:
        await execute("UPDATE clients SET full_name = ? WHERE id = ?", (full_name, client_id))
    return await fetchone("SELECT * FROM clients WHERE id = ?", (client_id,))


async def debtors() -> list[dict]:
    rows = await find_bookings(
        "b.status IN ('active', 'completed')", order="b.end_date"
    )
    return [r for r in rows if r["total_price"] - r["paid"] > 0]
