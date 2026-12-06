"""Данные для приложения Шавката. Без веб-фреймворка — чтобы логику было легко проверить."""
import json
from datetime import date, timedelta

import services
from db import debtors, execute, fetchall, fetchone, find_bookings, get_booking
from notify import send_to_client
from utils import (BOOKING_STATUS, CAR_STATUS, DEPOSIT_STATUS, DOC_FIELDS, METHOD, TRANSMISSION,
                   doc_warnings, now_str, rent_days, today, tomorrow)

EXPENSE_CATEGORIES = ["Бензин", "Ремонт", "Запчасти", "Мойка", "Страховка", "Штраф", "Налог", "Другое"]
FUEL_LEVELS = ["Пусто", "1/4", "1/2", "3/4", "Полный"]


class ApiError(Exception):
    pass


def _int(v, name="число", allow_none=False):
    if v in (None, "") and allow_none:
        return None
    try:
        n = int(str(v).replace(" ", ""))
    except (TypeError, ValueError):
        raise ApiError(f"Неверное значение: {name}")
    if n < 0 or n > 10**11:
        raise ApiError(f"Неверное значение: {name}")
    return n


def _date(v, name="дата", allow_none=False):
    if v in (None, "") and allow_none:
        return None
    try:
        return date.fromisoformat(str(v)[:10]).isoformat()
    except ValueError:
        raise ApiError(f"Неверная дата: {name}")


# ---------- Брони ----------
def booking_row(b: dict) -> dict:
    debt = b["total_price"] - b["paid"]
    overdue = b["status"] == "active" and b["end_date"] < today().isoformat()
    return {
        "id": b["id"], "status": b["status"], "status_text": BOOKING_STATUS.get(b["status"], b["status"]),
        "car_id": b["car_id"], "car_name": b["car_name"], "plate": b["plate"],
        "client_id": b["client_id"], "client_name": b["full_name"], "phone": b["phone"],
        "has_tg": bool(b["tg_id"]), "blacklisted": bool(b["blacklisted"]),
        "start_date": b["start_date"], "end_date": b["end_date"],
        "days": rent_days(b["start_date"], b["end_date"]),
        "total": b["total_price"], "paid": b["paid"], "debt": max(debt, 0),
        "deposit": b["deposit"], "deposit_status": b["deposit_status"],
        "deposit_status_text": DEPOSIT_STATUS.get(b["deposit_status"], ""),
        "deposit_held": b["deposit_held"], "comment": b.get("comment") or "",
        "overdue_days": (today() - date.fromisoformat(b["end_date"])).days if overdue else 0,
        "created_at": b["created_at"],
    }


VIEWS = {
    "new": ("b.status = 'pending'", "b.start_date"),
    "active": ("b.status = 'active'", "b.end_date"),
    "upcoming": ("b.status = 'confirmed'", "b.start_date"),
    "all": ("1 = 1", "b.id DESC"),
}


async def bookings(view: str) -> dict:
    ts, tm = today().isoformat(), tomorrow().isoformat()
    if view in ("today", "tomorrow"):
        day = ts if view == "today" else tm
        give = await find_bookings("b.status = 'confirmed' AND b.start_date = ?", (day,))
        take = await find_bookings("b.status = 'active' AND b.end_date = ?", (day,))
        return {"groups": [
            {"title": "Выдать машину", "items": [booking_row(b) for b in give]},
            {"title": "Принять обратно", "items": [booking_row(b) for b in take]},
        ]}
    if view == "overdue":
        rows = await find_bookings("b.status = 'active' AND b.end_date < ?", (ts,), order="b.end_date")
    elif view in VIEWS:
        where, order = VIEWS[view]
        rows = await find_bookings(where, order=order)
        if view == "all":
            rows = rows[:200]
    else:
        raise ApiError("Неизвестный список")
    return {"groups": [{"title": "", "items": [booking_row(b) for b in rows]}]}


