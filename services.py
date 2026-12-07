"""Операции с бронями — общие для бота Шавката и приложения.

lang — язык того, кто нажал (Шавкат): на нём возвращаются ответы и ошибки.
Клиенту сообщения уходят на его собственном языке.
"""
from html import escape

from db import execute, fetchone, find_client_by_phone, find_conflict, get_booking
from i18n import tr
from notify import send_to_client
from utils import add_months, d, money, now_str, rent_days


class ServiceError(Exception):
    pass


async def _booking(booking_id: int, lang: str) -> dict:
    b = await get_booking(booking_id)
    if not b:
        raise ServiceError(tr(lang, "Бронь не найдена", "Bron topilmadi"))
    return b


def _busy_msg(conflict: dict, lang: str) -> str:
    return tr(lang, f"Машина уже занята бронью #{conflict['id']}", f"Mashina #{conflict['id']} bron bilan band") + \
        f" ({d(conflict['start_date'])} — {d(conflict['end_date'])})"


async def accept(booking_id: int, lang: str = "ru") -> str:
    b = await _booking(booking_id, lang)
    if b["status"] != "pending":
        raise ServiceError(tr(lang, "Эта бронь уже обработана", "Bu bron allaqachon ko'rib chiqilgan"))
    if not b["total_price"]:
        raise ServiceError(tr(lang, "Сначала укажите цену: кнопка «💵 Указать цену»",
                              "Avval narxni kiriting: «💵 Narxni kiritish» tugmasi"))
    conflict = await find_conflict(b["car_id"], b["start_date"], b["end_date"], b["id"])
    if conflict:
        raise ServiceError(_busy_msg(conflict, lang))
    await execute("UPDATE bookings SET status = 'confirmed' WHERE id = ?", (b["id"],))

    def msg(cl):
        dep = (tr(cl, f"\n🔒 Залог: {money(b['deposit'], cl)}", f"\n🔒 Garov: {money(b['deposit'], cl)}")
               if b["deposit"] else "")
        return (tr(cl, f"✅ Ваша бронь #{b['id']} подтверждена!", f"✅ #{b['id']} broningiz tasdiqlandi!") + "\n\n"
                f"🚗 {escape(b['car_name'])}\n📅 {d(b['start_date'])} — {d(b['end_date'])}\n"
                f"💵 {tr(cl, 'Сумма', 'Summa')}: {money(b['total_price'], cl)}" + dep + "\n\n"
                + tr(cl, "Оплата при получении машины (наличные или перевод на карту).",
                     "To'lov mashinani olganda (naqd yoki kartaga o'tkazma)."))
    await send_to_client(b["tg_id"], msg)
    return tr(lang, "Бронь подтверждена, клиенту отправлено уведомление", "Bron tasdiqlandi, mijozga xabar yuborildi")


async def reject(booking_id: int, lang: str = "ru") -> str:
    b = await _booking(booking_id, lang)
    if b["status"] != "pending":
        raise ServiceError(tr(lang, "Эта бронь уже обработана", "Bu bron allaqachon ko'rib chiqilgan"))
    await execute("UPDATE bookings SET status = 'rejected' WHERE id = ?", (b["id"],))
    info = f"({escape(b['car_name'])}, {d(b['start_date'])} — {d(b['end_date'])})"
    await send_to_client(b["tg_id"], lambda cl: tr(
        cl, f"😔 К сожалению, бронь #{b['id']} {info} не подтверждена.\n"
            "Выберите другие даты или машину, либо свяжитесь с владельцем.",
        f"😔 Afsuski, #{b['id']} bron {info} tasdiqlanmadi.\n"
        "Boshqa sana yoki mashinani tanlang yoki egasi bilan bog'laning."))
    return tr(lang, "Бронь отклонена", "Bron rad etildi")


async def cancel(booking_id: int, lang: str = "ru") -> str:
    b = await _booking(booking_id, lang)
    if b["status"] not in ("pending", "confirmed"):
        raise ServiceError(tr(lang, "Отменить можно только бронь, по которой машина ещё не выдана",
                              "Faqat mashina hali berilmagan bronni bekor qilish mumkin"))
    await execute("UPDATE bookings SET status = 'cancelled' WHERE id = ?", (b["id"],))
    await send_to_client(b["tg_id"], lambda cl: tr(
        cl, f"🚫 Бронь #{b['id']} ({escape(b['car_name'])}) отменена.",
        f"🚫 #{b['id']} bron ({escape(b['car_name'])}) bekor qilindi."))
    return tr(lang, "Бронь отменена", "Bron bekor qilindi")


