"""Утренняя сводка и вечерняя проверка просрочек — каждому админу на его языке."""
import asyncio
import logging
from contextlib import suppress
from datetime import date, datetime
from html import escape

from aiogram import Bot

from config import ADMIN_IDS, OVERDUE_HOUR, REMINDER_HOUR, TZ
from db import debtors, fetchall, fetchone, find_bookings
from i18n import lang_of, tr
from utils import CAR_STATUS, doc_warnings, lbl, money, short_name, today


def _line(b: dict) -> str:
    return (f"  • #{b['id']} {escape(b['car_name'])} — {escape(short_name(b['full_name']))}, "
            f"{escape(b['phone'] or '—')}")


async def build_digest(lang: str = "ru") -> str:
    ts = today().isoformat()
    pickups = await find_bookings("b.status = 'confirmed' AND b.start_date = ?", (ts,))
    returns = await find_bookings("b.status = 'active' AND b.end_date = ?", (ts,))
    overdue = await find_bookings("b.status = 'active' AND b.end_date < ?", (ts,), order="b.end_date")
    pending = await fetchone("SELECT COUNT(*) AS n FROM bookings WHERE status = 'pending'")
    debt_rows = await debtors()
    fleet = {r["status"]: r["n"] for r in await fetchall("SELECT status, COUNT(*) AS n FROM cars GROUP BY status")}
    day_word = tr(lang, "дн.", "kun")

    lines = [tr(lang, f"☀️ <b>Сводка на {today().strftime('%d.%m.%Y')}</b>",
                f"☀️ <b>{today().strftime('%d.%m.%Y')} uchun xulosa</b>"), ""]
    lines.append("   ".join(f"{lbl(CAR_STATUS, s, lang)}: {fleet.get(s, 0)}" for s in CAR_STATUS))

    lines.append(tr(lang, f"\n⬆️ <b>Выдать сегодня: {len(pickups)}</b>", f"\n⬆️ <b>Bugun berish: {len(pickups)}</b>"))
    lines += [_line(b) for b in pickups]
    lines.append(tr(lang, f"\n⬇️ <b>Принять сегодня: {len(returns)}</b>", f"\n⬇️ <b>Bugun qabul qilish: {len(returns)}</b>"))
    lines += [_line(b) for b in returns]

    if overdue:
        lines.append(tr(lang, f"\n⏰ <b>Просрочки: {len(overdue)}</b>", f"\n⏰ <b>Kechikkanlar: {len(overdue)}</b>"))
        for b in overdue:
            late = (today() - date.fromisoformat(b["end_date"])).days
            lines.append(_line(b) + f" — {late} {day_word}")
    if pending["n"]:
        lines.append(tr(lang, f"\n🆕 Брони без ответа: <b>{pending['n']}</b>",
                        f"\n🆕 Javob berilmagan bronlar: <b>{pending['n']}</b>"))
    if debt_rows:
        total = sum(b["total_price"] - b["paid"] for b in debt_rows)
        lines.append(tr(lang, f"❗ Должники: {len(debt_rows)} на сумму <b>{money(total, lang)}</b>",
                        f"❗ Qarzdorlar: {len(debt_rows)}, jami <b>{money(total, lang)}</b>"))

    doc_lines = []
    for car in await fetchall("SELECT * FROM cars WHERE status != 'archived' ORDER BY name"):
        for w in doc_warnings(car, lang):
            doc_lines.append(f"  • {escape(car['name'])} ({escape(car['plate'])}): {w}")
    if doc_lines:
        lines.append(tr(lang, "\n📑 <b>Документы и ТО</b>", "\n📑 <b>Hujjatlar va texxizmat</b>"))
        lines += doc_lines

    return "\n".join(lines)


async def build_overdue(lang: str = "ru") -> str | None:
    ts = today().isoformat()
    overdue = await find_bookings("b.status = 'active' AND b.end_date < ?", (ts,), order="b.end_date")
    not_returned = await find_bookings("b.status = 'active' AND b.end_date = ?", (ts,))
    if not overdue and not not_returned:
        return None
    lines = [tr(lang, "🌙 <b>Вечерняя проверка</b>", "🌙 <b>Kechki tekshiruv</b>")]
    if not_returned:
        lines.append(tr(lang, f"\nСегодня должны были вернуть, но не отмечено: {len(not_returned)}",
                        f"\nBugun qaytarilishi kerak edi, lekin belgilanmagan: {len(not_returned)}"))
        lines += [_line(b) for b in not_returned]
    if overdue:
        lines.append(tr(lang, f"\n⏰ Просрочки: {len(overdue)}", f"\n⏰ Kechikkanlar: {len(overdue)}"))
        lines += [_line(b) for b in overdue]
    return "\n".join(lines)


async def scheduler(bot: Bot):
    sent: set[tuple] = set()
    while True:
        try:
            now = datetime.now(TZ)
            key_day = now.date()
            for kind, hour in (("digest", REMINDER_HOUR), ("overdue", OVERDUE_HOUR)):
                if now.hour == hour and (key_day, kind) not in sent:
                    sent.add((key_day, kind))
                    for admin_id in ADMIN_IDS:
                        lang = await lang_of(admin_id)
                        text = await build_digest(lang) if kind == "digest" else await build_overdue(lang)
                        if text:
                            with suppress(Exception):
                                await bot.send_message(admin_id, text)
            sent = {k for k in sent if k[0] == key_day}
        except Exception:
            logging.exception("Ошибка в планировщике напоминаний")
        await asyncio.sleep(60)
