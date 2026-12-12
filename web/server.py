"""Веб-панель Шавката (из неё же собрано приложение APK). Работает в одном процессе с ботом.

aiohttp устанавливается вместе с aiogram, отдельно ставить не нужно.
Вход: устройство просит доступ → Шавкат нажимает «✅ Разрешить» в Telegram.
"""
import asyncio
import hashlib
import io
import json
import logging
import os
import re
import secrets
import uuid
from contextlib import suppress
from datetime import datetime, timedelta

from aiohttp import web

import carimg
from config import ADMIN_IDS, FILES_DIR, PANEL_HOST, PANEL_PORT, PANEL_URL, TZ
from db import execute, fetchone
from i18n import tr

from . import api, pinlock, webauthn
from .api import ApiError

HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(HERE, "static")
COOKIE = "ap_sess"
SESSION_DAYS = 180
PENDING_MIN = 10
OPEN_PATHS = {"/api/session", "/api/login", "/api/logout"}
# Доступны после подтверждения в Telegram, но до ввода PIN
PIN_PATHS = {"/api/pin/set", "/api/pin/unlock", "/api/pin/bio", "/api/lock", "/api/wa/login_options", "/api/wa/login"}
MAX_PHOTO = 15 * 1024 * 1024
IMAGE_MAGIC = (b"\xff\xd8\xff", b"\x89PNG", b"RIFF", b"\x00\x00\x00")  # jpeg, png, webp, heic/mp4-box


def _now() -> datetime:
    return datetime.now(TZ).replace(tzinfo=None)