async def issue(booking_id: int, lang: str = "ru") -> str:
    b = await _booking(booking_id, lang)
    if b["status"] != "confirmed":
        raise ServiceError(tr(lang, "Выдать можно только подтверждённую бронь", "Faqat tasdiqlangan bron bo'yicha berish mumkin"))
    busy = await fetchone(
        "SELECT id FROM bookings WHERE car_id = ? AND status = 'active' AND id != ?", (b["car_id"], b["id"]))
    if busy:
        raise ServiceError(tr(lang, f"Машина ещё не возвращена по брони #{busy['id']}",
                              f"Mashina #{busy['id']} bron bo'yicha hali qaytarilmagan"))
    await execute("UPDATE bookings SET status = 'active' WHERE id = ?", (b["id"],))
    await execute("UPDATE cars SET status = 'rented' WHERE id = ?", (b["car_id"],))
    await send_to_client(b["tg_id"], lambda cl: tr(
        cl, f"🔑 Машина {escape(b['car_name'])} выдана. Счастливого пути!\nВернуть нужно {d(b['end_date'])}.",
        f"🔑 {escape(b['car_name'])} mashinasi berildi. Oq yo'l!\nQaytarish sanasi: {d(b['end_date'])}."))
    debt = b["total_price"] - b["paid"]
    res = tr(lang, "Машина выдана", "Mashina berildi")
    if debt > 0:
        res += tr(lang, f". Внимание: не оплачено {money(debt, lang)}", f". Diqqat: {money(debt, lang)} to'lanmagan")
    return res


async def return_car(booking_id: int, lang: str = "ru") -> str:
    b = await _booking(booking_id, lang)
    if b["status"] != "active":
        raise ServiceError(tr(lang, "Эта бронь не в аренде", "Bu bron ijarada emas"))
    await execute("UPDATE bookings SET status = 'completed' WHERE id = ?", (b["id"],))
    await execute("UPDATE cars SET status = 'free' WHERE id = ? AND status = 'rented'", (b["car_id"],))
    await send_to_client(b["tg_id"], lambda cl: tr(
        cl, "🏁 Спасибо, что выбрали нас! Будем рады видеть вас снова.",
        "🏁 Bizni tanlaganingiz uchun rahmat! Sizni yana kutib qolamiz."))
    notes = []
    debt = b["total_price"] - b["paid"]
    if debt > 0:
        notes.append(tr(lang, f"не оплачено {money(debt, lang)}", f"{money(debt, lang)} to'lanmagan"))
    if b["deposit_status"] == "held":
        notes.append(tr(lang, f"верните залог {money(b['deposit_held'], lang)}",
                        f"{money(b['deposit_held'], lang)} garovni qaytaring"))
    res = tr(lang, "Машина принята, аренда завершена", "Mashina qabul qilindi, ijara yakunlandi")
    if notes:
        res += tr(lang, ". Внимание: ", ". Diqqat: ") + "; ".join(notes)
    return res


async def add_payment(booking_id: int, kind: str, method: str, amount: int, lang: str = "ru") -> str:
    b = await _booking(booking_id, lang)
    if kind not in ("rent", "deposit_in"):
        raise ServiceError(tr(lang, "Неизвестный вид оплаты", "Noma'lum to'lov turi"))
    if method not in ("cash", "card"):
        raise ServiceError(tr(lang, "Выберите: наличные или карта", "Tanlang: naqd yoki karta"))
    if not amount or amount <= 0 or amount > 10**11:
        raise ServiceError(tr(lang, "Неверная сумма", "Noto'g'ri summa"))
    if b["status"] == "rejected":
        raise ServiceError(tr(lang, "Бронь отклонена", "Bron rad etilgan"))
    await execute(
        "INSERT INTO payments (booking_id, amount, method, kind, created_at) VALUES (?, ?, ?, ?, ?)",
        (b["id"], amount, method, kind, now_str()),
    )
    if kind == "deposit_in":
        await execute("UPDATE bookings SET deposit_status = 'held' WHERE id = ?", (b["id"],))
    return tr(lang, f"Записано: {money(amount, lang)}", f"Yozildi: {money(amount, lang)}")


