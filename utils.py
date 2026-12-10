import re
from datetime import date, datetime, timedelta
from html import escape

from config import DOCS_WARN_DAYS, TZ

# Подписи на двух языках: код -> {"ru": ..., "uz": ...}
CAR_STATUS = {
    "free": {"ru": "🟢 Свободна", "uz": "🟢 Bo'sh"},
    "rented": {"ru": "🔵 В аренде", "uz": "🔵 Ijarada"},
    "repair": {"ru": "🔧 В ремонте", "uz": "🔧 Ta'mirda"},
}

BOOKING_STATUS = {
    "pending": {"ru": "🆕 Ждёт ответа", "uz": "🆕 Javob kutilmoqda"},
    "confirmed": {"ru": "✅ Подтверждена", "uz": "✅ Tasdiqlangan"},
    "active": {"ru": "🔑 В аренде", "uz": "🔑 Ijarada"},
    "completed": {"ru": "🏁 Завершена", "uz": "🏁 Yakunlangan"},
    "rejected": {"ru": "❌ Отклонена", "uz": "❌ Rad etilgan"},
    "cancelled": {"ru": "🚫 Отменена", "uz": "🚫 Bekor qilingan"},
}

DEPOSIT_STATUS = {
    "none": {"ru": "не внесён", "uz": "berilmagan"},
    "held": {"ru": "у владельца", "uz": "egasida"},
    "returned": {"ru": "возвращён", "uz": "qaytarilgan"},
}

METHOD = {"cash": {"ru": "наличные", "uz": "naqd"}, "card": {"ru": "карта", "uz": "karta"}}

TRANSMISSION = {"auto": {"ru": "автомат", "uz": "avtomat"}, "manual": {"ru": "механика", "uz": "mexanika"}}

# Цвет машины: подпись и цвет для картинки-иллюстрации
CAR_COLORS = {
    "white": {"ru": "белый", "uz": "oq", "hex": "#eef1f5"},
    "black": {"ru": "чёрный", "uz": "qora", "hex": "#22262e"},
    "silver": {"ru": "серебристый", "uz": "kumush", "hex": "#b0b8c2"},
    "grey": {"ru": "серый", "uz": "kulrang", "hex": "#808894"},
    "red": {"ru": "красный", "uz": "qizil", "hex": "#be2028"},
    "cherry": {"ru": "вишнёвый", "uz": "olcha rang", "hex": "#7a1426"},
    "blue": {"ru": "синий", "uz": "ko'k", "hex": "#1e5ac8"},
    "lightblue": {"ru": "голубой", "uz": "havorang", "hex": "#5fa8e6"},
    "green": {"ru": "зелёный", "uz": "yashil", "hex": "#287d46"},
    "yellow": {"ru": "жёлтый", "uz": "sariq", "hex": "#f0b40a"},
    "orange": {"ru": "оранжевый", "uz": "to'q sariq", "hex": "#eb6e14"},
    "beige": {"ru": "бежевый", "uz": "bej", "hex": "#cdb48c"},
    "brown": {"ru": "коричневый", "uz": "jigarrang", "hex": "#7d553a"},
}

RATE_TYPE = {
    "day": {"ru": "посуточно", "uz": "kunlik"},
    "month": {"ru": "помесячно", "uz": "oylik"},
    "custom": {"ru": "договорная цена", "uz": "kelishilgan narx"},
}

DOC_FIELDS = {
    "insurance_until": {"ru": "Страховка", "uz": "Sug'urta"},
    "inspection_until": {"ru": "Техосмотр", "uz": "Texnik ko'rik"},
    "service_until": {"ru": "ТО / масло", "uz": "Texxizmat / moy"},
}


def lbl(table: dict, code, lang: str = "ru") -> str:
    """Подпись из таблицы на нужном языке (или сам код, если такого нет)."""
    item = table.get(code)
    if not item:
        return str(code or "")
    return item.get(lang) or item["ru"]


def labels(table: dict, lang: str = "ru") -> dict:
    return {k: lbl(table, k, lang) for k in table}


def today() -> date:
    return datetime.now(TZ).date()


def now_str() -> str:
    return datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S")


CURRENCY = "$"  # все суммы в долларах (целые)


def money(n, lang: str = "ru") -> str:
    n = int(n or 0)
    return ("−" if n < 0 else "") + CURRENCY + f"{abs(n):,}".replace(",", " ")


def days_word(lang: str = "ru") -> str:
    return "kun" if lang == "uz" else "сут."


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


def add_months(day: date, months: int) -> date:
    """Тот же день через N месяцев (31 января + 1 мес. = 28/29 февраля)."""
    import calendar
    m = day.month - 1 + months
    y, m = day.year + m // 12, m % 12 + 1
    return date(y, m, min(day.day, calendar.monthrange(y, m)[1]))


