"""Данные для приложения Шавката. Без веб-фреймворка — чтобы логику было легко проверить.
lang — язык приложения ("ru" или "uz"): на нём возвращаются подписи и сообщения."""
import os
import json
from datetime import date, timedelta
from html import escape

import services
from db import BOOKING_SELECT, debtors, execute, fetchall, fetchone, find_bookings, get_booking
from i18n import tr
import carimg
from notify import send_to_client
from utils import (BOOKING_STATUS, CAR_COLORS, CAR_STATUS, DEPOSIT_STATUS, DOC_FIELDS, METHOD, RATE_TYPE, TRANSMISSION,
                   doc_warnings, labels, lbl, now_str, rent_days, tariff_text, today, tomorrow)

EXPENSE_CATEGORIES = {
    "fuel": {"ru": "Бензин", "uz": "Benzin"},
    "repair": {"ru": "Ремонт", "uz": "Ta'mirlash"},
    "parts": {"ru": "Запчасти", "uz": "Ehtiyot qismlar"},
    "wash": {"ru": "Мойка", "uz": "Yuvish"},
    "insurance": {"ru": "Страховка", "uz": "Sug'urta"},
    "fine": {"ru": "Штраф", "uz": "Jarima"},
    "tax": {"ru": "Налог", "uz": "Soliq"},
    "other": {"ru": "Другое", "uz": "Boshqa"},
}
FUEL_LEVELS = {
    "0": {"ru": "Пусто", "uz": "Bo'sh"},
    "1/4": {"ru": "1/4", "uz": "1/4"},
    "1/2": {"ru": "1/2", "uz": "1/2"},
    "3/4": {"ru": "3/4", "uz": "3/4"},
    "full": {"ru": "Полный", "uz": "To'liq"},
}
PAY_KINDS = {
    "rent": {"ru": "Аренда", "uz": "Ijara"},
    "deposit_in": {"ru": "Залог принят", "uz": "Garov olindi"},
    "deposit_out": {"ru": "Залог возвращён", "uz": "Garov qaytarildi"},
}


class ApiError(Exception):
    pass


def _int(v, name, lang, allow_none=False):
    if v in (None, "") and allow_none:
        return None
    try:
        n = int(str(v).replace(" ", ""))
    except (TypeError, ValueError):
        raise ApiError(tr(lang, f"Неверное значение: {name}", f"Noto'g'ri qiymat: {name}"))
    if n < 0 or n > 10**11:
        raise ApiError(tr(lang, f"Неверное значение: {name}", f"Noto'g'ri qiymat: {name}"))
    return n


def _date(v, name, lang, allow_none=False):
    if v in (None, "") and allow_none:
        return None
    try:
        return date.fromisoformat(str(v)[:10]).isoformat()
    except ValueError:
        raise ApiError(tr(lang, f"Неверная дата: {name}", f"Noto'g'ri sana: {name}"))


# ---------- Брони ----------
def booking_row(b: dict, lang: str) -> dict:
    debt = b["total_price"] - b["paid"]
    overdue = b["status"] == "active" and b["end_date"] < today().isoformat()
    return {
        "id": b["id"], "status": b["status"], "status_text": lbl(BOOKING_STATUS, b["status"], lang),
        "car_id": b["car_id"], "car_name": b["car_name"], "plate": b["plate"],
        "client_id": b["client_id"], "client_name": b["full_name"], "phone": b["phone"],
        "has_tg": bool(b["tg_id"]), "blacklisted": bool(b["blacklisted"]),
        "start_date": b["start_date"], "end_date": b["end_date"],
        "days": rent_days(b["start_date"], b["end_date"]),
        "total": b["total_price"], "paid": b["paid"], "debt": max(debt, 0),
        "deposit": b["deposit"], "deposit_status": b["deposit_status"],
        "deposit_status_text": lbl(DEPOSIT_STATUS, b["deposit_status"], lang),
        "deposit_held": b["deposit_held"], "comment": b.get("comment") or "",
        "rate_type": b.get("rate_type") or "day", "months": b.get("months") or 0, "tariff": tariff_text(b, lang),
        "overdue_days": (today() - date.fromisoformat(b["end_date"])).days if overdue else 0,
        "created_at": b["created_at"],
    }