async def deposit_out(booking_id: int, lang: str = "ru") -> str:
    b = await _booking(booking_id, lang)
    if b["deposit_held"] <= 0:
        raise ServiceError(tr(lang, "Залог по этой брони не числится", "Bu bron bo'yicha garov yo'q"))
    await execute(
        "INSERT INTO payments (booking_id, amount, method, kind, created_at) VALUES (?, ?, 'cash', 'deposit_out', ?)",
        (b["id"], b["deposit_held"], now_str()),
    )
    await execute("UPDATE bookings SET deposit_status = 'returned' WHERE id = ?", (b["id"],))
    return tr(lang, f"Залог {money(b['deposit_held'], lang)} возвращён", f"{money(b['deposit_held'], lang)} garov qaytarildi")


async def extend(booking_id: int, days: int, lang: str = "ru") -> str:
    """Продление по запросу клиента (Шавкат нажал «Продлить»)."""
    from datetime import date, timedelta
    b = await _booking(booking_id, lang)
    if b["status"] != "active":
        raise ServiceError(tr(lang, "Аренда уже не активна", "Ijara endi faol emas"))
    new_end = (date.fromisoformat(b["end_date"]) + timedelta(days=days)).isoformat()
    conflict = await find_conflict(b["car_id"], b["end_date"], new_end, b["id"])
    if conflict:
        raise ServiceError(_busy_msg(conflict, lang))
    car = await fetchone("SELECT * FROM cars WHERE id = ?", (b["car_id"],))
    day_price = car["price_per_day"] or (car["price_per_month"] // 30 if car["price_per_month"] else 0)
    extra = day_price * days
    await execute("UPDATE bookings SET end_date = ?, total_price = total_price + ? WHERE id = ?",
                  (new_end, extra, b["id"]))
    await send_to_client(b["tg_id"], lambda cl: tr(
        cl, f"✅ Аренда продлена до {d(new_end)}.\nДоплата: {money(extra, cl)} — при встрече с владельцем.",
        f"✅ Ijara {d(new_end)} gacha uzaytirildi.\nQo'shimcha to'lov: {money(extra, cl)} — egasi bilan uchrashganda."))
    res = tr(lang, f"Продлено на {days} дн. (+{money(extra, lang)})", f"{days} kunga uzaytirildi (+{money(extra, lang)})")
    if not extra:
        res += tr(lang, ". Цена договорная — укажите сумму кнопкой «💵 Изменить цену»",
                  ". Narx kelishilgan — summani «💵 Narxni o'zgartirish» bilan kiriting")
    return res


async def set_price(booking_id: int, total: int, lang: str = "ru") -> str:
    """Шавкат указывает или меняет сумму брони (договорная цена, скидка)."""
    b = await _booking(booking_id, lang)
    if b["status"] in ("rejected", "cancelled"):
        raise ServiceError(tr(lang, "Бронь закрыта", "Bron yopilgan"))
    if not total or total <= 0 or total > 10**11:
        raise ServiceError(tr(lang, "Неверная сумма", "Noto'g'ri summa"))
    await execute("UPDATE bookings SET total_price = ? WHERE id = ?", (total, b["id"]))
    if b["status"] in ("confirmed", "active") and total != b["total_price"]:
        await send_to_client(b["tg_id"], lambda cl: tr(
            cl, f"💵 Сумма по брони #{b['id']} ({escape(b['car_name'])}): <b>{money(total, cl)}</b>",
            f"💵 #{b['id']} bron ({escape(b['car_name'])}) summasi: <b>{money(total, cl)}</b>"))
    return tr(lang, f"Цена: {money(total, lang)}", f"Narx: {money(total, lang)}")


async def extend_refuse(booking_id: int, lang: str = "ru") -> str:
    b = await _booking(booking_id, lang)
    await send_to_client(b["tg_id"], lambda cl: tr(
        cl, f"😔 Продлить аренду {escape(b['car_name'])} не получится. Пожалуйста, верните машину {d(b['end_date'])}.",
        f"😔 {escape(b['car_name'])} ijarasini uzaytirib bo'lmaydi. Iltimos, mashinani {d(b['end_date'])} qaytaring."))
    return tr(lang, "Клиенту отправлен отказ", "Mijozga rad javobi yuborildi")


async def create_booking(car_id: int, full_name: str, phone: str, start: str, end: str,
                         total: int | None, deposit: int | None, comment: str = "", lang: str = "ru",
                         rate_type: str = "day", months: int = 0) -> int:
    """Бронь, которую Шавкат вносит сам (клиент позвонил или пришёл)."""
    car = await fetchone("SELECT * FROM cars WHERE id = ?", (car_id,))
    if not car:
        raise ServiceError(tr(lang, "Машина не найдена", "Mashina topilmadi"))
    if not full_name.strip() or not phone.strip():
        raise ServiceError(tr(lang, "Укажите имя и телефон клиента", "Mijozning ismi va telefonini kiriting"))
    if rate_type not in ("day", "month", "custom"):
        rate_type = "day"
    if rate_type == "month":
        from datetime import date
        months = max(int(months or 0), 1)
        end = add_months(date.fromisoformat(start), months).isoformat() if start else end
    if not start or not end or end <= start:
        raise ServiceError(tr(lang, "Дата возврата должна быть позже даты получения",
                              "Qaytarish sanasi olish sanasidan keyin bo'lishi kerak"))
    conflict = await find_conflict(car_id, start, end)
    if conflict:
        raise ServiceError(_busy_msg(conflict, lang))
    client = await find_client_by_phone(phone)
    if not client:
        client_id = await execute("INSERT INTO clients (full_name, phone, created_at) VALUES (?, ?, ?)",
                                  (full_name.strip()[:100], phone.strip()[:30], now_str()))
    else:
        client_id = client["id"]
        if client["blacklisted"]:
            raise ServiceError(tr(lang, "Этот клиент в чёрном списке", "Bu mijoz qora ro'yxatda"))
    if total is None:
        if rate_type == "month":
            total = car["price_per_month"] * months
        elif rate_type == "day":
            total = car["price_per_day"] * rent_days(start, end)
        else:
            total = 0
    if not total:
        raise ServiceError(tr(lang, "Укажите сумму", "Summani kiriting"))
    if deposit is None:
        deposit = car["deposit"]
    return await execute(
        "INSERT INTO bookings (car_id, client_id, start_date, end_date, total_price, deposit, "
        "status, comment, rate_type, months, created_at) VALUES (?, ?, ?, ?, ?, ?, 'confirmed', ?, ?, ?, ?)",
        (car_id, client_id, start, end, total, deposit, comment.strip()[:300] or None, rate_type,
         months if rate_type == "month" else 0, now_str()),
    )


# ---------- Статус машины: меняется только через действия ----------
# free   → rented : только выдачей машины по брони (issue)
# rented → free   : только возвратом машины (return_car)
# free   → repair : вручную («Отправить в ремонт»)
# repair → free   : вручную («Ремонт окончен»)
# repair → rented : выдачей машины по брони
async def car_status_actions(car: dict) -> list[str]:
    """Какие ручные действия со статусом доступны: repair / free / fix."""
    if car["status"] == "free":
        return ["repair"]
    if car["status"] == "repair":
        return ["free"]
    # «В аренде», но активной брони нет (старые данные) — разрешаем исправить
    active = await fetchone("SELECT id FROM bookings WHERE car_id = ? AND status = 'active'", (car["id"],))
    return [] if active else ["fix"]


async def set_car_status(car_id: int, target: str, lang: str = "ru") -> str:
    car = await fetchone("SELECT * FROM cars WHERE id = ?", (car_id,))
    if not car:
        raise ServiceError(tr(lang, "Машина не найдена", "Mashina topilmadi"))
    if target == "rented":
        raise ServiceError(tr(lang, "«В аренде» ставится само, когда вы выдаёте машину по брони.",
                              "«Ijarada» holati bron bo'yicha mashina berilganda o'zi qo'yiladi."))
    allowed = await car_status_actions(car)
    if car["status"] == "rented" and "fix" not in allowed:
        raise ServiceError(tr(lang, "Машина в аренде. Статус сменится сам, когда вы отметите возврат машины в брони.",
                              "Mashina ijarada. Bronda mashina qaytarilganini belgilaganingizda holat o'zi o'zgaradi."))
    if target == "repair" and "repair" in allowed:
        await execute("UPDATE cars SET status = 'repair' WHERE id = ?", (car_id,))
        return tr(lang, "🔧 Машина отправлена в ремонт", "🔧 Mashina ta'mirga yuborildi")
    if target == "free" and ("free" in allowed or "fix" in allowed):
        await execute("UPDATE cars SET status = 'free' WHERE id = ?", (car_id,))
        return tr(lang, "🟢 Машина свободна", "🟢 Mashina bo'sh")
    raise ServiceError(tr(lang, "Так изменить статус нельзя", "Holatni bunday o'zgartirib bo'lmaydi"))