def car_rates(car: dict) -> list[str]:
    """Какие тарифы есть у машины: day / month / custom."""
    rates = []
    if car.get("price_per_day"):
        rates.append("day")
    if car.get("price_per_month"):
        rates.append("month")
    if car.get("price_negotiable") or not rates:
        rates.append("custom")
    return rates


def car_prices_text(car: dict, lang: str = "ru") -> list[str]:
    """Строки с ценами машины для клиента и карточек."""
    uz = lang == "uz"
    out = []
    if car.get("price_per_day"):
        out.append(f"💵 {'Kunlik' if uz else 'Сутки'}: <b>{money(car['price_per_day'], lang)}</b>")
    if car.get("price_per_month"):
        out.append(f"📆 {'Oylik' if uz else 'Месяц'}: <b>{money(car['price_per_month'], lang)}</b>")
    if car.get("price_negotiable") or not out:
        out.append("🤝 " + ("Narx kelishiladi" if uz else "Цена договорная"))
    return out


def tariff_text(b: dict, lang: str = "ru") -> str:
    """«помесячно, 2 мес.» / «посуточно» / «договорная цена»."""
    rt = b.get("rate_type") or "day"
    text = lbl(RATE_TYPE, rt, lang)
    if rt == "month" and b.get("months"):
        text += f", {b['months']} {'oy' if lang == 'uz' else 'мес.'}"
    return text


def rent_days(start: str, end: str) -> int:
    return max((date.fromisoformat(end) - date.fromisoformat(start)).days, 1)


def short_name(full: str) -> str:
    return " ".join((full or "Client").split()[:2])


def cut(text: str, n: int = 60) -> str:
    return text if len(text) <= n else text[: n - 1] + "…"


def doc_warnings(car: dict, lang: str = "ru") -> list[str]:
    """Предупреждения по документам машины (истекает / истёк)."""
    out = []
    t = today()
    for field in DOC_FIELDS:
        value = car.get(field)
        if not value:
            continue
        label = lbl(DOC_FIELDS, field, lang)
        left = (date.fromisoformat(value) - t).days
        if left < 0:
            out.append(f"⛔ {label}: " + (f"muddati tugagan {d(value)}" if lang == "uz" else f"срок истёк {d(value)}"))
        elif left <= DOCS_WARN_DAYS:
            out.append(f"⚠️ {label}: " + (f"{left} kun qoldi ({d(value)} gacha)" if lang == "uz"
                                          else f"осталось {left} дн. (до {d(value)})"))
    return out


def booking_card(b: dict, lang: str = "ru") -> str:
    uz = lang == "uz"
    debt = b["total_price"] - b["paid"]
    lines = [
        f"<b>{'Bron' if uz else 'Бронь'} #{b['id']}</b> — {lbl(BOOKING_STATUS, b['status'], lang)}",
        "",
        f"🚗 {escape(b['car_name'])} ({escape(b['plate'])})",
        f"👤 {escape(b['full_name'] or '—')}"
        + (("  ⛔ <b>QORA RO'YXATDA</b>" if uz else "  ⛔ <b>ЧЁРНЫЙ СПИСОК</b>") if b["blacklisted"] else ""),
        f"📞 {escape(b['phone'] or '—')}",
        f"📅 {d(b['start_date'])} — {d(b['end_date'])} "
        f"({rent_days(b['start_date'], b['end_date'])} {days_word(lang)})",
        "",
        f"🏷 {'Tarif' if uz else 'Тариф'}: {tariff_text(b, lang)}",
        f"💵 {'Summa' if uz else 'Сумма'}: " + (money(b['total_price'], lang) if b['total_price']
            else ("<b>belgilanmagan</b> — narxni kiriting" if uz else "<b>не указана</b> — укажите цену")),
        f"✅ {"To'langan" if uz else "Оплачено"}: {money(b['paid'], lang)}",
    ]
    if debt > 0:
        if b["status"] in ("active", "completed"):
            lines.append(f"❗ {'Qarz' if uz else 'Долг'}: <b>{money(debt, lang)}</b>")
        elif b["status"] in ("pending", "confirmed"):
            lines.append(f"💳 {"Mashina berilganda to'lanadi" if uz else "К оплате при выдаче"}: "
                         f"{money(debt, lang)}")
    if b["deposit"]:
        lines.append(f"🔒 {'Garov' if uz else 'Залог'}: {money(b['deposit'], lang)} — "
                     f"{lbl(DEPOSIT_STATUS, b['deposit_status'], lang)}")
    if b["status"] == "active" and b["end_date"] < today().isoformat():
        late = (today() - date.fromisoformat(b["end_date"])).days
        lines.append(f"\n⏰ <b>{'Kechikish' if uz else 'Просрочка'} {late} {'kun' if uz else 'дн.'}!</b>")
    if b.get("comment"):
        lines.append(f"\n💬 {escape(b['comment'])}")
    return "\n".join(lines)


def tomorrow() -> date:
    return today() + timedelta(days=1)