VIEWS = {
    "new": ("b.status = 'pending'", "b.start_date"),
    "active": ("b.status = 'active'", "b.end_date"),
    "upcoming": ("b.status = 'confirmed'", "b.start_date"),
    "all": ("1 = 1", "b.id DESC"),
}


async def bookings(view: str, lang: str = "ru") -> dict:
    ts, tm = today().isoformat(), tomorrow().isoformat()
    if view in ("today", "tomorrow"):
        day = ts if view == "today" else tm
        give = await find_bookings("b.status = 'confirmed' AND b.start_date = ?", (day,))
        take = await find_bookings("b.status = 'active' AND b.end_date = ?", (day,))
        return {"groups": [
            {"title": tr(lang, "Выдать машину", "Mashina berish"), "items": [booking_row(b, lang) for b in give]},
            {"title": tr(lang, "Принять обратно", "Qaytarib olish"), "items": [booking_row(b, lang) for b in take]},
        ]}
    if view == "overdue":
        rows = await find_bookings("b.status = 'active' AND b.end_date < ?", (ts,), order="b.end_date")
    elif view in VIEWS:
        where, order = VIEWS[view]
        rows = await find_bookings(where, order=order)
        if view == "all":
            rows = rows[:200]
    else:
        raise ApiError(tr(lang, "Неизвестный список", "Noma'lum ro'yxat"))
    return {"groups": [{"title": "", "items": [booking_row(b, lang) for b in rows]}]}


async def booking(booking_id: int, lang: str = "ru") -> dict:
    b = await get_booking(booking_id)
    if not b:
        raise ApiError(tr(lang, "Бронь не найдена", "Bron topilmadi"))
    pays = await fetchall("SELECT * FROM payments WHERE booking_id = ? ORDER BY id", (booking_id,))
    acts = await fetchall("SELECT * FROM acts WHERE booking_id = ? ORDER BY id", (booking_id,))
    exts = await fetchall("SELECT * FROM extensions WHERE booking_id = ? ORDER BY id", (booking_id,))
    return {
        **booking_row(b, lang),
        "has_passport": bool(b["passport_photo"]), "has_license": bool(b["license_photo"]),
        "payments": [{"id": p["id"], "amount": p["amount"], "method": lbl(METHOD, p["method"], lang),
                      "kind": lbl(PAY_KINDS, p["kind"], lang), "created_at": p["created_at"]} for p in pays],
        "acts": [{"id": a["id"], "kind": a["kind"], "mileage": a["mileage"],
                  "fuel": lbl(FUEL_LEVELS, a["fuel"], lang) if a["fuel"] else "",
                  "note": a["note"] or "", "photos": json.loads(a["photos"] or "[]"),
                  "created_at": a["created_at"]} for a in acts],
        "extensions": [{"old_end": e["old_end"], "new_end": e["new_end"], "extra": e["extra"],
                        "created_at": e["created_at"]} for e in exts],
    }


async def extension_quote(booking_id: int, end: str, months: int, lang: str = "ru") -> dict:
    try:
        q = await services.extension_quote(booking_id, end, months, lang)
    except services.ServiceError as e:
        raise ApiError(str(e))
    q.pop("booking")
    return q


async def extend(booking_id: int, data: dict, lang: str = "ru") -> dict:
    extra = str(data.get("extra", "")).strip()
    try:
        months = int(data.get("months") or 0)
        msg = await services.extend_to(booking_id, str(data.get("end", "")),
                                       int("".join(ch for ch in extra if ch.isdigit())) if extra else None, lang, months)
    except services.ServiceError as e:
        raise ApiError(str(e))
    except ValueError:
        raise ApiError(tr(lang, "Неверные данные", "Noto'g'ri ma'lumot"))
    return {"message": msg, "booking": await booking(booking_id, lang)}


