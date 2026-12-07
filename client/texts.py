"""Тексты клиентского бота. Условия аренды Шавкат может поменять здесь (на обоих языках)."""

WELCOME = {
    "ru": (
        "🚗 <b>{brand}</b>\n\n"
        "Здравствуйте, {name}! 👋\n\n"
        "Это бот проката автомобилей. Здесь можно:\n"
        "🚗 выбрать машину и забронировать её на нужные даты\n"
        "📋 посмотреть свои брони и продлить аренду\n"
        "💬 написать владельцу\n\n"
        "Оплата при получении машины: наличными или переводом на карту.\n\n"
        "{brand} — лёгкой и удобной дороги! 🛣"
    ),
    "uz": (
        "🚗 <b>{brand}</b>\n\n"
        "Assalomu alaykum, {name}! 👋\n\n"
        "Bu avtomobil ijarasi boti. Bu yerda siz:\n"
        "🚗 mashina tanlab, kerakli sanalarga bron qilishingiz\n"
        "📋 bronlaringizni ko'rib, ijarani uzaytirishingiz\n"
        "💬 egasiga yozishingiz mumkin\n\n"
        "To'lov mashinani olganda: naqd yoki kartaga o'tkazma orqali.\n\n"
        "{brand} — yo'lingiz oson va qulay bo'lsin! 🛣"
    ),
}

RULES = {
    "ru": (
        "<b>ℹ️ Условия аренды</b>\n\n"
        "• Возраст водителя от 21 года, стаж от 2 лет\n"
        "• Нужны паспорт и водительское удостоверение\n"
        "• Оплата аренды при получении машины: наличные или перевод на карту\n"
        "• Залог возвращается после сдачи машины без повреждений\n"
        "• Машина выдаётся и возвращается с тем же уровнем топлива\n"
        "• За просрочку возврата берётся оплата за каждые сутки\n"
        "• Выезд за пределы Узбекистана запрещён\n\n"
        "Остались вопросы? Нажмите «💬 Связаться с владельцем»."
    ),
    "uz": (
        "<b>ℹ️ Ijara shartlari</b>\n\n"
        "• Haydovchi yoshi 21 dan, haydash staji 2 yildan kam emas\n"
        "• Pasport va haydovchilik guvohnomasi kerak\n"
        "• Ijara to'lovi mashinani olganda: naqd yoki kartaga o'tkazma\n"
        "• Garov mashina shikastlanmasdan qaytarilgandan keyin qaytariladi\n"
        "• Mashina qanday yoqilg'i bilan berilsa, shunday qaytariladi\n"
        "• Kechiktirilgan har bir kun uchun to'lov olinadi\n"
        "• O'zbekistondan tashqariga chiqish taqiqlanadi\n\n"
        "Savollar bormi? «💬 Egasi bilan bog'lanish» tugmasini bosing."
    ),
}
