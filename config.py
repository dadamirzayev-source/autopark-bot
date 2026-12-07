import os
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

load_dotenv()

# Токен бота — от @BotFather. Один бот для клиентов и для Шавката.
BOT_TOKEN = os.getenv("BOT_TOKEN", "")

# Telegram ID тех, кто видит меню управления (Шавкат и, например, менеджер).
# Все остальные видят меню клиента.
ADMIN_IDS = {
    int(x) for x in os.getenv("ADMIN_IDS", "").replace(" ", "").split(",") if x
}

DB_PATH = os.getenv("DB_PATH", "autopark.db")
TZ = ZoneInfo(os.getenv("TZ_NAME", "Asia/Tashkent"))

# Во сколько присылать утреннюю сводку и вечернюю проверку просрочек
REMINDER_HOUR = int(os.getenv("REMINDER_HOUR", "9"))
OVERDUE_HOUR = int(os.getenv("OVERDUE_HOUR", "20"))

# За сколько дней предупреждать о страховке, техосмотре и ТО
DOCS_WARN_DAYS = int(os.getenv("DOCS_WARN_DAYS", "7"))

# ---------- Клиентский бот ----------
# Название, которое видят клиенты
BRAND_NAME = os.getenv("BRAND_NAME", "RentCar Kosonsoy")

# Телефон владельца — показывается клиентам
OWNER_PHONE = os.getenv("OWNER_PHONE", "")
# Максимальный срок одной аренды и на сколько дней вперёд можно бронировать
MAX_RENT_DAYS = int(os.getenv("MAX_RENT_DAYS", "30"))
MAX_DAYS_AHEAD = int(os.getenv("MAX_DAYS_AHEAD", "90"))
# Во сколько клиентам приходят напоминания (забрать / вернуть машину)
CLIENT_REMINDER_HOUR = int(os.getenv("CLIENT_REMINDER_HOUR", "10"))

# Папка для фото машин и документов клиентов
FILES_DIR = os.getenv("FILES_DIR", "files")

# ---------- Приложение (веб-панель / APK) ----------
PANEL_HOST = os.getenv("PANEL_HOST", "127.0.0.1")
PANEL_PORT = int(os.getenv("PANEL_PORT", "8090"))
# Адрес панели, например https://1-2-3-4.sslip.io (заполняет setup.sh)
PANEL_URL = os.getenv("PANEL_URL", "")
# Ссылка на APK (последняя сборка на GitHub)
APK_URL = os.getenv(
    "APK_URL",
    "https://github.com/dadamirzayev-source/autopark-bot/releases/latest/download/autopark.apk",
)