async def booking(booking_id: int) -> dict:
    b = await get_booking(booking_id)
    if not b:
        raise ApiError("Бронь не найдена")
    pays = await fetchall("SELECT * FROM payments WHERE booking_id = ? ORDER BY id", (booking_id,))
    acts = await fetchall("SELECT * FROM acts WHERE booking_id = ? ORDER BY id", (booking_id,))
    kinds = {"rent": "Аренда", "deposit_in": "Залог принят", "deposit_out": "Залог возвращён"}
    return {
        **booking_row(b),
        "has_passport": bool(b["passport_photo"]), "has_license": bool(b["license_photo"]),
        "payments": [{"id": p["id"], "amount": p["amount"], "method": METHOD.get(p["method"], p["method"]),
                      "kind": kinds.get(p["kind"], p["kind"]), "created_at": p["created_at"]} for p in pays],
        "acts": [{"id": a["id"], "kind": a["kind"], "mileage": a["mileage"], "fuel": a["fuel"],
                  "note": a["note"] or "", "photos": json.loads(a["photos"] or "[]"),
                  "created_at": a["created_at"]} for a in acts],
    }


ACTIONS = {
    "accept": services.accept, "reject": services.reject, "cancel": services.cancel,
    "issue": services.issue, "return": services.return_car, "deposit_out": services.deposit_out,
}


async def booking_action(booking_id: int, action: str, data: dict) -> dict:
    try:
        if action in ACTIONS:
            msg = await ACTIONS[action](booking_id)
        elif action in ("pay", "deposit_in"):
            kind = "rent" if action == "pay" else "deposit_in"
            msg = await services.add_payment(booking_id, kind, data.get("method", ""),
                                             _int(data.get("amount"), "сумма"))
        else:
            raise ApiError("Неизвестное действие")
    except services.ServiceError as e:
        raise ApiError(str(e))
    return {"message": msg, "booking": await booking(booking_id)}


async def booking_create(data: dict) -> dict:
    try:
        bid = await services.create_booking(
            _int(data.get("car_id"), "машина"), str(data.get("name", "")), str(data.get("phone", "")),
            _date(data.get("start"), "получение"), _date(data.get("end"), "возврат"),
            _int(data.get("total"), "сумма", allow_none=True),
            _int(data.get("deposit"), "залог", allow_none=True), str(data.get("comment", "")),
        )
    except services.ServiceError as e:
        raise ApiError(str(e))
    return {"message": f"Бронь #{bid} создана", "booking": await booking(bid)}


async def act_save(booking_id: int, kind: str, mileage, fuel, note: str, photos: list[str]) -> dict:
    if kind not in ("issue", "return"):
        raise ApiError("Неизвестный вид акта")
    if not await get_booking(booking_id):
        raise ApiError("Бронь не найдена")
    if fuel and fuel not in FUEL_LEVELS:
        raise ApiError("Неверный уровень топлива")
    await execute(
        "INSERT INTO acts (booking_id, kind, mileage, fuel, note, photos, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (booking_id, kind, _int(mileage, "пробег", allow_none=True), fuel or None,
         (note or "").strip()[:500] or None, json.dumps(photos), now_str()),
    )
    return {"ok": True}


# ---------- Сводка ----------
async def dashboard() -> dict:
    ts = today().isoformat()
    fleet = {r["status"]: r["n"] for r in await fetchall("SELECT status, COUNT(*) AS n FROM cars GROUP BY status")}
    give = await find_bookings("b.status = 'confirmed' AND b.start_date = ?", (ts,))
    take = await find_bookings("b.status = 'active' AND b.end_date = ?", (ts,))
    overdue = await find_bookings("b.status = 'active' AND b.end_date < ?", (ts,), order="b.end_date")
    pending = await fetchone("SELECT COUNT(*) AS n FROM bookings WHERE status = 'pending'")
    debt_rows = await debtors()
    income = await fetchone(
        "SELECT COALESCE(SUM(amount), 0) AS s FROM payments WHERE kind = 'rent' AND substr(created_at, 1, 10) = ?",
        (ts,))
    month_start = today().replace(day=1).isoformat()
    month = await _money(month_start, ts)
    docs = []
    for car in await fetchall("SELECT * FROM cars ORDER BY name"):
        for w in doc_warnings(car):
            docs.append({"car_id": car["id"], "car": f"{car['name']} ({car['plate']})", "text": w})
    return {
        "date": ts,
        "fleet": {k: fleet.get(k, 0) for k in CAR_STATUS},
        "give": [booking_row(b) for b in give], "take": [booking_row(b) for b in take],
        "overdue": [booking_row(b) for b in overdue], "pending": pending["n"],
        "debtors": len(debt_rows), "debt_total": sum(b["total_price"] - b["paid"] for b in debt_rows),
        "income_today": income["s"], "month": month, "docs": docs,
    }