ACTIONS = {
    "accept": services.accept, "reject": services.reject, "cancel": services.cancel,
    "issue": services.issue, "return": services.return_car, "deposit_out": services.deposit_out,
}


async def booking_action(booking_id: int, action: str, data: dict, lang: str = "ru") -> dict:
    try:
        if action in ACTIONS:
            msg = await ACTIONS[action](booking_id, lang=lang)
        elif action in ("pay", "deposit_in"):
            kind = "rent" if action == "pay" else "deposit_in"
            msg = await services.add_payment(booking_id, kind, data.get("method", ""),
                                             _int(data.get("amount"), tr(lang, "сумма", "summa"), lang), lang=lang)
        else:
            raise ApiError(tr(lang, "Неизвестное действие", "Noma'lum amal"))
    except services.ServiceError as e:
        raise ApiError(str(e))
    return {"message": msg, "booking": await booking(booking_id, lang)}


async def booking_set_price(booking_id: int, data: dict, lang: str = "ru") -> dict:
    try:
        msg = await services.set_price(booking_id, _int(data.get("amount"), tr(lang, "сумма", "summa"), lang), lang=lang)
    except services.ServiceError as e:
        raise ApiError(str(e))
    return {"message": msg, "booking": await booking(booking_id, lang)}


async def booking_create(data: dict, lang: str = "ru") -> dict:
    try:
        bid = await services.create_booking(
            _int(data.get("car_id"), tr(lang, "машина", "mashina"), lang),
            str(data.get("name", "")), str(data.get("phone", "")),
            _date(data.get("start"), tr(lang, "получение", "olish"), lang),
            _date(data.get("end"), tr(lang, "возврат", "qaytarish"), lang, allow_none=True),
            _int(data.get("total"), tr(lang, "сумма", "summa"), lang, allow_none=True),
            _int(data.get("deposit"), tr(lang, "залог", "garov"), lang, allow_none=True),
            str(data.get("comment", "")), lang=lang, rate_type=str(data.get("rate_type") or "day"),
            months=_int(data.get("months") or 0, tr(lang, "месяцы", "oylar"), lang))
    except services.ServiceError as e:
        raise ApiError(str(e))
    return {"message": tr(lang, f"Бронь #{bid} создана", f"#{bid} bron yaratildi"), "booking": await booking(bid, lang)}


async def act_save(booking_id: int, kind: str, mileage, fuel, note: str, photos: list[str], lang: str = "ru") -> dict:
    if kind not in ("issue", "return"):
        raise ApiError(tr(lang, "Неизвестный вид акта", "Noma'lum dalolatnoma turi"))
    if not await get_booking(booking_id):
        raise ApiError(tr(lang, "Бронь не найдена", "Bron topilmadi"))
    if fuel and fuel not in FUEL_LEVELS:
        raise ApiError(tr(lang, "Неверный уровень топлива", "Noto'g'ri yoqilg'i darajasi"))
    await execute(
        "INSERT INTO acts (booking_id, kind, mileage, fuel, note, photos, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (booking_id, kind, _int(mileage, tr(lang, "пробег", "probeg"), lang, allow_none=True), fuel or None,
         (note or "").strip()[:500] or None, json.dumps(photos), now_str()))
    return {"ok": True}


# ---------- Сводка ----------
async def showcase(lang: str = "ru") -> list[dict]:
    """Машины для витрины на главном экране: настоящее фото или картинка без надписей."""
    rows = await fetchall("""SELECT * FROM cars WHERE status != 'archived'
                             ORDER BY (photo IS NULL OR photo = ''), CASE status WHEN 'free' THEN 0 WHEN 'rented' THEN 1 ELSE 2 END, name""")
    out = []
    for c in rows:
        c = dict(c)
        real = bool(c["photo"]) and os.path.exists(c["photo"])
        try:
            image = c["photo"] if real else carimg.generated_path(c, lang, bare=True)
        except Exception:
            image = ""
        out.append({"id": c["id"], "name": c["name"], "plate": c["plate"], "image": image, "real": real,
                    "image_v": carimg.version(image) if image else 0,
                    "status": c["status"], "status_text": lbl(CAR_STATUS, c["status"], lang),
                    "color_text": lbl(CAR_COLORS, c["color"], lang) if c["color"] in CAR_COLORS else ""})
    return out


