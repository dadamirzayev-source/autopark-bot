#!/usr/bin/env bash
# Установка бота на сервер Ubuntu/Debian одной командой:
#   sudo bash setup_server.sh
# Запускать из папки проекта. Бот будет работать как служба и сам перезапускаться.
set -euo pipefail

APP_DIR="$(cd "$(dirname "$0")" && pwd)"
SERVICE=autopark
RUN_USER="${SUDO_USER:-root}"

echo "==> Папка проекта: $APP_DIR"

if [ ! -f "$APP_DIR/.env" ]; then
  cp "$APP_DIR/.env.example" "$APP_DIR/.env"
  echo
  echo "❗ Создан файл .env. Откройте его и впишите BOT_TOKEN и OWNER_PHONE:"
  echo "   nano $APP_DIR/.env"
  echo "   Потом снова запустите: sudo bash setup_server.sh"
  exit 1
fi
if ! grep -qE '^BOT_TOKEN=.+' "$APP_DIR/.env"; then
  echo "❗ В .env не указан BOT_TOKEN. Откройте: nano $APP_DIR/.env"
  exit 1
fi

echo "==> Устанавливаю Python"
apt-get update -qq
apt-get install -y -qq python3 python3-venv python3-pip

echo "==> Создаю окружение и ставлю библиотеки"
python3 -m venv "$APP_DIR/venv"
"$APP_DIR/venv/bin/pip" install -q --upgrade pip
"$APP_DIR/venv/bin/pip" install -q -r "$APP_DIR/requirements.txt"
chown -R "$RUN_USER":"$RUN_USER" "$APP_DIR"

echo "==> Создаю службу $SERVICE"
cat > /etc/systemd/system/$SERVICE.service <<UNIT
[Unit]
Description=Autopark Telegram bot
After=network-online.target
Wants=network-online.target

[Service]
User=$RUN_USER
WorkingDirectory=$APP_DIR
ExecStart=$APP_DIR/venv/bin/python run.py
Restart=always
RestartSec=5
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
UNIT

systemctl daemon-reload
systemctl enable --now $SERVICE
sleep 3
systemctl --no-pager status $SERVICE | head -n 15

echo "==> Ежедневная резервная копия базы в $APP_DIR/backups (хранится 30 дней)"
mkdir -p "$APP_DIR/backups"
chown "$RUN_USER":"$RUN_USER" "$APP_DIR/backups"
CRON="15 3 * * * cd $APP_DIR && [ -f autopark.db ] && tar czf backups/backup-\$(date +\\%F).tar.gz autopark.db files && find backups -name 'backup-*' -mtime +30 -delete"
( crontab -u "$RUN_USER" -l 2>/dev/null | grep -v 'autopark.db' ; echo "$CRON" ) | crontab -u "$RUN_USER" -

echo
echo "✅ Готово! Бот работает."
echo "   Логи:        journalctl -u $SERVICE -f"
echo "   Перезапуск:  sudo systemctl restart $SERVICE   (после изменения .env)"
echo "   Остановка:   sudo systemctl stop $SERVICE"
