from datetime import timedelta
from html import escape

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from db import debtors, fetchall, fetchone
from i18n import both, tr
from utils import d, money, today

from .keyboards import BTN_REPORTS, BTN_TODAY, ReportCB
from .reminders import build_digest

router = Router()


@router.message(F.text.in_(both(BTN_TODAY)))
async def today_digest(message: Message, state: FSMContext, lang: str):
    await state.clear()
    await message.answer(await build_digest(lang))


@router.message(F.text.in_(both(BTN_REPORTS)))
async def reports_menu(message: Message, state: FSMContext, lang: str):
    await state.clear()
    kb = InlineKeyboardBuilder()
    kb.button(text=tr(lang, "Сегодня", "Bugun"), callback_data=ReportCB(period="today"))
    kb.button(text=tr(lang, "7 дней", "7 kun"), callback_data=ReportCB(period="week"))
    kb.button(text=tr(lang, "Этот месяц", "Shu oy"), callback_data=ReportCB(period="month"))
    kb.button(text=tr(lang, "Прошлый месяц", "O'tgan oy"), callback_data=ReportCB(period="prev_month"))
    kb.adjust(2)
    await message.answer(tr(lang, "<b>📊 Отчёт</b>\nЗа какой период?", "<b>📊 Hisobot</b>\nQaysi davr uchun?"),
                         reply_markup=kb.as_markup())


def period_range(p: str, lang: str):
    t = today()
    if p == "today":
        return t, t, tr(lang, "Сегодня", "Bugun")
    if p == "week":
        return t - timedelta(days=6), t, tr(lang, "За 7 дней", "7 kun ichida")
    if p == "month":
        return t.replace(day=1), t, tr(lang, "С начала месяца", "Oy boshidan")
    first = t.replace(day=1)
    last = first - timedelta(days=1)
    return last.replace(day=1), last, tr(lang, "Прошлый месяц", "O'tgan oy")


@router.callback_query(ReportCB.filter())
async def report(call: CallbackQuery, callback_data: ReportCB, lang: str):
    start, end, title = period_range(callback_data.period, lang)
    pr = (start.isoformat(), end.isoformat())

    inc = await fetchone(
        """SELECT COALESCE(SUM(amount), 0) AS total,
                  COALESCE(SUM(CASE WHEN method = 'cash' THEN amount END), 0) AS cash,
                  COALESCE(SUM(CASE WHEN method = 'card' THEN amount END), 0) AS card,
                  COUNT(*) AS n
           FROM payments WHERE kind = 'rent' AND substr(created_at, 1, 10) BETWEEN ? AND ?""", pr)
    exp = await fetchone("SELECT COALESCE(SUM(amount), 0) AS total FROM expenses WHERE date BETWEEN ? AND ?", pr)
    bk = await fetchone(
        """SELECT COUNT(*) AS n FROM bookings
           WHERE status NOT IN ('rejected', 'cancelled') AND substr(created_at, 1, 10) BETWEEN ? AND ?""", pr)
    rejected = await fetchone(
        """SELECT COUNT(*) AS n FROM bookings
           WHERE status IN ('rejected', 'cancelled') AND substr(created_at, 1, 10) BETWEEN ? AND ?""", pr)
    top = await fetchall(
        """SELECT c.name, c.plate, SUM(p.amount) AS total
           FROM payments p JOIN bookings b ON b.id = p.booking_id JOIN cars c ON c.id = b.car_id
           WHERE p.kind = 'rent' AND substr(p.created_at, 1, 10) BETWEEN ? AND ?
           GROUP BY c.id ORDER BY total DESC LIMIT 5""", pr)
    held = await fetchone(
        """SELECT COALESCE(SUM(CASE WHEN kind = 'deposit_in' THEN amount
                                    WHEN kind = 'deposit_out' THEN -amount ELSE 0 END), 0) AS total
           FROM payments""")
    debt_rows = await debtors()
    debt_total = sum(b["total_price"] - b["paid"] for b in debt_rows)
    profit = inc["total"] - exp["total"]

    period = d(pr[0]) if pr[0] == pr[1] else f"{d(pr[0])} — {d(pr[1])}"
    pays_l = tr(lang, "платежей", "to'lovlar")
    held_l = tr(lang, "Залогов на руках", "Qo'ldagi garovlar")
    lines = [
        f"<b>📊 {title}</b> ({period})",
        "",
        f"💵 {tr(lang, 'Доход от аренды', 'Ijaradan daromad')}: <b>{money(inc['total'], lang)}</b>",
        f"   {tr(lang, 'наличные', 'naqd')}: {money(inc['cash'], lang)}",
        f"   {tr(lang, 'карта', 'karta')}: {money(inc['card'], lang)}",
        f"   {pays_l}: {inc['n']}",
        f"🧾 {tr(lang, 'Расходы', 'Xarajatlar')}: {money(exp['total'], lang)}",
        f"📈 {tr(lang, 'Прибыль', 'Foyda')}: <b>{money(profit, lang)}</b>",
        "",
        tr(lang, f"📋 Новых броней: {bk['n']} (отклонено/отменено: {rejected['n']})",
           f"📋 Yangi bronlar: {bk['n']} (rad etilgan/bekor qilingan: {rejected['n']})"),
    ]
    if top:
        lines.append(tr(lang, "\n🏆 <b>Машины по доходу:</b>", "\n🏆 <b>Daromad bo'yicha mashinalar:</b>"))
        for i, row in enumerate(top, 1):
            lines.append(f"{i}. {escape(row['name'])} ({escape(row['plate'])}) — {money(row['total'], lang)}")
    lines += [
        "",
        tr(lang, "<b>Сейчас:</b>", "<b>Hozir:</b>"),
        f"🔒 {held_l}: {money(held['total'], lang)}",
        f"❗ {tr(lang, 'Долги клиентов', 'Mijozlar qarzi')}: {money(debt_total, lang)}",
        "",
        tr(lang, "<i>Расходы записываются в приложении (📱 Приложение).</i>",
           "<i>Xarajatlar ilovada yoziladi (📱 Ilova).</i>"),
    ]
    await call.message.answer("\n".join(lines))
    await call.answer()