async def dashboard(lang: str = "ru") -> dict:
    ts = today().isoformat()
    fleet = {r["status"]: r["n"] for r in await fetchall("SELECT status, COUNT(*) AS n FROM cars GROUP BY status")}
    give = await find_bookings("b.status = 'confirmed' AND b.start_date = ?", (ts,))
    take = await find_bookings("b.status = 'active' AND b.end_date = ?", (ts,))
    overdue = await find_bookings("b.status = 'active' AND b.end_date < ?", (ts,), order="b.end_date")
    pending = await fetchone("SELECT COUNT(*) AS n FROM bookings WHERE status = 'pending'")
    debt_rows = await debtors()
    income = await fetchone(
        "SELECT COALESCE(SUM(amount), 0) AS s FROM payments WHERE kind = 'rent' AND substr(created_at, 1, 10) = ?", (ts,))
    month = await _money(today().replace(day=1).isoformat(), ts)
    docs = []
    for car in await fetchall("SELECT * FROM cars WHERE status != 'archived' ORDER BY name"):
        for w in doc_warnings(car, lang):
            docs.append({"car_id": car["id"], "car": f"{car['name']} ({car['plate']})", "text": w})
    return {
        "date": ts, "fleet": {k: fleet.get(k, 0) for k in CAR_STATUS},
        "showcase": await showcase(lang),
        "give": [booking_row(b, lang) for b in give], "take": [booking_row(b, lang) for b in take],
        "overdue": [booking_row(b, lang) for b in overdue], "pending": pending["n"],
        "debtors": len(debt_rows), "debt_total": sum(b["total_price"] - b["paid"] for b in debt_rows),
        "income_today": income["s"], "month": month, "docs": docs,
    }


# ---------- Машины ----------
def car_row(c: dict, lang: str) -> dict:
    image, generated = carimg.car_image(dict(c), lang)
    return {
        "image": image, "image_generated": generated, "image_v": carimg.version(image) if image else 0,
        "color": c["color"] or "", "color_text": lbl(CAR_COLORS, c["color"], lang) if c["color"] in CAR_COLORS else "",
        "id": c["id"], "name": c["name"], "plate": c["plate"], "price": c["price_per_day"],
        "price_month": c["price_per_month"] or 0, "negotiable": bool(c["price_negotiable"]),
        "deposit": c["deposit"], "status": c["status"], "status_text": tr(lang, "🗑 Удалена", "🗑 O'chirilgan") if c["status"] == "archived" else lbl(CAR_STATUS, c["status"], lang),
        "transmission": c["transmission"] or "", "description": c["description"] or "",
        "photo": c["photo"] or "", "insurance_until": c["insurance_until"] or "",
        "inspection_until": c["inspection_until"] or "", "service_until": c["service_until"] or "",
        "warnings": doc_warnings(c, lang),
    }


async def cars(lang: str = "ru", status: str = "") -> dict:
    where = "WHERE status = ?" if status in CAR_STATUS else "WHERE status != 'archived'"
    rows = await fetchall(
        f"SELECT * FROM cars {where} ORDER BY CASE status WHEN 'free' THEN 0 WHEN 'rented' THEN 1 ELSE 2 END, name",
        (status,) if status in CAR_STATUS else ())
    # у машин в аренде — у кого и до какого числа
    active = {b["car_id"]: b for b in await find_bookings("b.status = 'active'")}
    items = []
    for c in rows:
        item = car_row(c, lang)
        b = active.get(c["id"])
        if b:
            item["rent"] = {"booking_id": b["id"], "client": b["full_name"], "end_date": b["end_date"],
                            "overdue": b["end_date"] < today().isoformat()}
        items.append(item)
    counts = {r["status"]: r["n"] for r in await fetchall("SELECT status, COUNT(*) AS n FROM cars GROUP BY status")}
    return {"items": items, "counts": {k: counts.get(k, 0) for k in CAR_STATUS}}


