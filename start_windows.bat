@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist .env (
  copy .env.example .env >nul
  echo Создан файл .env - впишите BOT_TOKEN и OWNER_PHONE, сохраните и запустите снова.
  notepad .env
  pause
  exit /b
)
if not exist venv (
  echo Устанавливаю библиотеки...
  python -m venv venv || (echo Установите Python с python.org с галочкой Add Python to PATH & pause & exit /b)
  venv\Scripts\pip install -r requirements.txt
)
echo Бот запущен. Не закрывайте это окно. Остановить: Ctrl+C
venv\Scripts\python run.py
pause