# ---------- Машины ----------
def car_row(c: dict) -> dict:
    return {
        "id": c["id"], "name": c["name"], "plate": c["plate"], "price": c["price_per_day"],
        "deposit": c["deposit"], "status": c["status"], "status_text": CAR_STATUS.get(c["status"], c["status"]),
        "transmission": c["transmission"] or "", "description": c["description"] or "",
        "photo": c["photo"] or "", "insurance_until": c["insurance_until"] or "",
        "inspection_until": c["inspection_until"] or "", "service_until": c["service_until"] or "",
        "warnings": doc_warnings(c),
    }


async def cars() -> dict:
    rows = await fetchall("SELECT * FROM cars ORDER BY CASE status WHEN 'free' THEN 0 WHEN 'rented' THEN 1 ELSE 2 END, name")
    return {"items": [car_row(c) for c in rows]}


async def car(car_id: int) -> dict:
    c = await fetchone("SELECT * FROM cars WHERE id = ?", (car_id,))
    if not c:
        raise ApiError("Машина не найдена")
    ts = today().isoformat()
    current = await find_bookings("b.car_id = ? AND b.status IN ('active', 'confirmed', 'pending') AND b.end_date >= ?",
                                  (car_id, ts))
    active = await find_bookings("b.car_id = ? AND b.status = 'active'", (car_id,))
    history = await find_bookings("b.car_id = ? AND b.status = 'completed'", (car_id,), order="b.end_date DESC")
    exp = await fetchall("SELECT * FROM expenses WHERE car_id = ? ORDER BY date DESC, id DESC LIMIT 20", (car_id,))
    totals = await fetchone(
        """SELECT COALESCE((SELECT SUM(p.amount) FROM payments p JOIN bookings b ON b.id = p.booking_id
                            WHERE b.car_id = ? AND p.kind = 'rent'), 0) AS income,
                  COALESCE((SELECT SUM(amount) FROM expenses WHERE car_id = ?), 0) AS expenses""",
        (car_id, car_id))
    seen = set()
    upcoming = []
    for b in active + current:
        if b["id"] not in seen:
            seen.add(b["id"])
            upcoming.append(booking_row(b))
    return {**car_row(c), "bookings": upcoming, "history": [booking_row(b) for b in history[:10]],
            "expenses": [expense_row(e) for e in exp], "income_total": totals["income"],
            "expenses_total": totals["expenses"]}


async def car_save(car_id: int | None, data: dict) -> dict:
    name = str(data.get("name", "")).strip()[:100]
    plate = str(data.get("plate", "")).strip().upper()[:20]
    if not name or not plate:
        raise ApiError("Укажите название и госномер")
    price = _int(data.get("price"), "цена")
    if not price:
        raise ApiError("Укажите цену за сутки")
    deposit = _int(data.get("deposit") or 0, "залог")
    trans = data.get("transmission") or None
    if trans and trans not in TRANSMISSION:
        raise ApiError("Неверная коробка")
    status = data.get("status") or "free"
    if status not in CAR_STATUS:
        raise ApiError("Неверный статус")
    values = [name, plate, price, deposit, trans, str(data.get("description", "")).strip()[:500] or None, status]
    values += [_date(data.get(f), DOC_FIELDS[f], allow_none=True) for f in DOC_FIELDS]
    cols = ["name", "plate", "price_per_day", "deposit", "transmission", "description", "status", *DOC_FIELDS]
    if car_id:
        if not await fetchone("SELECT id FROM cars WHERE id = ?", (car_id,)):
            raise ApiError("Машина не найдена")
        await execute(f"UPDATE cars SET {', '.join(c + ' = ?' for c in cols)} WHERE id = ?", (*values, car_id))
    else:
        car_id = await execute(
            f"INSERT INTO cars ({', '.join(cols)}, created_at) VALUES ({', '.join('?' * len(cols))}, ?)",
            (*values, now_str()))
    return await car(car_id)


