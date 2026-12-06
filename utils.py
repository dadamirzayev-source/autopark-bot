import re
from datetime import date, datetime, timedelta
from html import escape

from config import DOCS_WARN_DAYS, TZ

CAR_STATUS = {
    "free": "🟢 Свободна",
    "rented": "🔵 В аренде",
    "repair": "🔧 В ремонте",
}

BOOKING_STATUS = {
    "pending": "🆕 Ждёт ответа",
    "confirmed": "✅ Подтверждена",
    "active": "🔑 В аренде",
    "completed": "🏁 Завершена",
    "rejected": "❌ Отклонена",
    "cancelled": "🚫 Отменена",
}

DEPOSIT_STATUS = {
    "none": "не внесён",
    "held": "у владельца",
    "returned": "возвращён",
}

METHOD = {"cash": "наличные", "card": "карта"}

TRANSMISSION = {"auto": "автомат", "manual": "механика"}

DOC_FIELDS = {
    "insurance_until": "Страховка",
    "inspection_until": "Техосмотр",
    "service_until": "ТО / масло",
}


def today() -> date:
    return datetime.now(TZ).date()


def now_str() -> str:
    return datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S")


def money(n) -> str:
    return f"{int(n or 0):,}".replace(",", " ") + " сум"


def d(iso: str | None) -> str:
    if not iso:
        return "—"
    return date.fromisoformat(iso[:10]).strftime("%d.%m.%Y")


def dm(iso: str) -> str:
    return date.fromisoformat(iso[:10]).strftime("%d.%m")


def parse_date(text: str) -> str | None:
    """'15.01.2027' -> '2027-01-15'"""
    try:
        return datetime.strptime(text.strip(), "%d.%m.%Y").date().isoformat()
    except ValueError:
        return None


def parse_amount(text: str) -> int | None:
    digits = re.sub(r"\D", "", text or "")
    if not digits or len(digits) > 12:
        return None
    return int(digits)


def rent_days(start: str, end: str) -> int:
    return max((date.fromisoformat(end) - date.fromisoformat(start)).days, 1)


def short_name(full: str) -> str:
    return " ".join((full or "Клиент").split()[:2])


def cut(text: str, n: int = 60) -> str:
    return text if len(text) <= n else text[: n - 1] + "…"


def doc_warnings(car: dict) -> list[str]:
    """Список предупреждений по документам машины (истекает / истёк)."""
    out = []
    t = today()
    for field, label in DOC_FIELDS.items():
        value = car.get(field)
        if not value:
            continue
        left = (date.fromisoformat(value) - t).days
        if left < 0:
            out.append(f"⛔ {label}: срок истёк {d(value)}")
        elif left <= DOCS_WARN_DAYS:
            out.append(f"⚠️ {label}: осталось {left} дн. (до {d(value)})")
    return out


def booking_card(b: dict) -> str:
    debt = b["total_price"] - b["paid"]
    lines = [
        f"<b>Бронь #{b['id']}</b> — {BOOKING_STATUS.get(b['status'], b['status'])}",
        "",
        f"🚗 {escape(b['car_name'])} ({escape(b['plate'])})",
        f"👤 {escape(b['full_name'] or '—')}"
        + ("  ⛔ <b>ЧЁРНЫЙ СПИСОК</b>" if b["blacklisted"] else ""),
        f"📞 {escape(b['phone'] or '—')}",
        f"📅 {d(b['start_date'])} — {d(b['end_date'])} "
        f"({rent_days(b['start_date'], b['end_date'])} сут.)",
        "",
        f"💵 Сумма: {money(b['total_price'])}",
        f"✅ Оплачено: {money(b['paid'])}",
    ]
    if debt > 0:
        if b["status"] in ("active", "completed"):
            lines.append(f"❗ Долг: <b>{money(debt)}</b>")
        elif b["status"] in ("pending", "confirmed"):
            lines.append(f"💳 К оплате при выдаче: {money(debt)}")
    if b["deposit"]:
        status = DEPOSIT_STATUS.get(b["deposit_status"], b["deposit_status"])
        lines.append(f"🔒 Залог: {money(b['deposit'])} — {status}")
    if b["status"] == "active" and b["end_date"] < today().isoformat():
        late = (today() - date.fromisoformat(b["end_date"])).days
        lines.append(f"\n⏰ <b>Просрочка {late} дн.!</b>")
    if b.get("comment"):
        lines.append(f"\n💬 {escape(b['comment'])}")
    return "\n".join(lines)


def tomorrow() -> date:
    return today() + timedelta(days=1)