async def car(car_id: int, lang: str = "ru") -> dict:
    c = await fetchone("SELECT * FROM cars WHERE id = ?", (car_id,))
    if not c:
        raise ApiError(tr(lang, "Машина не найдена", "Mashina topilmadi"))
    ts = today().isoformat()
    active = await find_bookings("b.car_id = ? AND b.status = 'active'", (car_id,))
    current = await find_bookings(
        "b.car_id = ? AND b.status IN ('confirmed', 'pending') AND b.end_date >= ?", (car_id, ts))
    history = await find_bookings("b.car_id = ? AND b.status = 'completed'", (car_id,), order="b.end_date DESC")
    exp = await fetchall("SELECT * FROM expenses WHERE car_id = ? ORDER BY date DESC, id DESC LIMIT 20", (car_id,))
    totals = await fetchone(
        """SELECT COALESCE((SELECT SUM(p.amount) FROM payments p JOIN bookings b ON b.id = p.booking_id
                            WHERE b.car_id = ? AND p.kind = 'rent'), 0) AS income,
                  COALESCE((SELECT SUM(amount) FROM expenses WHERE car_id = ?), 0) AS expenses""",
        (car_id, car_id))
    return {**car_row(c, lang), "status_actions": await services.car_status_actions(c),
            "bookings": [booking_row(b, lang) for b in active + current],
            "history": [booking_row(b, lang) for b in history[:10]],
            "expenses": [expense_row(e, lang) for e in exp], "income_total": totals["income"],
            "expenses_total": totals["expenses"]}


async def car_save(car_id: int | None, data: dict, lang: str = "ru") -> dict:
    name = str(data.get("name", "")).strip()[:100]
    plate = str(data.get("plate", "")).strip().upper()[:20]
    if not name or not plate:
        raise ApiError(tr(lang, "Укажите название и госномер", "Nomi va davlat raqamini kiriting"))
    price = _int(data.get("price") or 0, tr(lang, "цена", "narx"), lang)
    price_month = _int(data.get("price_month") or 0, tr(lang, "цена за месяц", "oylik narx"), lang)
    negotiable = 1 if data.get("negotiable") else 0
    if not price and not price_month and not negotiable:
        raise ApiError(tr(lang, "Укажите цену за сутки, за месяц или отметьте «Договорная»",
                          "Kunlik, oylik narxni kiriting yoki «Kelishilgan» ni belgilang"))
    deposit = _int(data.get("deposit") or 0, tr(lang, "залог", "garov"), lang)
    trans = data.get("transmission") or None
    if trans and trans not in TRANSMISSION:
        raise ApiError(tr(lang, "Неверная коробка", "Noto'g'ri uzatmalar qutisi"))
    color = data.get("color") or None
    if color and color not in CAR_COLORS:
        raise ApiError(tr(lang, "Неверный цвет", "Noto'g'ri rang"))
    values = [name, plate, price, price_month, negotiable, deposit, trans, color,
              str(data.get("description", "")).strip()[:500] or None]
    values += [_date(data.get(f), lbl(DOC_FIELDS, f, lang), lang, allow_none=True) for f in DOC_FIELDS]
    cols = ["name", "plate", "price_per_day", "price_per_month", "price_negotiable", "deposit", "transmission", "color",
            "description", *DOC_FIELDS]
    if car_id:
        if not await fetchone("SELECT id FROM cars WHERE id = ?", (car_id,)):
            raise ApiError(tr(lang, "Машина не найдена", "Mashina topilmadi"))
        await execute(f"UPDATE cars SET {', '.join(c + ' = ?' for c in cols)} WHERE id = ?", (*values, car_id))
    else:
        car_id = await execute(
            f"INSERT INTO cars ({', '.join(cols)}, created_at) VALUES ({', '.join('?' * len(cols))}, ?)",
            (*values, now_str()))
    return await car(car_id, lang)