async def car_status(car_id: int, status: str) -> dict:
    if status not in CAR_STATUS:
        raise ApiError("Неверный статус")
    await execute("UPDATE cars SET status = ? WHERE id = ?", (status, car_id))
    return await car(car_id)


async def car_photo(car_id: int, path: str) -> dict:
    await execute("UPDATE cars SET photo = ? WHERE id = ?", (path, car_id))
    return await car(car_id)


# ---------- Клиенты ----------
def client_row(c: dict) -> dict:
    return {"id": c["id"], "name": c["full_name"] or "Без имени", "phone": c["phone"] or "",
            "has_tg": bool(c["tg_id"]), "blacklisted": bool(c["blacklisted"]),
            "has_passport": bool(c["passport_photo"]), "has_license": bool(c["license_photo"])}


async def clients(q: str = "", only: str = "") -> dict:
    q = (q or "").strip()
    if only == "black":
        rows = await fetchall("SELECT * FROM clients WHERE blacklisted = 1 ORDER BY full_name")
    elif q:
        digits = "".join(ch for ch in q if ch.isdigit())
        rows = await fetchall(
            "SELECT * FROM clients WHERE full_name LIKE ? OR (? != '' AND REPLACE(REPLACE(phone, ' ', ''), '-', '') LIKE ?) "
            "ORDER BY full_name LIMIT 100", (f"%{q}%", digits, f"%{digits}%"))
    else:
        rows = await fetchall("SELECT * FROM clients ORDER BY id DESC LIMIT 100")
    return {"items": [client_row(c) for c in rows]}


async def client(client_id: int) -> dict:
    c = await fetchone("SELECT * FROM clients WHERE id = ?", (client_id,))
    if not c:
        raise ApiError("Клиент не найден")
    rows = await find_bookings("b.client_id = ?", (client_id,), order="b.start_date DESC")
    paid = sum(b["paid"] for b in rows)
    debt = sum(b["total_price"] - b["paid"] for b in rows
               if b["status"] in ("active", "completed") and b["total_price"] > b["paid"])
    return {**client_row(c), "bookings": [booking_row(b) for b in rows[:30]], "paid_total": paid,
            "debt_total": debt, "rentals": len([b for b in rows if b["status"] in ("active", "completed")])}


async def client_block(client_id: int, value: bool) -> dict:
    await execute("UPDATE clients SET blacklisted = ? WHERE id = ?", (1 if value else 0, client_id))
    return await client(client_id)


async def client_message(client_id: int, text: str) -> dict:
    c = await fetchone("SELECT * FROM clients WHERE id = ?", (client_id,))
    if not c:
        raise ApiError("Клиент не найден")
    text = (text or "").strip()
    if not text:
        raise ApiError("Пустое сообщение")
    from html import escape
    ok = await send_to_client(c["tg_id"], f"💬 <b>Сообщение от владельца:</b>\n\n{escape(text[:2000])}")
    if not ok:
        raise ApiError("Не удалось отправить: клиент не писал боту или заблокировал его. Позвоните.")
    return {"message": "Отправлено"}


async def client_doc_path(client_id: int, kind: str) -> str | None:
    c = await fetchone("SELECT passport_photo, license_photo FROM clients WHERE id = ?", (client_id,))
    if not c:
        return None
    return c["passport_photo"] if kind == "passport" else c["license_photo"]


# ---------- Финансы ----------
def expense_row(e: dict) -> dict:
    return {"id": e["id"], "car_id": e["car_id"], "category": e["category"], "amount": e["amount"],
            "note": e["note"] or "", "date": e["date"], "car_name": e.get("car_name") or ""}


def period_range(p: str):
    t = today()
    if p == "today":
        return t, t
    if p == "week":
        return t - timedelta(days=6), t
    if p == "prev_month":
        first = t.replace(day=1)
        last = first - timedelta(days=1)
        return last.replace(day=1), last
    if p == "year":
        return t.replace(month=1, day=1), t
    return t.replace(day=1), t  # month


