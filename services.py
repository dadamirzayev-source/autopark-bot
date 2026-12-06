"""Операции с бронями для приложения: те же правила и уведомления клиенту, что и в боте."""
from html import escape

from db import execute, fetchone, find_conflict, get_booking, get_or_create_client
from notify import send_to_client
from utils import d, money, now_str, rent_days


class ServiceError(Exception):
    pass


async def _booking(booking_id: int) -> dict:
    b = await get_booking(booking_id)
    if not b:
        raise ServiceError("Бронь не найдена")
    return b


async def accept(booking_id: int) -> str:
    b = await _booking(booking_id)
    if b["status"] != "pending":
        raise ServiceError("Эта бронь уже обработана")
    conflict = await find_conflict(b["car_id"], b["start_date"], b["end_date"], b["id"])
    if conflict:
        raise ServiceError(f"Машина уже занята бронью #{conflict['id']} "
                           f"({d(conflict['start_date'])} — {d(conflict['end_date'])})")
    await execute("UPDATE bookings SET status = 'confirmed' WHERE id = ?", (b["id"],))
    await send_to_client(
        b["tg_id"],
        f"✅ Ваша бронь #{b['id']} подтверждена!\n\n"
        f"🚗 {escape(b['car_name'])}\n📅 {d(b['start_date'])} — {d(b['end_date'])}\n"
        f"💵 Сумма: {money(b['total_price'])}"
        + (f"\n🔒 Залог: {money(b['deposit'])}" if b["deposit"] else "")
        + "\n\nОплата при получении машины (наличные или перевод на карту).",
    )
    return "Бронь подтверждена"


async def reject(booking_id: int) -> str:
    b = await _booking(booking_id)
    if b["status"] != "pending":
        raise ServiceError("Эта бронь уже обработана")
    await execute("UPDATE bookings SET status = 'rejected' WHERE id = ?", (b["id"],))
    await send_to_client(
        b["tg_id"],
        f"😔 К сожалению, бронь #{b['id']} ({escape(b['car_name'])}, "
        f"{d(b['start_date'])} — {d(b['end_date'])}) не подтверждена.\n"
        "Выберите другие даты или машину, либо свяжитесь с владельцем.",
    )
    return "Бронь отклонена"


async def cancel(booking_id: int) -> str:
    b = await _booking(booking_id)
    if b["status"] not in ("pending", "confirmed"):
        raise ServiceError("Отменить можно только бронь, по которой машина ещё не выдана")
    await execute("UPDATE bookings SET status = 'cancelled' WHERE id = ?", (b["id"],))
    await send_to_client(b["tg_id"], f"🚫 Бронь #{b['id']} ({escape(b['car_name'])}) отменена.")
    return "Бронь отменена"


async def issue(booking_id: int) -> str:
    b = await _booking(booking_id)
    if b["status"] != "confirmed":
        raise ServiceError("Выдать можно только подтверждённую бронь")
    busy = await fetchone(
        "SELECT id FROM bookings WHERE car_id = ? AND status = 'active' AND id != ?",
        (b["car_id"], b["id"]),
    )
    if busy:
        raise ServiceError(f"Машина ещё не возвращена по брони #{busy['id']}")
    await execute("UPDATE bookings SET status = 'active' WHERE id = ?", (b["id"],))
    await execute("UPDATE cars SET status = 'rented' WHERE id = ?", (b["car_id"],))
    await send_to_client(
        b["tg_id"],
        f"🔑 Машина {escape(b['car_name'])} выдана. Счастливого пути!\n"
        f"Вернуть нужно {d(b['end_date'])}.",
    )
    debt = b["total_price"] - b["paid"]
    return "Машина выдана" + (f". Не оплачено {money(debt)}" if debt > 0 else "")


