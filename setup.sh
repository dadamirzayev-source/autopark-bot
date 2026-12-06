#!/bin/bash
# Установка и автозапуск бота автопарка
set -e
cd ~/autopark-bot
echo ""
echo "=== Настройка бота автопарка ==="
read -rp "1) Вставьте токен бота от @BotFather: " TOKEN
read -rp "2) Telegram ID Шавката (от @userinfobot): " ADMIN
read -rp "3) Телефон Шавката для клиентов (например +998 90 123 45 67): " PHONE
cat > .env <<ENV
BOT_TOKEN=$TOKEN
ADMIN_IDS=$ADMIN
OWNER_PHONE=$PHONE
DB_PATH=autopark.db
TZ_NAME=Asia/Tashkent
REMINDER_HOUR=9
OVERDUE_HOUR=20
DOCS_WARN_DAYS=7
MAX_RENT_DAYS=30
MAX_DAYS_AHEAD=90
CLIENT_REMINDER_HOUR=10
FILES_DIR=files
ENV
chmod 600 .env
echo "=== Установка (1–2 минуты) ==="
# На сервере 1 ГБ памяти: добавляем файл подкачки 1 ГБ, чтобы установка не подвисала
if [ "$(swapon --show | wc -l)" -eq 0 ]; then
  echo "   Добавляю файл подкачки (swap) 1 ГБ..."
  fallocate -l 1G /swapfile && chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile
  grep -q '/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi
# Без вопросов во время установки (иначе apt может молча ждать ответа)
export DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=a
# Если система сама ставит обновления — ждём, пока закончит
while fuser /var/lib/dpkg/lock-frontend >/dev/null 2>&1; do
  echo "   Ждём, пока система закончит свои обновления..."; sleep 5
done
apt-get update -qq
apt-get install -y -qq python3 python3-venv python3-pip psmisc
python3 -m venv venv
venv/bin/pip install -q --upgrade pip
venv/bin/pip install -q -r requirements.txt
cat > /etc/systemd/system/autopark.service <<UNIT
[Unit]
Description=Autopark rental bot
After=network.target

[Service]
WorkingDirectory=$HOME/autopark-bot
ExecStart=$HOME/autopark-bot/venv/bin/python run.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable autopark > /dev/null 2>&1
systemctl restart autopark

# Каждую ночь копия базы и документов в ~/autopark-bot/backups (хранится 30 дней)
mkdir -p backups
CRON="15 3 * * * cd $HOME/autopark-bot && [ -f autopark.db ] && tar czf backups/backup-\$(date +\\%F).tar.gz autopark.db files && find backups -name 'backup-*' -mtime +30 -delete"
( crontab -l 2>/dev/null | grep -v 'autopark.db' ; echo "$CRON" ) | crontab -

sleep 5
echo ""
if systemctl is-active --quiet autopark; then
  echo "✅ ГОТОВО! Бот работает."
  echo "   Шавкат: напишите боту /start — откроется меню управления."
  echo "   Клиенты: /start — откроется меню клиента."
else
  echo "❌ Ошибка. Скопируйте текст ниже и отправьте Claude:"
  journalctl -u autopark -n 30 --no-pager
fi
