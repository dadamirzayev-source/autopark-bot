#!/bin/bash
# Установка и автозапуск бота автопарка + приложение (панель с HTTPS)
# Запуск: bash ~/autopark-bot/setup.sh   (повторный запуск = обновление, ответы сохраняются)
set -e
cd ~/autopark-bot

old() { [ -f .env ] && grep -E "^$1=" .env | head -1 | cut -d= -f2- || true; }
ask() {  # ask "Вопрос" ИМЯ  -> если уже есть значение, Enter оставляет его
  local cur; cur="$(old "$2")"
  if [ -n "$cur" ]; then
    read -rp "$1 [Enter — оставить как есть]: " val
    printf -v "$2" '%s' "${val:-$cur}"
  else
    read -rp "$1: " val
    printf -v "$2" '%s' "$val"
  fi
}

echo ""
echo "=== Настройка бота автопарка ==="
ask "1) Токен бота от @BotFather" BOT_TOKEN
ask "2) Telegram ID Шавката (от @userinfobot)" ADMIN_IDS
ask "3) Телефон Шавката для клиентов (например +998 90 123 45 67)" OWNER_PHONE

echo "=== Установка (2–5 минут) ==="
export DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=a

# На сервере 1 ГБ памяти: файл подкачки, чтобы установка не подвисала
if [ "$(swapon --show | wc -l)" -eq 0 ]; then
  echo "   Добавляю файл подкачки (swap) 1 ГБ..."
  fallocate -l 1G /swapfile && chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile
  grep -q '/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

while fuser /var/lib/dpkg/lock-frontend >/dev/null 2>&1; do
  echo "   Ждём, пока система закончит свои обновления..."; sleep 5
done
apt-get update -qq
apt-get install -y -qq python3 python3-venv python3-pip curl > /dev/null
python3 -m venv venv
venv/bin/pip install -q --upgrade pip
venv/bin/pip install -q -r requirements.txt

# ---------- Адрес приложения с HTTPS (Caddy + бесплатный адрес sslip.io) ----------
PANEL_URL="$(old PANEL_URL)"
# Внутренний порт панели: свой прежний или первый свободный начиная с 8090
systemctl stop autopark 2>/dev/null || true
PANEL_PORT="$(old PANEL_PORT)"
port_busy() { ss -ltnH "( sport = :$1 )" 2>/dev/null | grep -q .; }
if [ -z "$PANEL_PORT" ] || port_busy "$PANEL_PORT"; then
  PANEL_PORT=8090
  while port_busy "$PANEL_PORT"; do PANEL_PORT=$((PANEL_PORT + 1)); done
fi
IP="$(curl -4 -s --max-time 10 https://api.ipify.org || true)"
[ -z "$IP" ] && IP="$(hostname -I | awk '{print $1}')"
# Отдельный поддомен: основной адрес сервера может быть занят другим проектом (nozim-perevod)
DOMAIN="autopark.${IP//./-}.sslip.io"

port_owner() { ss -ltnpH "( sport = :$1 )" 2>/dev/null | grep -o 'users:(("[^"]*' | head -1 | cut -d'"' -f2; }
P80="$(port_owner 80)"; P443="$(port_owner 443)"
if { [ -z "$P80" ] || [ "$P80" = "caddy" ]; } && { [ -z "$P443" ] || [ "$P443" = "caddy" ]; }; then
  echo "   Настраиваю HTTPS для приложения: https://$DOMAIN"
  apt-get install -y -qq caddy > /dev/null
  CF=/etc/caddy/Caddyfile
  if [ ! -f "$CF" ] || grep -q "root \* /usr/share/caddy" "$CF"; then
    : > "$CF"   # стандартный файл-заглушку заменяем
  fi
  # Убираем блок автопарка от прошлых установок (мог быть с другим адресом)
  sed -i '/^# Приложение автопарка$/,/^}$/d' "$CF"
  if ! grep -q "$DOMAIN" "$CF"; then
    cat >> "$CF" <<CADDY

# Приложение автопарка
$DOMAIN {
    encode gzip
    reverse_proxy 127.0.0.1:$PANEL_PORT
}
CADDY
  fi
  if command -v ufw >/dev/null && ufw status | grep -q "Status: active"; then
    ufw allow 80/tcp >/dev/null; ufw allow 443/tcp >/dev/null
  fi
  systemctl enable caddy >/dev/null 2>&1 || true
  if caddy validate --config "$CF" --adapter caddyfile >/dev/null 2>&1 && \
     { systemctl reload caddy 2>/dev/null || systemctl restart caddy 2>/dev/null; }; then
    PANEL_URL="https://$DOMAIN"
  else
    echo "⚠️  Caddy (HTTPS) не запустился. Бот всё равно будет работать."
    echo "   Отправьте Claude вывод команды:  journalctl -u caddy -n 25 --no-pager; cat $CF"
  fi
else
  echo "⚠️  Порты 80/443 заняты программой «${P80:-$P443}». Адрес для приложения не настроен —"
  echo "   отправьте Claude этот текст, он подскажет, как подключить."
fi

cat > .env <<ENV
BOT_TOKEN=$BOT_TOKEN
ADMIN_IDS=$ADMIN_IDS
OWNER_PHONE=$OWNER_PHONE
PANEL_URL=$PANEL_URL
PANEL_PORT=$PANEL_PORT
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
  if [ -n "$PANEL_URL" ]; then
    echo "   Приложение: $PANEL_URL"
    echo "   (первое открытие может занять до минуты — сервер получает HTTPS-сертификат)"
  fi
  echo "   APK: https://github.com/dadamirzayev-source/autopark-bot/releases/latest/download/autopark.apk"
else
  echo "❌ Ошибка. Скопируйте текст ниже и отправьте Claude:"
  journalctl -u autopark -n 30 --no-pager
fi