async def return_car(booking_id: int) -> str:
    b = await _booking(booking_id)
    if b["status"] != "active":
        raise ServiceError("Эта бронь не в аренде")
    await execute("UPDATE bookings SET status = 'completed' WHERE id = ?", (b["id"],))
    await execute("UPDATE cars SET status = 'free' WHERE id = ? AND status = 'rented'", (b["car_id"],))
    await send_to_client(b["tg_id"], "🏁 Спасибо, что выбрали нас! Будем рады видеть вас снова.")
    notes = []
    debt = b["total_price"] - b["paid"]
    if debt > 0:
        notes.append(f"не оплачено {money(debt)}")
    if b["deposit_status"] == "held":
        notes.append(f"верните залог {money(b['deposit_held'])}")
    return "Машина принята" + (". Внимание: " + "; ".join(notes) if notes else "")


async def add_payment(booking_id: int, kind: str, method: str, amount: int) -> str:
    b = await _booking(booking_id)
    if kind not in ("rent", "deposit_in"):
        raise ServiceError("Неизвестный вид оплаты")
    if method not in ("cash", "card"):
        raise ServiceError("Выберите: наличные или карта")
    if not amount or amount <= 0 or amount > 10**11:
        raise ServiceError("Неверная сумма")
    if b["status"] in ("rejected",):
        raise ServiceError("Бронь отклонена")
    await execute(
        "INSERT INTO payments (booking_id, amount, method, kind, created_at) VALUES (?, ?, ?, ?, ?)",
        (b["id"], amount, method, kind, now_str()),
    )
    if kind == "deposit_in":
        await execute("UPDATE bookings SET deposit_status = 'held' WHERE id = ?", (b["id"],))
    return f"Записано: {money(amount)}"


async def deposit_out(booking_id: int) -> str:
    b = await _booking(booking_id)
    if b["deposit_held"] <= 0:
        raise ServiceError("Залог по этой брони не числится")
    await execute(
        "INSERT INTO payments (booking_id, amount, method, kind, created_at) "
        "VALUES (?, ?, 'cash', 'deposit_out', ?)",
        (b["id"], b["deposit_held"], now_str()),
    )
    await execute("UPDATE bookings SET deposit_status = 'returned' WHERE id = ?", (b["id"],))
    return f"Залог {money(b['deposit_held'])} возвращён"


async def create_booking(car_id: int, full_name: str, phone: str, start: str, end: str,
                         total: int | None, deposit: int | None, comment: str = "") -> int:
    """Бронь, которую Шавкат вносит сам (клиент позвонил или пришёл)."""
    car = await fetchone("SELECT * FROM cars WHERE id = ?", (car_id,))
    if not car:
        raise ServiceError("Машина не найдена")
    if not full_name.strip() or not phone.strip():
        raise ServiceError("Укажите имя и телефон клиента")
    if not start or not end or end <= start:
        raise ServiceError("Дата возврата должна быть позже даты получения")
    conflict = await find_conflict(car_id, start, end)
    if conflict:
        raise ServiceError(f"Машина занята бронью #{conflict['id']} "
                           f"({d(conflict['start_date'])} — {d(conflict['end_date'])})")
    digits = "".join(ch for ch in phone if ch.isdigit())
    client = None
    if digits:
        client = await fetchone(
            "SELECT * FROM clients WHERE REPLACE(REPLACE(REPLACE(phone, ' ', ''), '-', ''), '+', '') LIKE ?",
            (f"%{digits[-9:]}",),
        )
    if not client:
        client_id = await execute(
            "INSERT INTO clients (full_name, phone, created_at) VALUES (?, ?, ?)",
            (full_name.strip()[:100], phone.strip()[:30], now_str()),
        )
    else:
        client_id = client["id"]
        if client["blacklisted"]:
            raise ServiceError("Этот клиент в чёрном списке")
    if total is None:
        total = car["price_per_day"] * rent_days(start, end)
    if deposit is None:
        deposit = car["deposit"]
    return await execute(
        "INSERT INTO bookings (car_id, client_id, start_date, end_date, total_price, deposit, "
        "status, comment, created_at) VALUES (?, ?, ?, ?, ?, ?, 'confirmed', ?, ?)",
        (car_id, client_id, start, end, total, deposit, comment.strip()[:300] or None, now_str()),
    )


__all__ = ["ServiceError", "accept", "reject", "cancel", "issue", "return_car", "add_payment",
           "deposit_out", "create_booking", "get_or_create_client"]