async def car_delete(car_id: int, lang: str = "ru") -> dict:
    try:
        return {"message": await services.delete_car(car_id, lang)}
    except services.ServiceError as e:
        raise ApiError(str(e))


async def car_status(car_id: int, status: str, lang: str = "ru") -> dict:
    try:
        msg = await services.set_car_status(car_id, status, lang=lang)
    except services.ServiceError as e:
        raise ApiError(str(e))
    return {**(await car(car_id, lang)), "message": msg}


async def car_photo_delete(car_id: int, lang: str = "ru") -> dict:
    c = await fetchone("SELECT photo FROM cars WHERE id = ?", (car_id,))
    if not c:
        raise ApiError(tr(lang, "Машина не найдена", "Mashina topilmadi"))
    await execute("UPDATE cars SET photo = NULL WHERE id = ?", (car_id,))
    if c["photo"]:
        try:
            os.remove(c["photo"])
        except OSError:
            pass
    return await car(car_id, lang)


async def car_photo(car_id: int, path: str, lang: str = "ru") -> dict:
    await execute("UPDATE cars SET photo = ? WHERE id = ?", (path, car_id))
    return await car(car_id, lang)


# ---------- Клиенты ----------
def client_row(c: dict, lang: str) -> dict:
    return {"id": c["id"], "name": c["full_name"] or tr(lang, "Без имени", "Ismsiz"), "phone": c["phone"] or "",
            "has_tg": bool(c["tg_id"]), "blacklisted": bool(c["blacklisted"]),
            "has_passport": bool(c["passport_photo"]), "has_license": bool(c["license_photo"])}


async def clients(q: str = "", only: str = "", lang: str = "ru") -> dict:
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
    return {"items": [client_row(c, lang) for c in rows]}


async def client(client_id: int, lang: str = "ru") -> dict:
    c = await fetchone("SELECT * FROM clients WHERE id = ?", (client_id,))
    if not c:
        raise ApiError(tr(lang, "Клиент не найден", "Mijoz topilmadi"))
    rows = await find_bookings("b.client_id = ?", (client_id,), order="b.start_date DESC")
    paid = sum(b["paid"] for b in rows)
    debt = sum(b["total_price"] - b["paid"] for b in rows
               if b["status"] in ("active", "completed") and b["total_price"] > b["paid"])
    return {**client_row(c, lang), "bookings": [booking_row(b, lang) for b in rows[:30]], "paid_total": paid,
            "debt_total": debt, "rentals": len([b for b in rows if b["status"] in ("active", "completed")])}


async def client_block(client_id: int, value: bool, lang: str = "ru") -> dict:
    await execute("UPDATE clients SET blacklisted = ? WHERE id = ?", (1 if value else 0, client_id))
    return await client(client_id, lang)


async def client_message(client_id: int, text: str, lang: str = "ru") -> dict:
    c = await fetchone("SELECT * FROM clients WHERE id = ?", (client_id,))
    if not c:
        raise ApiError(tr(lang, "Клиент не найден", "Mijoz topilmadi"))
    text = (text or "").strip()
    if not text:
        raise ApiError(tr(lang, "Пустое сообщение", "Xabar bo'sh"))
    body = escape(text[:2000])
    ok = await send_to_client(c["tg_id"], lambda cl: tr(cl, "💬 <b>Сообщение от владельца:</b>\n\n",
                                                        "💬 <b>Egasidan xabar:</b>\n\n") + body)
    if not ok:
        raise ApiError(tr(lang, "Не удалось отправить: клиент не писал боту или заблокировал его. Позвоните.",
                          "Yuborib bo'lmadi: mijoz botga yozmagan yoki uni bloklagan. Qo'ng'iroq qiling."))
    return {"message": tr(lang, "Отправлено", "Yuborildi")}


