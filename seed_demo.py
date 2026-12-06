"""Тестовые данные, чтобы попробовать бота до запуска клиентского бота.
Запуск: python seed_demo.py   (удалите autopark.db, чтобы начать с чистой базы)
"""
import asyncio
from datetime import timedelta

from db import execute, fetchone, init_db
from utils import now_str, today


async def main():
    await init_db()
    if (await fetchone("SELECT COUNT(*) AS n FROM cars"))["n"]:
        print("В базе уже есть данные — пропускаю.")
        return

    t = today()
    day = lambda n: (t + timedelta(days=n)).isoformat()  # noqa: E731
    now = now_str()

    cars = [
        ("Chevrolet Cobalt белый", "01 A 123 BC", 350_000, 1_000_000, "free", day(5), day(120), day(40)),
        ("Chevrolet Gentra серая", "01 B 456 CD", 400_000, 1_500_000, "rented", day(200), day(3), day(60)),
        ("Chevrolet Malibu 2 чёрный", "01 C 789 DE", 800_000, 3_000_000, "rented", day(150), day(90), day(-2)),
        ("Kia K5 белая", "01 D 321 EF", 900_000, 3_000_000, "free", day(300), day(250), day(100)),
    ]
    car_ids = []
    for c in cars:
        car_ids.append(await execute(
            "INSERT INTO cars (name, plate, price_per_day, deposit, status, insurance_until, "
            "inspection_until, service_until, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (*c, now),
        ))

    extras = [
        ("auto", "2022 год, кондиционер, расход 7 л/100 км, 5 мест"),
        ("manual", "2021 год, кондиционер, экономичная, 5 мест"),
        ("auto", "2023 год, кожаный салон, камера заднего вида"),
        ("auto", "2024 год, бизнес-класс, полный пакет опций"),
    ]
    for car_id, (trans, desc) in zip(car_ids, extras):
        await execute("UPDATE cars SET transmission = ?, description = ? WHERE id = ?", (trans, desc, car_id))

    clients = [
        (None, "Алишер Каримов", "+998 90 123 45 67"),
        (None, "Дильноза Юсупова", "+998 93 765 43 21"),
        (None, "Бобур Рахимов", "+998 97 111 22 33"),
        (None, "Сардор Ахмедов", "+998 99 444 55 66"),
    ]
    cl_ids = []
    for c in clients:
        cl_ids.append(await execute(
            "INSERT INTO clients (tg_id, full_name, phone, created_at) VALUES (?, ?, ?, ?)", (*c, now)
        ))

    async def booking(car, client, start, end, status, price, deposit, dep_status="none"):
        days = max(end - start, 1)
        return await execute(
            "INSERT INTO bookings (car_id, client_id, start_date, end_date, total_price, deposit, "
            "deposit_status, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (car_ids[car], cl_ids[client], day(start), day(end), price * days, deposit,
             dep_status, status, now),
        )

    async def pay(bid, amount, method, kind="rent"):
        await execute(
            "INSERT INTO payments (booking_id, amount, method, kind, created_at) VALUES (?, ?, ?, ?, ?)",
            (bid, amount, method, kind, now),
        )

    # Новая бронь — ждёт ответа
    await booking(3, 0, 1, 4, "pending", 900_000, 3_000_000)
    # Подтверждена, выдача сегодня
    await booking(0, 1, 0, 3, "confirmed", 350_000, 1_000_000)
    # В аренде, возврат сегодня, оплачена частично, залог принят
    b = await booking(1, 2, -3, 0, "active", 400_000, 1_500_000, "held")
    await pay(b, 800_000, "cash")
    await pay(b, 1_500_000, "cash", "deposit_in")
    # Просрочка: должен был вернуть 2 дня назад
    b = await booking(2, 3, -5, -2, "active", 800_000, 3_000_000, "held")
    await pay(b, 2_400_000, "card")
    await pay(b, 3_000_000, "cash", "deposit_in")

    print("✅ Тестовые данные добавлены: 4 машины, 4 клиента, 4 брони.")


if __name__ == "__main__":
    asyncio.run(main())