async def _money(start: str, end: str) -> dict:
    inc = await fetchone(
        """SELECT COALESCE(SUM(amount), 0) AS total,
                  COALESCE(SUM(CASE WHEN method = 'cash' THEN amount END), 0) AS cash,
                  COALESCE(SUM(CASE WHEN method = 'card' THEN amount END), 0) AS card
           FROM payments WHERE kind = 'rent' AND substr(created_at, 1, 10) BETWEEN ? AND ?""", (start, end))
    exp = await fetchone("SELECT COALESCE(SUM(amount), 0) AS total FROM expenses WHERE date BETWEEN ? AND ?",
                         (start, end))
    return {"income": inc["total"], "cash": inc["cash"], "card": inc["card"], "expenses": exp["total"],
            "profit": inc["total"] - exp["total"]}


async def finance(period: str) -> dict:
    s, e = period_range(period)
    start, end = s.isoformat(), e.isoformat()
    by_car = await fetchall(
        """SELECT c.id, c.name, c.plate,
                  COALESCE((SELECT SUM(p.amount) FROM payments p JOIN bookings b ON b.id = p.booking_id
                            WHERE b.car_id = c.id AND p.kind = 'rent'
                              AND substr(p.created_at, 1, 10) BETWEEN ? AND ?), 0) AS income,
                  COALESCE((SELECT SUM(x.amount) FROM expenses x
                            WHERE x.car_id = c.id AND x.date BETWEEN ? AND ?), 0) AS expenses
           FROM cars c ORDER BY c.name""", (start, end, start, end))
    general = await fetchone(
        "SELECT COALESCE(SUM(amount), 0) AS s FROM expenses WHERE car_id IS NULL AND date BETWEEN ? AND ?",
        (start, end))
    by_cat = await fetchall(
        "SELECT category, SUM(amount) AS total FROM expenses WHERE date BETWEEN ? AND ? GROUP BY category ORDER BY total DESC",
        (start, end))
    exp = await fetchall(
        """SELECT x.*, c.name AS car_name FROM expenses x LEFT JOIN cars c ON c.id = x.car_id
           WHERE x.date BETWEEN ? AND ? ORDER BY x.date DESC, x.id DESC""", (start, end))
    debt_rows = await debtors()
    held = await fetchall(
        f"SELECT * FROM ({_held_sql()}) WHERE deposit_held > 0 ORDER BY end_date")
    return {
        "start": start, "end": end, **(await _money(start, end)),
        "by_car": [{**r, "profit": r["income"] - r["expenses"]} for r in by_car],
        "general_expenses": general["s"], "by_category": by_cat,
        "expenses_list": [expense_row(x) for x in exp],
        "debtors": [booking_row(b) for b in debt_rows],
        "deposits": [booking_row(b) for b in held],
        "deposits_total": sum(b["deposit_held"] for b in held),
    }


def _held_sql():
    from db import BOOKING_SELECT
    return BOOKING_SELECT + " WHERE b.deposit_status = 'held'"


async def expense_add(data: dict) -> dict:
    category = str(data.get("category", "")).strip()
    if category not in EXPENSE_CATEGORIES:
        raise ApiError("Выберите категорию")
    amount = _int(data.get("amount"), "сумма")
    if not amount:
        raise ApiError("Укажите сумму")
    car_id = _int(data.get("car_id"), "машина", allow_none=True) or None
    if car_id and not await fetchone("SELECT id FROM cars WHERE id = ?", (car_id,)):
        raise ApiError("Машина не найдена")
    day = _date(data.get("date") or today().isoformat())
    await execute(
        "INSERT INTO expenses (car_id, category, amount, note, date, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (car_id, category, amount, str(data.get("note", "")).strip()[:300] or None, day, now_str()))
    return {"message": "Расход записан"}


async def expense_delete(expense_id: int) -> dict:
    await execute("DELETE FROM expenses WHERE id = ?", (expense_id,))
    return {"message": "Расход удалён"}


async def meta() -> dict:
    cars_ = await fetchall("SELECT id, name, plate, price_per_day, deposit, status FROM cars ORDER BY name")
    return {"categories": EXPENSE_CATEGORIES, "fuel_levels": FUEL_LEVELS, "transmission": TRANSMISSION,
            "car_status": CAR_STATUS, "doc_fields": DOC_FIELDS, "today": today().isoformat(),
            "cars": [{"id": c["id"], "name": c["name"], "plate": c["plate"], "price": c["price_per_day"],
                      "deposit": c["deposit"], "status": c["status"]} for c in cars_]}