async def client_find(phone: str, lang: str = "ru") -> dict:
    """Клиент пришёл в офис: ищем по телефону, чтобы не заводить второй раз."""
    from db import find_client_by_phone
    c = await find_client_by_phone(phone)
    if not c:
        return {"client": None}
    rows = await find_bookings("b.client_id = ?", (c["id"],))
    debt = sum(b["total_price"] - b["paid"] for b in rows
               if b["status"] in ("active", "completed") and b["total_price"] > b["paid"])
    return {"client": {**client_row(c, lang), "rentals": len([b for b in rows if b["status"] in ("active", "completed")]),
                       "debt_total": debt}}


async def client_set_doc(client_id: int, kind: str, path: str, lang: str = "ru") -> dict:
    if kind not in ("passport", "license"):
        raise ApiError(tr(lang, "Неизвестный документ", "Noma'lum hujjat"))
    if not await fetchone("SELECT id FROM clients WHERE id = ?", (client_id,)):
        raise ApiError(tr(lang, "Клиент не найден", "Mijoz topilmadi"))
    column = "passport_photo" if kind == "passport" else "license_photo"
    await execute(f"UPDATE clients SET {column} = ? WHERE id = ?", (path, client_id))
    return {"message": tr(lang, "Фото сохранено", "Rasm saqlandi")}


async def client_link(client_id: int, bot_username: str, lang: str = "ru") -> dict:
    """Ссылка и QR-код: клиент сканирует — его Telegram привязывается к карточке."""
    from db import link_token
    c = await fetchone("SELECT * FROM clients WHERE id = ?", (client_id,))
    if not c:
        raise ApiError(tr(lang, "Клиент не найден", "Mijoz topilmadi"))
    if c["tg_id"]:
        return {"linked": True}
    url = f"https://t.me/{bot_username}?start=link_{await link_token(client_id)}"
    qr = ""
    try:
        import base64
        import io
        import qrcode
        img = qrcode.make(url, box_size=10, border=2)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        qr = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
    except Exception:
        pass  # без библиотеки qrcode — только ссылка
    text = tr(lang, f"Здравствуйте! Подключитесь к нашему боту — там ваша бронь и напоминания: {url}",
              f"Assalomu alaykum! Botimizga ulaning — u yerda broningiz va eslatmalar: {url}")
    return {"linked": False, "url": url, "qr": qr, "phone": c["phone"] or "", "sms": text}


async def client_doc_path(client_id: int, kind: str) -> str | None:
    c = await fetchone("SELECT passport_photo, license_photo FROM clients WHERE id = ?", (client_id,))
    if not c:
        return None
    return c["passport_photo"] if kind == "passport" else c["license_photo"]


# ---------- Финансы ----------
def expense_row(e: dict, lang: str) -> dict:
    return {"id": e["id"], "car_id": e["car_id"], "category": lbl(EXPENSE_CATEGORIES, e["category"], lang),
            "amount": e["amount"], "note": e["note"] or "", "date": e["date"], "car_name": e.get("car_name") or ""}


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
    exp = await fetchone("SELECT COALESCE(SUM(amount), 0) AS total FROM expenses WHERE date BETWEEN ? AND ?", (start, end))
    return {"income": inc["total"], "cash": inc["cash"], "card": inc["card"], "expenses": exp["total"],
            "profit": inc["total"] - exp["total"]}


