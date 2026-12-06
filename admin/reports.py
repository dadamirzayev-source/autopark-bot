from datetime import timedelta
from html import escape

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from db import debtors, fetchall, fetchone
from utils import d, money, today

from .keyboards import BTN_REPORTS, BTN_TODAY, ReportCB
from .reminders import build_digest

router = Router()


@router.message(F.text == BTN_TODAY)
async def today_digest(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(await build_digest())


@router.message(F.text == BTN_REPORTS)
async def reports_menu(message: Message, state: FSMContext):
    await state.clear()
    kb = InlineKeyboardBuilder()
    kb.button(text="Сегодня", callback_data=ReportCB(period="today"))
    kb.button(text="7 дней", callback_data=ReportCB(period="week"))
    kb.button(text="Этот месяц", callback_data=ReportCB(period="month"))
    kb.button(text="Прошлый месяц", callback_data=ReportCB(period="prev_month"))
    kb.adjust(2)
    await message.answer("<b>📊 Отчёт</b>\nЗа какой период?", reply_markup=kb.as_markup())


def period_range(p: str):
    t = today()
    if p == "today":
        return t, t, "Сегодня"
    if p == "week":
        return t - timedelta(days=6), t, "За 7 дней"
    if p == "month":
        return t.replace(day=1), t, "С начала месяца"
    first = t.replace(day=1)
    last = first - timedelta(days=1)
    return last.replace(day=1), last, "Прошлый месяц"


@router.callback_query(ReportCB.filter())
async def report(call: CallbackQuery, callback_data: ReportCB):
    start, end, title = period_range(callback_data.period)
    pr = (start.isoformat(), end.isoformat())

    inc = await fetchone(
        """SELECT COALESCE(SUM(amount), 0) AS total,
                  COALESCE(SUM(CASE WHEN method = 'cash' THEN amount END), 0) AS cash,
                  COALESCE(SUM(CASE WHEN method = 'card' THEN amount END), 0) AS card,
                  COUNT(*) AS n
           FROM payments WHERE kind = 'rent' AND substr(created_at, 1, 10) BETWEEN ? AND ?""",
        pr,
    )
    bk = await fetchone(
        """SELECT COUNT(*) AS n FROM bookings
           WHERE status NOT IN ('rejected', 'cancelled') AND substr(created_at, 1, 10) BETWEEN ? AND ?""",
        pr,
    )
    rejected = await fetchone(
        """SELECT COUNT(*) AS n FROM bookings
           WHERE status IN ('rejected', 'cancelled') AND substr(created_at, 1, 10) BETWEEN ? AND ?""",
        pr,
    )
    top = await fetchall(
        """SELECT c.name, c.plate, SUM(p.amount) AS total
           FROM payments p JOIN bookings b ON b.id = p.booking_id JOIN cars c ON c.id = b.car_id
           WHERE p.kind = 'rent' AND substr(p.created_at, 1, 10) BETWEEN ? AND ?
           GROUP BY c.id ORDER BY total DESC LIMIT 5""",
        pr,
    )
    held = await fetchone(
        """SELECT COALESCE(SUM(CASE WHEN kind = 'deposit_in' THEN amount
                                    WHEN kind = 'deposit_out' THEN -amount ELSE 0 END), 0) AS total
           FROM payments"""
    )
    debt_rows = await debtors()
    debt_total = sum(b["total_price"] - b["paid"] for b in debt_rows)

    period = d(pr[0]) if pr[0] == pr[1] else f"{d(pr[0])} — {d(pr[1])}"
    lines = [
        f"<b>📊 {title}</b> ({period})",
        "",
        f"💵 Доход от аренды: <b>{money(inc['total'])}</b>",
        f"   наличные: {money(inc['cash'])}",
        f"   карта: {money(inc['card'])}",
        f"   платежей: {inc['n']}",
        "",
        f"📋 Новых броней: {bk['n']} (отклонено/отменено: {rejected['n']})",
    ]
    if top:
        lines.append("\n🏆 <b>Машины по доходу:</b>")
        for i, row in enumerate(top, 1):
            lines.append(f"{i}. {escape(row['name'])} ({escape(row['plate'])}) — {money(row['total'])}")
    lines += [
        "",
        "<b>Сейчас:</b>",
        f"🔒 Залогов на руках: {money(held['total'])}",
        f"❗ Долги клиентов: {money(debt_total)}",
        "",
        "<i>Расходы (бензин, ремонт, мойка) появятся в приложении APK.</i>",
    ]
    await call.message.answer("\n".join(lines))
    await call.answer()