def _ts(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def _ip(req: web.Request) -> str:
    fwd = req.headers.get("X-Forwarded-For", "")
    return (fwd.split(",")[0].strip() if fwd else req.remote) or "?"


def device_name(ua: str) -> str:
    m = re.search(r"\(([^)]*)\)", ua or "")
    inside = m.group(1) if m else (ua or "?")
    parts = [x.strip() for x in inside.split(";")
             if x.strip() and x.strip() not in ("Linux", "U", "wv", "K", "x64", "Win64")]
    return (", ".join(parts[:3]) or "?")[:80]


def _lang(req: web.Request) -> str:
    return "uz" if req.headers.get("X-Lang") == "uz" else "ru"


def _json(data, status=200):
    resp = web.json_response(data, status=status, dumps=lambda o: json.dumps(o, ensure_ascii=False))
    resp.enable_compression()  # gzip: в 5–8 раз меньше трафика
    return resp


async def _session(req: web.Request) -> dict | None:
    token = req.cookies.get(COOKIE)
    if not token or len(token) > 100:
        return None
    s = await fetchone("SELECT * FROM sessions WHERE token = ?", (token,))
    if not s:
        return None
    if s["status"] == "pending" and s["created_at"] < _ts(_now() - timedelta(minutes=PENDING_MIN)):
        await execute("DELETE FROM sessions WHERE id = ?", (s["id"],))
        return None
    return s


def _resize_image(data: bytes) -> bytes:
    """Уменьшает фото до 1600 px, чтобы не забивать диск. Без Pillow сохраняет как есть."""
    try:
        from PIL import Image, ImageOps
        img = ImageOps.exif_transpose(Image.open(io.BytesIO(data)))
        img.thumbnail((1600, 1600))
        out = io.BytesIO()
        img.convert("RGB").save(out, "JPEG", quality=82)
        return out.getvalue()
    except Exception:
        return data


class Panel:
    def __init__(self, bot):
        self.bot = bot

    # ---------- защита ----------
    @web.middleware
    async def auth_mw(self, req: web.Request, handler):
        path = req.path
        if not path.startswith("/api/"):
            return await handler(req)
        if req.method == "POST" and req.headers.get("X-Requested-With") != "autopark":
            return _json({"error": tr(_lang(req), "Запрещено", "Taqiqlangan")}, 403)
        if path in OPEN_PATHS:
            return await handler(req)
        s = await _session(req)
        if not s or s["status"] != "ok":
            return _json({"error": tr(_lang(req), "Нужно войти", "Kirish kerak"), "auth": True}, 401)
        if not s["last_seen"] or s["last_seen"] < _ts(_now() - timedelta(minutes=5)):
            await execute("UPDATE sessions SET last_seen = ?, ip = ? WHERE id = ?", (_ts(_now()), _ip(req), s["id"]))
        req["session"] = s
        if path not in PIN_PATHS:
            state = pinlock.lock_state(s)
            if state == "setup":
                return _json({"error": tr(_lang(req), "Задайте PIN-код", "PIN-kod o'rnating"), "pin": "setup"}, 403)
            if state == "locked":
                return _json({"error": tr(_lang(req), "Введите PIN-код", "PIN-kodni kiriting"), "pin": "locked"}, 423)
            await pinlock.touch(s)
        try:
            return await handler(req)
        except ApiError as e:
            return _json({"error": str(e)}, 400)
        except web.HTTPException:
            raise
        except (ValueError, KeyError, TypeError):
            return _json({"error": tr(_lang(req), "Неверный запрос", "Noto'g'ri so'rov")}, 400)
        except Exception:
            logging.exception("Ошибка панели: %s %s", req.method, path)
            return _json({"error": tr(_lang(req), "Ошибка на сервере. Попробуйте ещё раз.", "Serverda xatolik. Qaytadan urinib ko'ring.")}, 500)

    # ---------- вход ----------
    async def session(self, req):
        s = await _session(req)
        if not s:
            return _json({"state": "none"})
        data = {"state": s["status"]}
        if s["status"] == "ok":
            data["pin"] = pinlock.lock_state(s)
            data["bio"] = bool(s.get("bio_hash"))
            data["wa"] = s.get("wa_id") or ""
        return _json(data)

    # ---------- PIN и биометрия ----------
    async def pin_set(self, req):
        s, lang = req["session"], _lang(req)
        data = await req.json()
        pin = str(data.get("pin", ""))
        if not pinlock.valid_pin(pin):
            raise ApiError(tr(lang, "PIN — это 4 цифры", "PIN — 4 ta raqam"))
        state = pinlock.lock_state(s)
        if state == "locked":
            raise ApiError(tr(lang, "Сначала разблокируйте приложение", "Avval ilovani oching"))
        if state == "unlocked":  # смена PIN — нужен старый
            ok, _ = await pinlock.check_pin(s, str(data.get("old", "")))
            if not ok:
                s2 = await pinlock.reload(s["id"])
                if not s2:
                    return _json({"error": tr(lang, "Слишком много ошибок. Войдите заново.", "Xatolar juda ko'p. Qaytadan kiring."), "auth": True}, 401)
                raise ApiError(tr(lang, "Старый PIN неверный", "Eski PIN noto'g'ri"))
        bio_key = await pinlock.set_pin(s, pin)
        return _json({"ok": True, "bio_key": bio_key, "message": tr(lang, "PIN-код сохранён", "PIN-kod saqlandi")})

    async def pin_unlock(self, req):
        s, lang = req["session"], _lang(req)
        data = await req.json()
        ok, left = await pinlock.check_pin(s, str(data.get("pin", "")))
        if ok:
            return _json({"ok": True})
        if left <= 0:
            from admin.app import send_pin_blocked
            await send_pin_blocked(self.bot, s.get("device") or "?", _ip(req))
            resp = _json({"error": tr(lang, "5 неверных попыток. Устройство отключено — войдите заново через Telegram.",
                                      "5 marta noto'g'ri. Qurilma o'chirildi — Telegram orqali qaytadan kiring."), "auth": True}, 401)
            resp.del_cookie(COOKIE)
            return resp
        return _json({"error": tr(lang, f"Неверный PIN. Осталось попыток: {left}", f"PIN noto'g'ri. Qolgan urinishlar: {left}"),
                      "left": left}, 400)

    async def pin_bio(self, req):
        s, lang = req["session"], _lang(req)
        data = await req.json()
        if await pinlock.check_bio(s, str(data.get("key", ""))):
            return _json({"ok": True})
        return _json({"error": tr(lang, "Вход по отпечатку не сработал — введите PIN", "Barmoq izi ishlamadi — PIN kiriting"),
                      "bio_reset": True}, 400)

    async def bio_key(self, req):
        """Включение отпечатка в настройках: приложение разблокировано, выдаём новый ключ."""
        return _json({"bio_key": await pinlock.new_bio_key(req["session"])})

    # ---------- отпечаток / Face ID в браузере (WebAuthn) ----------
    def _wa_origin(self, req) -> tuple[str, str]:
        if PANEL_URL.startswith("https://"):
            origin = PANEL_URL.rstrip("/")
        else:
            host = req.headers.get("X-Forwarded-Host") or req.host
            proto = req.headers.get("X-Forwarded-Proto") or req.scheme
            origin = f"{proto}://{host}"
        return origin, origin.split("://", 1)[1].split("/")[0].split(":")[0]

    async def wa_register_options(self, req):
        s = req["session"]
        _, rp_id = self._wa_origin(req)
        return _json({"challenge": webauthn.new_challenge(s["id"], "reg"), "rp_id": rp_id,
                      "user_id": webauthn.b64e(f"rentcar-{s['id']}".encode())})

    async def wa_register(self, req):
        s, lang = req["session"], _lang(req)
        data = await req.json()
        ch = webauthn.take_challenge(s["id"], "reg")
        origin, rp_id = self._wa_origin(req)
        try:
            if not ch:
                raise ValueError("challenge")
            cred_id, pub = webauthn.check_registration(data, ch, origin, rp_id)
        except Exception as e:
            logging.warning("WebAuthn: регистрация не прошла: %s", e)
            raise ApiError(tr(lang, "Не удалось включить вход по отпечатку", "Barmoq izi bilan kirishni yoqib bo'lmadi"))
        await execute("UPDATE sessions SET wa_id = ?, wa_pub = ?, wa_count = 0 WHERE id = ?", (cred_id, pub.hex(), s["id"]))
        return _json({"ok": True, "id": cred_id})

    async def wa_off(self, req):
        await execute("UPDATE sessions SET wa_id = NULL, wa_pub = NULL, wa_count = 0 WHERE id = ?", (req["session"]["id"],))
        return _json({"ok": True})

    async def wa_login_options(self, req):
        s = req["session"]
        if not s.get("wa_id"):
            raise ApiError(tr(_lang(req), "Вход по отпечатку не включён", "Barmoq izi bilan kirish yoqilmagan"))
        _, rp_id = self._wa_origin(req)
        return _json({"challenge": webauthn.new_challenge(s["id"], "get"), "rp_id": rp_id, "id": s["wa_id"]})

    async def wa_login(self, req):
        s, lang = req["session"], _lang(req)
        data = await req.json()
        ch = webauthn.take_challenge(s["id"], "get")
        origin, rp_id = self._wa_origin(req)
        try:
            if not ch or not s.get("wa_id"):
                raise ValueError("challenge")
            count = webauthn.check_assertion(data, ch, origin, rp_id, s["wa_id"], bytes.fromhex(s["wa_pub"]), s["wa_count"] or 0)
        except Exception as e:
            logging.warning("WebAuthn: вход не прошёл: %s", e)
            raise ApiError(tr(lang, "Вход по отпечатку не сработал — введите PIN", "Barmoq izi ishlamadi — PIN kiriting"))
        await execute("UPDATE sessions SET wa_count = ? WHERE id = ?", (count, s["id"]))
        await pinlock.unlock_now(s)
        return _json({"ok": True})

    async def lock(self, req):
        await pinlock.lock(req["session"])
        return _json({"ok": True})

    async def login(self, req):
        recent = await fetchone("SELECT COUNT(*) AS n FROM sessions WHERE status = 'pending' AND created_at > ?",
                                (_ts(_now() - timedelta(minutes=PENDING_MIN)),))
        if recent["n"] >= 5:
            return _json({"error": tr(_lang(req), "Слишком много попыток входа. Подождите 10 минут.", "Kirishga urinishlar juda ko'p. 10 daqiqa kuting.")}, 429)
        token = secrets.token_urlsafe(32)
        dev = device_name(req.headers.get("User-Agent", ""))
        sid = await execute(
            "INSERT INTO sessions (token, device, ip, status, created_at) VALUES (?, ?, ?, 'pending', ?)",
            (token, dev, _ip(req), _ts(_now())))
        from admin.app import send_login_request
        if not await send_login_request(self.bot, sid, dev, _ip(req)):
            await execute("DELETE FROM sessions WHERE id = ?", (sid,))
            lang = _lang(req)
            return _json({"error": tr(lang,
                "Не удалось отправить запрос в Telegram. Владелец (ADMIN_IDS) должен открыть бота и нажать /start. "
                "Проверьте ADMIN_IDS в .env на сервере.",
                "Telegramga so'rov yuborib bo'lmadi. Egasi (ADMIN_IDS) botni ochib /start bosishi kerak. "
                "Serverdagi .env faylida ADMIN_IDS ni tekshiring.")}, 503)
        resp = _json({"state": "pending"})
        secure = req.headers.get("X-Forwarded-Proto") == "https" or req.secure
        resp.set_cookie(COOKIE, token, max_age=SESSION_DAYS * 86400, httponly=True,
                        samesite="Lax", secure=secure)
        return resp

    async def logout(self, req):
        token = req.cookies.get(COOKIE)
        if token:
            await execute("DELETE FROM sessions WHERE token = ?", (token,))
        resp = _json({"state": "none"})
        resp.del_cookie(COOKIE)
        return resp

    # ---------- файлы ----------
    async def _read_photos(self, req) -> tuple[dict, list[bytes]]:
        lang = _lang(req)
        fields, photos = {}, []
        reader = await req.multipart()
        while True:
            part = await reader.next()
            if part is None:
                break
            if part.filename:
                data = await part.read(decode=False)
                if len(data) > MAX_PHOTO:
                    raise ApiError(tr(lang, "Фото слишком большое (больше 15 МБ)", "Rasm juda katta (15 MB dan ortiq)"))
                if data and data.startswith(IMAGE_MAGIC):
                    photos.append(data)
                elif data:
                    raise ApiError(tr(lang, "Можно загружать только фото", "Faqat rasm yuklash mumkin"))
            else:
                fields[part.name] = (await part.text())[:2000]
        return fields, photos

    async def _save(self, folder: str, name: str, data: bytes) -> str:
        path = os.path.join(FILES_DIR, folder)
        os.makedirs(path, exist_ok=True)
        full = os.path.join(path, name)
        data = await asyncio.get_running_loop().run_in_executor(None, _resize_image, data)
        with open(full, "wb") as f:
            f.write(data)
        return full

    def _safe_file(self, path: str | None) -> str | None:
        if not path:
            return None
        root = os.path.realpath(FILES_DIR)
        full = os.path.realpath(path)
        if not full.startswith(root + os.sep) or not os.path.isfile(full):
            return None
        return full

    async def file(self, req):
        full = self._safe_file(req.query.get("p"))
        if not full:
            raise web.HTTPNotFound()
        try:
            w = int(req.query.get("w") or 0)
        except ValueError:
            w = 0
        if w in carimg.THUMB_SIZES:
            full = await asyncio.to_thread(carimg.thumb, full, w)
        # адрес с версией (v=) не меняется, пока файл тот же — телефон хранит картинку у себя и не качает снова
        cache = "private, max-age=31536000, immutable" if req.query.get("v") else "private, max-age=86400"
        return web.FileResponse(full, headers={"Cache-Control": cache})

    async def client_find(self, req):
        return _json(await api.client_find(req.query.get("phone", ""), _lang(req)))

    async def client_doc_upload(self, req):
        cid, kind = int(req.match_info["id"]), req.match_info["kind"]
        _, photos = await self._read_photos(req)
        if not photos:
            raise ApiError(tr(_lang(req), "Выберите фото", "Rasmni tanlang"))
        path = await self._save("clients", f"{cid}_{kind}.jpg", photos[0])
        await api.client_set_doc(cid, kind, path, _lang(req))
        return _json({"message": tr(_lang(req), "Фото сохранено", "Rasm saqlandi"), "client": await api.client(cid, _lang(req))})

    async def client_link(self, req):
        if not getattr(self, "bot_username", None):
            self.bot_username = (await self.bot.get_me()).username
        return _json(await api.client_link(int(req.match_info["id"]), self.bot_username, _lang(req)))

    async def client_doc(self, req):
        full = self._safe_file(await api.client_doc_path(int(req.match_info["id"]), req.match_info["kind"]))
        if not full:
            raise web.HTTPNotFound()
        return web.FileResponse(full, headers={"Cache-Control": "private, max-age=3600"})

    # ---------- данные ----------
    async def meta(self, req):
        return _json(await api.meta(_lang(req)))

    async def dashboard(self, req):
        return _json(await api.dashboard(_lang(req)))

    async def bookings(self, req):
        return _json(await api.bookings(req.query.get("view", "new"), _lang(req)))

    async def booking(self, req):
        return _json(await api.booking(int(req.match_info["id"]), _lang(req)))

    async def booking_action(self, req):
        data = await req.json()
        return _json(await api.booking_action(int(req.match_info["id"]), str(data.get("action", "")), data, _lang(req)))

    async def booking_price(self, req):
        return _json(await api.booking_set_price(int(req.match_info["id"]), await req.json(), _lang(req)))

    async def extend_quote(self, req):
        try:
            months = int(req.query.get("months") or 0)
        except ValueError:
            months = 0
        return _json(await api.extension_quote(int(req.match_info["id"]), req.query.get("end", ""), months, _lang(req)))

    async def extend(self, req):
        return _json(await api.extend(int(req.match_info["id"]), await req.json(), _lang(req)))

    async def booking_create(self, req):
        return _json(await api.booking_create(await req.json(), _lang(req)))

    async def act(self, req):
        bid = int(req.match_info["id"])
        fields, photos = await self._read_photos(req)
        kind = fields.get("kind", "")
        paths = [await self._save("acts", f"{bid}_{kind}_{uuid.uuid4().hex[:10]}.jpg", p) for p in photos[:12]]
        await api.act_save(bid, kind, fields.get("mileage"), fields.get("fuel"), fields.get("note", ""), paths, _lang(req))
        # Акт выдачи/приёма сразу меняет статус брони
        action = "issue" if kind == "issue" else "return"
        if fields.get("apply") == "1":
            return _json(await api.booking_action(bid, action, {}, _lang(req)))
        return _json({"message": tr(_lang(req), "Акт сохранён", "Dalolatnoma saqlandi"), "booking": await api.booking(bid, _lang(req))})

    async def cars(self, req):
        return _json(await api.cars(_lang(req), req.query.get("status", "")))

    async def car(self, req):
        return _json(await api.car(int(req.match_info["id"]), _lang(req)))

    async def car_create(self, req):
        return _json(await api.car_save(None, await req.json(), _lang(req)))

    async def car_update(self, req):
        return _json(await api.car_save(int(req.match_info["id"]), await req.json(), _lang(req)))

    async def car_delete(self, req):
        return _json(await api.car_delete(int(req.match_info["id"]), _lang(req)))

    async def car_status(self, req):
        data = await req.json()
        return _json(await api.car_status(int(req.match_info["id"]), str(data.get("status", "")), _lang(req)))

    async def car_photo_delete(self, req):
        return _json(await api.car_photo_delete(int(req.match_info["id"]), _lang(req)))

    async def car_photo(self, req):
        cid = int(req.match_info["id"])
        _, photos = await self._read_photos(req)
        if not photos:
            raise ApiError(tr(_lang(req), "Выберите фото", "Rasmni tanlang"))
        path = await self._save("cars", f"{cid}.jpg", photos[0])
        await asyncio.to_thread(carimg.shrink_photo, path)
        return _json(await api.car_photo(cid, path, _lang(req)))

    async def clients(self, req):
        return _json(await api.clients(req.query.get("q", ""), req.query.get("only", ""), _lang(req)))

    async def client(self, req):
        return _json(await api.client(int(req.match_info["id"]), _lang(req)))

    async def client_block(self, req):
        data = await req.json()
        return _json(await api.client_block(int(req.match_info["id"]), bool(data.get("value")), _lang(req)))

    async def client_message(self, req):
        data = await req.json()
        return _json(await api.client_message(int(req.match_info["id"]), str(data.get("text", "")), _lang(req)))

    async def finance(self, req):
        return _json(await api.finance(req.query.get("period", "month"), _lang(req)))

    async def expense_add(self, req):
        return _json(await api.expense_add(await req.json(), _lang(req)))

    async def expense_delete(self, req):
        return _json(await api.expense_delete(int(req.match_info["id"]), _lang(req)))

    # ---------- страницы ----------
    async def index(self, req):
        # Страница приложения: сжимаем и отвечаем «не изменилась» (304), если у телефона уже есть эта версия
        path = os.path.join(STATIC, "index.html")
        mtime = os.stat(path).st_mtime_ns
        cached = getattr(self, "_index", None)
        if not cached or cached[0] != mtime:
            with open(path, "rb") as f:
                body = f.read()
            cached = self._index = (mtime, body, '"' + hashlib.sha1(body).hexdigest()[:16] + '"')
        _, body, etag = cached
        headers = {"Cache-Control": "no-cache", "ETag": etag}
        if req.headers.get("If-None-Match") == etag:
            return web.Response(status=304, headers=headers)
        resp = web.Response(body=body, content_type="text/html", charset="utf-8", headers=headers)
        resp.enable_compression()
        return resp

    def app(self) -> web.Application:
        app = web.Application(middlewares=[self.auth_mw], client_max_size=60 * 1024 * 1024)
        r = app.router
        r.add_get("/", self.index)
        r.add_static("/static/", STATIC)
        r.add_get("/api/session", self.session)
        r.add_post("/api/login", self.login)
        r.add_post("/api/logout", self.logout)
        r.add_post("/api/pin/set", self.pin_set)
        r.add_post("/api/pin/unlock", self.pin_unlock)
        r.add_post("/api/pin/bio", self.pin_bio)
        r.add_post("/api/lock", self.lock)
        r.add_post("/api/pin/bio_key", self.bio_key)
        r.add_post("/api/wa/register_options", self.wa_register_options)
        r.add_post("/api/wa/register", self.wa_register)
        r.add_post("/api/wa/off", self.wa_off)
        r.add_post("/api/wa/login_options", self.wa_login_options)
        r.add_post("/api/wa/login", self.wa_login)
        r.add_get("/api/meta", self.meta)
        r.add_get("/api/dashboard", self.dashboard)
        r.add_get("/api/bookings", self.bookings)
        r.add_post("/api/bookings", self.booking_create)
        r.add_get(r"/api/bookings/{id:\d+}", self.booking)
        r.add_post(r"/api/bookings/{id:\d+}/action", self.booking_action)
        r.add_post(r"/api/bookings/{id:\d+}/act", self.act)
        r.add_post(r"/api/bookings/{id:\d+}/price", self.booking_price)
        r.add_get(r"/api/bookings/{id:\d+}/extend", self.extend_quote)
        r.add_post(r"/api/bookings/{id:\d+}/extend", self.extend)
        r.add_get("/api/cars", self.cars)
        r.add_post("/api/cars", self.car_create)
        r.add_get(r"/api/cars/{id:\d+}", self.car)
        r.add_post(r"/api/cars/{id:\d+}", self.car_update)
        r.add_post(r"/api/cars/{id:\d+}/status", self.car_status)
        r.add_post(r"/api/cars/{id:\d+}/delete", self.car_delete)
        r.add_post(r"/api/cars/{id:\d+}/photo/delete", self.car_photo_delete)
        r.add_post(r"/api/cars/{id:\d+}/photo", self.car_photo)
        r.add_get("/api/clients", self.clients)
        r.add_get(r"/api/clients/{id:\d+}", self.client)
        r.add_post(r"/api/clients/{id:\d+}/block", self.client_block)
        r.add_post(r"/api/clients/{id:\d+}/message", self.client_message)
        r.add_get(r"/api/clients/{id:\d+}/doc/{kind:passport|license}", self.client_doc)
        r.add_post(r"/api/clients/{id:\d+}/doc/{kind:passport|license}", self.client_doc_upload)
        r.add_get("/api/clients/find", self.client_find)
        r.add_get(r"/api/clients/{id:\d+}/link", self.client_link)
        r.add_get("/api/finance", self.finance)
        r.add_post("/api/expenses", self.expense_add)
        r.add_post(r"/api/expenses/{id:\d+}/delete", self.expense_delete)
        r.add_get("/api/file", self.file)
        return app


async def start_web(bot):
    """Запускает панель и держит её работающей."""
    if not ADMIN_IDS:
        logging.warning("Панель: ADMIN_IDS пуст — подтверждать вход будет некому")
    runner = web.AppRunner(Panel(bot).app(), access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, PANEL_HOST, PANEL_PORT)
    try:
        await site.start()
    except OSError as e:
        # Порт занят другой программой — бот при этом продолжает работать
        logging.error("Панель не запущена: порт %s занят (%s). Запустите setup.sh ещё раз.", PANEL_PORT, e)
        await runner.cleanup()
        while True:
            await asyncio.sleep(3600)
    logging.info("Панель запущена на http://%s:%s", PANEL_HOST, PANEL_PORT)
    try:
        while True:
            await asyncio.sleep(3600)
            with suppress(Exception):
                await execute("DELETE FROM sessions WHERE status != 'ok' AND created_at < ?",
                              (_ts(_now() - timedelta(days=1)),))
    finally:
        await runner.cleanup()

