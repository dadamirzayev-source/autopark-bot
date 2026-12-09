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
        "• Водительский стаж должен быть не менее 3 лет.\n"
        "• Обязательно наличие паспорта и водительского удостоверения.\n"
        "• Оплата аренды и залог вносятся при получении машины.\n"
        "• Залог возвращается, если машина не повреждена и в течение 10 дней не пришли штрафы.\n"
        "• За каждый день просрочки взимается оплата.\n"
        "• Выезд за пределы Узбекистана запрещён.\n\n"
        "Есть вопросы? Нажмите «💬 Связаться с {brand}»."
    ),
    "uz": (
        "<b>ℹ️ Ijara shartlari</b>\n\n"
        "• Haydovchilik staji 3 yildan kam bulmasligi kerak.\n"
        "• Pasport va haydovchilik guvohnomasi bulishi shart.\n"
        "• Ijara to'lovi va zakolat puli mashinani olayotganda tulanadi.\n"
        "• Garov puli mashina shikastlanmagan bo'lsa 10 kun ichida jarima kelmasa qaytariladi.\n"
        "• Kechiktirilgan har bir kun uchun to'lov olinadi.\n"
        "• O'zbekistondan tashqariga chiqish taqiqlanadi.\n\n"
        "Savollar bormi? «💬 {brand} bilan bog'lanish» tugmasini bosing."
    ),
}
