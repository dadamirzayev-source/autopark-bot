"""Инлайн-календарь и расчёт занятых дней машины."""
import calendar
from datetime import date, timedelta
from typing import Callable

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from config import MAX_DAYS_AHEAD, MAX_RENT_DAYS
from db import fetchall
from utils import today

from .keyboards import CANCEL, CalCB

MONTHS = {
    "ru": ["Январь", "Февраль", "Март", "Апрель", "Май", "Июнь", "Июль",
           "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь"],
    "uz": ["Yanvar", "Fevral", "Mart", "Aprel", "May", "Iyun", "Iyul",
           "Avgust", "Sentabr", "Oktabr", "Noyabr", "Dekabr"],
}
WEEKDAYS = {
    "ru": ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"],
    "uz": ["Du", "Se", "Ch", "Pa", "Ju", "Sh", "Ya"],
}

Range = tuple[date, date]  # [начало, конец) — ночи аренды


async def busy_ranges(car_id: int, exclude_id: int = 0) -> list[Range]:
    """Занятые периоды машины. Если машину не вернули вовремя — занята минимум до завтра."""
    rows = await fetchall(
        """SELECT start_date, end_date, status FROM bookings
           WHERE car_id = ? AND id != ? AND status IN ('confirmed', 'active')""",
        (car_id, exclude_id),
    )
    t = today()
    out = []
    for r in rows:
        start, end = date.fromisoformat(r["start_date"]), date.fromisoformat(r["end_date"])
        if r["status"] == "active":
            end = max(end, t + timedelta(days=1))
        out.append((start, end))
    return out


def is_busy(day: date, ranges: list[Range]) -> bool:
    return any(s <= day < e for s, e in ranges)


def overlaps(start: date, end: date, ranges: list[Range]) -> bool:
    return any(s < end and e > start for s, e in ranges)


def can_start(day: date, ranges: list[Range]) -> bool:
    t = today()
    return t <= day <= t + timedelta(days=MAX_DAYS_AHEAD) and not is_busy(day, ranges)


def latest_end(start: date, ranges: list[Range]) -> date:
    """Последний возможный день возврата для аренды, начатой в start."""
    limit = start + timedelta(days=MAX_RENT_DAYS)
    next_starts = [s for s, _ in ranges if s > start]
    if next_starts:
        limit = min(limit, min(next_starts))
    return limit


def build_calendar(year: int, month: int, allowed: Callable[[date], bool],
                   busy: Callable[[date], bool], marked: date | None = None,
                   lang: str = "ru") -> InlineKeyboardMarkup:
    lang = lang if lang in MONTHS else "ru"
    t = today()
    first_month = (t.year, t.month)
    last = t + timedelta(days=MAX_DAYS_AHEAD + MAX_RENT_DAYS)
    last_month = (last.year, last.month)

    prev_y, prev_m = (year, month - 1) if month > 1 else (year - 1, 12)
    next_y, next_m = (year, month + 1) if month < 12 else (year + 1, 1)
    noop = CalCB(action="noop").pack()

    rows = [[
        InlineKeyboardButton(
            text="◀️" if (year, month) > first_month else " ",
            callback_data=CalCB(action="nav", value=f"{prev_y}-{prev_m}").pack()
            if (year, month) > first_month else noop,
        ),
        InlineKeyboardButton(text=f"{MONTHS[lang][month - 1]} {year}", callback_data=noop),
        InlineKeyboardButton(
            text="▶️" if (year, month) < last_month else " ",
            callback_data=CalCB(action="nav", value=f"{next_y}-{next_m}").pack()
            if (year, month) < last_month else noop,
        ),
    ]]
    rows.append([InlineKeyboardButton(text=w, callback_data=noop) for w in WEEKDAYS[lang]])

    for week in calendar.monthcalendar(year, month):
        row = []
        for day_num in week:
            if day_num == 0:
                row.append(InlineKeyboardButton(text=" ", callback_data=noop))
                continue
            day = date(year, month, day_num)
            if marked and day == marked:
                row.append(InlineKeyboardButton(text=f"✅{day_num}", callback_data=noop))
            elif allowed(day):
                row.append(InlineKeyboardButton(
                    text=str(day_num), callback_data=CalCB(action="day", value=day.isoformat()).pack()))
            elif day >= t and busy(day):
                row.append(InlineKeyboardButton(text="❌", callback_data=noop))
            else:
                row.append(InlineKeyboardButton(text="·", callback_data=noop))
        rows.append(row)

    rows.append([InlineKeyboardButton(text="✖️ Bekor qilish" if lang == "uz" else "✖️ Отмена",
                                      callback_data=CANCEL)])
    return InlineKeyboardMarkup(inline_keyboard=rows)