async def finance(period: str, lang: str = "ru") -> dict:
    s, e = period_range(period)
    start, end = s.isoformat(), e.isoformat()
    by_car = await fetchall(
        """SELECT c.id, c.name, c.plate,
                  COALESCE((SELECT SUM(p.amount) FROM payments p JOIN bookings b ON b.id = p.booking_id
                            WHERE b.car_id = c.id AND p.kind = 'rent'
                              AND substr(p.created_at, 1, 10) BETWEEN ? AND ?), 0) AS income,
                  COALESCE((SELECT SUM(x.amount) FROM expenses x
                            WHERE x.car_id = c.id AND x.date BETWEEN ? AND ?), 0) AS expenses
           FROM cars c ORDER BY c.status = 'archived', c.name""", (start, end, start, end))
    general = await fetchone(
        "SELECT COALESCE(SUM(amount), 0) AS s FROM expenses WHERE car_id IS NULL AND date BETWEEN ? AND ?", (start, end))
    by_cat = await fetchall(
        "SELECT category, SUM(amount) AS total FROM expenses WHERE date BETWEEN ? AND ? GROUP BY category ORDER BY total DESC",
        (start, end))
    exp = await fetchall(
        """SELECT x.*, c.name AS car_name FROM expenses x LEFT JOIN cars c ON c.id = x.car_id
           WHERE x.date BETWEEN ? AND ? ORDER BY x.date DESC, x.id DESC""", (start, end))
    debt_rows = await debtors()
    held = [b for b in await fetchall(BOOKING_SELECT + " WHERE b.deposit_status = 'held' ORDER BY b.end_date")
            if b["deposit_held"] > 0]
    return {
        "start": start, "end": end, **(await _money(start, end)),
        "by_car": [{**r, "profit": r["income"] - r["expenses"]} for r in by_car],
        "general_expenses": general["s"],
        "by_category": [{"category": lbl(EXPENSE_CATEGORIES, r["category"], lang), "total": r["total"]} for r in by_cat],
        "expenses_list": [expense_row(x, lang) for x in exp],
        "debtors": [booking_row(b, lang) for b in debt_rows],
        "deposits": [booking_row(b, lang) for b in held],
        "deposits_total": sum(b["deposit_held"] for b in held),
    }


async def expense_add(data: dict, lang: str = "ru") -> dict:
    category = str(data.get("category", "")).strip()
    if category not in EXPENSE_CATEGORIES:
        raise ApiError(tr(lang, "Выберите вид расхода", "Xarajat turini tanlang"))
    amount = _int(data.get("amount"), tr(lang, "сумма", "summa"), lang)
    if not amount:
        raise ApiError(tr(lang, "Укажите сумму", "Summani kiriting"))
    car_id = _int(data.get("car_id"), tr(lang, "машина", "mashina"), lang, allow_none=True) or None
    if car_id and not await fetchone("SELECT id FROM cars WHERE id = ?", (car_id,)):
        raise ApiError(tr(lang, "Машина не найдена", "Mashina topilmadi"))
    day = _date(data.get("date") or today().isoformat(), tr(lang, "дата", "sana"), lang)
    await execute(
        "INSERT INTO expenses (car_id, category, amount, note, date, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (car_id, category, amount, str(data.get("note", "")).strip()[:300] or None, day, now_str()))
    return {"message": tr(lang, "Расход записан", "Xarajat yozildi")}


async def expense_delete(expense_id: int, lang: str = "ru") -> dict:
    await execute("DELETE FROM expenses WHERE id = ?", (expense_id,))
    return {"message": tr(lang, "Расход удалён", "Xarajat o'chirildi")}


async def meta(lang: str = "ru") -> dict:
    cars_ = await fetchall("SELECT * FROM cars WHERE status != 'archived' ORDER BY name")
    return {"categories": labels(EXPENSE_CATEGORIES, lang), "fuel_levels": labels(FUEL_LEVELS, lang),
            "transmission": labels(TRANSMISSION, lang),
            "colors": {k: {"name": v[lang] if lang in v else v["ru"], "hex": v["hex"]} for k, v in CAR_COLORS.items()}, "car_status": labels(CAR_STATUS, lang),
            "doc_fields": labels(DOC_FIELDS, lang), "rate_types": labels(RATE_TYPE, lang), "today": today().isoformat(),
            "cars": [{"id": c["id"], "name": c["name"], "plate": c["plate"], "price": c["price_per_day"],
                      "price_month": c["price_per_month"] or 0, "negotiable": bool(c["price_negotiable"]),
                      "deposit": c["deposit"], "status": c["status"]} for c in cars_]}
