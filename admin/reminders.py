"""Утренняя сводка и вечерняя проверка просрочек."""
import asyncio
import logging
from contextlib import suppress
from datetime import date, datetime
from html import escape

from aiogram import Bot

from config import ADMIN_IDS, OVERDUE_HOUR, REMINDER_HOUR, TZ
from db import debtors, fetchall, fetchone, find_bookings
from utils import doc_warnings, money, short_name, today


def _line(b: dict) -> str:
    return (f"  • #{b['id']} {escape(b['car_name'])} — {escape(short_name(b['full_name']))}, "
            f"{escape(b['phone'] or '—')}")


async def build_digest() -> str:
    ts = today().isoformat()
    pickups = await find_bookings("b.status = 'confirmed' AND b.start_date = ?", (ts,))
    returns = await find_bookings("b.status = 'active' AND b.end_date = ?", (ts,))
    overdue = await find_bookings("b.status = 'active' AND b.end_date < ?", (ts,), order="b.end_date")
    pending = await fetchone("SELECT COUNT(*) AS n FROM bookings WHERE status = 'pending'")
    debt_rows = await debtors()
    fleet = {r["status"]: r["n"] for r in await fetchall("SELECT status, COUNT(*) AS n FROM cars GROUP BY status")}

    lines = [f"☀️ <b>Сводка на {today().strftime('%d.%m.%Y')}</b>", ""]
    lines.append(f"🟢 Свободно: {fleet.get('free', 0)}   🔵 В аренде: {fleet.get('rented', 0)}   "
                 f"🔧 Ремонт: {fleet.get('repair', 0)}")

    lines.append(f"\n⬆️ <b>Выдать сегодня: {len(pickups)}</b>")
    lines += [_line(b) for b in pickups]
    lines.append(f"\n⬇️ <b>Принять сегодня: {len(returns)}</b>")
    lines += [_line(b) for b in returns]

    if overdue:
        lines.append(f"\n⏰ <b>Просрочки: {len(overdue)}</b>")
        for b in overdue:
            late = (today() - date.fromisoformat(b["end_date"])).days
            lines.append(_line(b) + f" — {late} дн.")
    if pending["n"]:
        lines.append(f"\n🆕 Брони без ответа: <b>{pending['n']}</b>")
    if debt_rows:
        total = sum(b["total_price"] - b["paid"] for b in debt_rows)
        lines.append(f"❗ Должники: {len(debt_rows)} на сумму <b>{money(total)}</b>")

    doc_lines = []
    for car in await fetchall("SELECT * FROM cars ORDER BY name"):
        for w in doc_warnings(car):
            doc_lines.append(f"  • {escape(car['name'])} ({escape(car['plate'])}): {w}")
    if doc_lines:
        lines.append("\n📑 <b>Документы и ТО</b>")
        lines += doc_lines

    return "\n".join(lines)


async def build_overdue() -> str | None:
    ts = today().isoformat()
    overdue = await find_bookings("b.status = 'active' AND b.end_date < ?", (ts,), order="b.end_date")
    not_returned = await find_bookings("b.status = 'active' AND b.end_date = ?", (ts,))
    if not overdue and not not_returned:
        return None
    lines = ["🌙 <b>Вечерняя проверка</b>"]
    if not_returned:
        lines.append(f"\nСегодня должны были вернуть, но не отмечено: {len(not_returned)}")
        lines += [_line(b) for b in not_returned]
    if overdue:
        lines.append(f"\n⏰ Просрочки: {len(overdue)}")
        lines += [_line(b) for b in overdue]
    return "\n".join(lines)


async def _send_all(bot: Bot, text: str):
    for admin_id in ADMIN_IDS:
        with suppress(Exception):
            await bot.send_message(admin_id, text)


async def scheduler(bot: Bot):
    sent: set[tuple] = set()
    while True:
        try:
            now = datetime.now(TZ)
            key_day = now.date()
            if now.hour == REMINDER_HOUR and (key_day, "digest") not in sent:
                sent.add((key_day, "digest"))
                await _send_all(bot, await build_digest())
            if now.hour == OVERDUE_HOUR and (key_day, "overdue") not in sent:
                sent.add((key_day, "overdue"))
                text = await build_overdue()
                if text:
                    await _send_all(bot, text)
            sent = {k for k in sent if k[0] == key_day}
        except Exception:
            logging.exception("Ошибка в планировщике напоминаний")
        await asyncio.sleep(60)
