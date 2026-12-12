"""Картинка машины, пока нет настоящего фото.

Рисуется по данным карточки: название, цвет (из названия или описания), тип кузова,
госномер, коробка и цена. На картинке есть пометка «Иллюстрация», чтобы клиент
не принял её за фото. Как только загрузят настоящее фото — используется оно.
"""
import hashlib
import logging
import os
import re

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from config import FILES_DIR

FONT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "fonts")
GEN_DIR = os.path.join(FILES_DIR, "gen")
VERSION = "1"  # поменять, если изменился рисунок — картинки перерисуются
W, H, S = 800, 500, 2  # итоговый размер и сглаживание (рисуем в 2 раза крупнее)

COLORS = [  # ключевые слова (ru / uz / en) → цвет кузова
    (("белый", "белая", "белое", "oq ", "oq,", "white"), (236, 240, 245)),
    (("чёрн", "черн", "qora", "black"), (34, 38, 46)),
    (("серебр", "silver", "kumush"), (176, 184, 194)),
    (("сер", "kulrang", "grey", "gray"), (128, 136, 148)),
    (("красн", "бордов", "qizil", "red", "vishnya"), (190, 32, 40)),
    (("син", "голуб", "ko'k", "kok", "blue", "havorang"), (30, 90, 200)),
    (("зел", "yashil", "green"), (40, 125, 70)),
    (("жёлт", "желт", "sariq", "yellow"), (240, 180, 10)),
    (("оранж", "to'q sariq", "orange"), (235, 110, 20)),
    (("беж", "коричн", "jigar", "beige", "brown"), (165, 125, 85)),
]
DEFAULT_COLOR = (92, 108, 132)

SUV = ("captiva", "tracker", "tahoe", "equinox", "traverse", "trailblazer", "sportage", "tucson", "santa fe",
       "santafe", "sorento", "haval", "jolion", "tiggo", "song", "tang", "rav4", "rav 4", "land cruiser", "prado",
       "x-trail", "qashqai", "kodiaq", "jetour", "chery", "geely", "monjaro", "atlas", "coolray", "seltos", "creta")
VAN = ("damas", "labo", "starex", "staria", "carnival", "hiace", "sprinter", "transit", "kangoo", "orlando")
HATCH = ("spark", "matiz", "tico", "onix hatch", "i20", "rio x", "polo", "golf")


def _font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont:
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    try:
        return ImageFont.truetype(os.path.join(FONT_DIR, name), size * S)
    except OSError:
        return ImageFont.load_default()


def body_color(car: dict) -> tuple[int, int, int]:
    from utils import CAR_COLORS
    code = car.get("color")
    if code in CAR_COLORS:
        h = CAR_COLORS[code]["hex"].lstrip("#")
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
    text = f" {car.get('name') or ''} {car.get('description') or ''} ".lower()
    for words, rgb in COLORS:
        if any(w in text for w in words):
            return rgb
    return DEFAULT_COLOR


def body_type(car: dict) -> str:
    text = f"{car.get('name') or ''} {car.get('description') or ''}".lower()
    if any(w in text for w in VAN):
        return "van"
    if any(w in text for w in SUV):
        return "suv"
    if any(w in text for w in HATCH):
        return "hatch"
    return "sedan"


def _shade(rgb, k: float):
    if k >= 0:
        return tuple(int(c + (255 - c) * k) for c in rgb)
    return tuple(int(c * (1 + k)) for c in rgb)


# Профиль кузова в долях ширины/высоты области машины (x 0..1 слева направо, y 0..1 сверху вниз).
# Машина смотрит вправо.
SHAPES = {
    "sedan": {
        "body": [(0.02, 0.62), (0.03, 0.50), (0.10, 0.45), (0.27, 0.42), (0.36, 0.20), (0.44, 0.13), (0.62, 0.13),
                 (0.71, 0.20), (0.80, 0.40), (0.94, 0.45), (0.985, 0.52), (0.99, 0.66), (0.96, 0.74), (0.04, 0.74)],
        "glass": [[(0.30, 0.41), (0.38, 0.22), (0.45, 0.17), (0.515, 0.17), (0.515, 0.41)],
                  [(0.535, 0.41), (0.535, 0.17), (0.61, 0.17), (0.68, 0.22), (0.76, 0.41)]],
        "wheels": (0.20, 0.80), "wheel_r": 0.082,
    },
    "hatch": {
        "body": [(0.03, 0.64), (0.04, 0.30), (0.08, 0.17), (0.17, 0.12), (0.55, 0.12), (0.66, 0.20), (0.78, 0.40),
                 (0.93, 0.46), (0.98, 0.54), (0.985, 0.67), (0.95, 0.74), (0.05, 0.74)],
        "glass": [[(0.08, 0.40), (0.10, 0.22), (0.18, 0.17), (0.36, 0.17), (0.36, 0.40)],
                  [(0.38, 0.40), (0.38, 0.17), (0.53, 0.17), (0.63, 0.23), (0.73, 0.40)]],
        "wheels": (0.20, 0.79), "wheel_r": 0.085,
    },
    "suv": {
        "body": [(0.02, 0.66), (0.025, 0.30), (0.06, 0.13), (0.14, 0.08), (0.60, 0.08), (0.70, 0.14), (0.80, 0.36),
                 (0.95, 0.42), (0.985, 0.50), (0.99, 0.70), (0.96, 0.76), (0.04, 0.76)],
        "glass": [[(0.07, 0.36), (0.085, 0.17), (0.15, 0.13), (0.33, 0.13), (0.33, 0.36)],
                  [(0.35, 0.36), (0.35, 0.13), (0.50, 0.13), (0.50, 0.36)],
                  [(0.52, 0.36), (0.52, 0.13), (0.59, 0.13), (0.67, 0.18), (0.75, 0.36)]],
        "wheels": (0.19, 0.80), "wheel_r": 0.092,
    },
    "van": {
        "body": [(0.02, 0.70), (0.02, 0.12), (0.05, 0.06), (0.74, 0.06), (0.82, 0.12), (0.93, 0.36), (0.985, 0.44),
                 (0.99, 0.72), (0.96, 0.78), (0.04, 0.78)],
        "glass": [[(0.06, 0.36), (0.06, 0.12), (0.30, 0.12), (0.30, 0.36)],
                  [(0.32, 0.36), (0.32, 0.12), (0.56, 0.12), (0.56, 0.36)],
                  [(0.58, 0.36), (0.58, 0.12), (0.76, 0.12), (0.81, 0.17), (0.89, 0.36)]],
        "wheels": (0.18, 0.80), "wheel_r": 0.085,
    },
}


def _draw_car(img: Image.Image, box: tuple[int, int, int, int], color, kind: str):
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    pt = lambda p: (x0 + p[0] * w, y0 + p[1] * h)
    shape = SHAPES[kind]
    r = shape["wheel_r"] * w
    wheel_y = y0 + 0.76 * h

    # тень под машиной
    shadow = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(shadow).ellipse((x0 + 0.02 * w, wheel_y + r * 0.55, x1 - 0.02 * w, wheel_y + r * 1.25),
                                   fill=(0, 0, 0, 120))
    img.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(14 * S)))

    d = ImageDraw.Draw(img)
    outline = _shade(color, -0.45) if sum(color) > 200 else _shade(color, 0.45)
    # арки колёс (вырезы в кузове — тёмным)
    body = [pt(p) for p in shape["body"]]
    d.polygon(body, fill=color, outline=outline, width=3 * S)
    # нижний молдинг и блик по борту
    d.line([pt((0.06, 0.60)), pt((0.95, 0.60))], fill=_shade(color, -0.18), width=4 * S)
    d.line([pt((0.08, 0.50)), pt((0.93, 0.50))], fill=_shade(color, 0.35), width=3 * S)
    # стёкла
    for g in shape["glass"]:
        d.polygon([pt(p) for p in g], fill=(44, 62, 88), outline=(25, 35, 52))
        gx = [pt(p)[0] for p in g]
        gy = [pt(p)[1] for p in g]
        d.line([(min(gx) + 0.25 * (max(gx) - min(gx)), max(gy) - 4 * S),
                (min(gx) + 0.55 * (max(gx) - min(gx)), min(gy) + 6 * S)], fill=(120, 150, 190), width=5 * S)
    # фара и фонарь
    d.rounded_rectangle([pt((0.93, 0.47)), pt((0.985, 0.53))], radius=6 * S, fill=(255, 244, 200))
    d.rounded_rectangle([pt((0.025, 0.48)), pt((0.055, 0.55))], radius=5 * S, fill=(210, 40, 40))
    # ручки дверей
    for hx in (0.40, 0.60) if kind != "van" else (0.28, 0.70):
        d.rounded_rectangle([pt((hx, 0.455)), pt((hx + 0.045, 0.475))], radius=3 * S, fill=_shade(color, -0.3))
    # колёса
    for wx in shape["wheels"]:
        cx, cy = x0 + wx * w, wheel_y
        d.pieslice((cx - r * 1.18, cy - r * 1.18, cx + r * 1.18, cy + r * 1.18), 180, 360, fill=(22, 24, 28))
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(28, 30, 34))
        d.ellipse((cx - r * 0.62, cy - r * 0.62, cx + r * 0.62, cy + r * 0.62), fill=(190, 196, 204))
        d.ellipse((cx - r * 0.5, cy - r * 0.5, cx + r * 0.5, cy + r * 0.5), fill=(150, 158, 168))
        d.ellipse((cx - r * 0.14, cy - r * 0.14, cx + r * 0.14, cy + r * 0.14), fill=(90, 96, 104))


def _fit(d: ImageDraw.ImageDraw, text: str, size: int, max_w: int, bold=True):
    while size > 14:
        f = _font(size, bold)
        if d.textlength(text, font=f) <= max_w:
            return f
        size -= 2
    return _font(size, bold)


def render(car: dict, lang: str = "uz", bare: bool = False) -> Image.Image:
    img = Image.new("RGBA", (W * S, H * S))
    d = ImageDraw.Draw(img)
    # фон: синий градиент фирменных цветов
    top, bottom = (14, 47, 112), (32, 108, 224)
    for y in range(H * S):
        k = y / (H * S)
        d.line([(0, y), (W * S, y)], fill=tuple(int(top[i] + (bottom[i] - top[i]) * k) for i in range(3)))
    # пол
    floor = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(floor).ellipse((-100 * S, 360 * S, (W + 100) * S, 620 * S), fill=(255, 255, 255, 40))
    img.alpha_composite(floor.filter(ImageFilter.GaussianBlur(30 * S)))

    color, kind = body_color(car), body_type(car)
    if bare:  # для витрины в приложении: только машина, справа и повыше (слева будет подпись)
        _draw_car(img, (250 * S, 120 * S, 790 * S, 345 * S), color, kind)
        return img.resize((W, H), Image.LANCZOS).convert("RGB")
    _draw_car(img, (90 * S, 150 * S, 710 * S, 410 * S), color, kind)

    d = ImageDraw.Draw(img)
    name = (car.get("name") or "").strip() or "RentCar"
    d.text((36 * S, 30 * S), name, font=_fit(d, name, 38, (W - 72) * S), fill=(255, 255, 255))
    # строка под названием: коробка и цена
    bits = []
    tr_ = {"auto": {"ru": "Автомат", "uz": "Avtomat"}, "manual": {"ru": "Механика", "uz": "Mexanika"}}
    if car.get("transmission") in tr_:
        bits.append(tr_[car["transmission"]][lang if lang in ("ru", "uz") else "uz"])
    if car.get("price_per_day"):
        bits.append(f"${car['price_per_day']} / " + ("сутки" if lang == "ru" else "kun"))
    elif car.get("price_per_month"):
        bits.append(f"${car['price_per_month']} / " + ("мес." if lang == "ru" else "oy"))
    if bits:
        d.text((38 * S, 84 * S), "  ·  ".join(bits), font=_font(22, False), fill=(205, 222, 250))

    # госномер в стиле узбекского номера
    plate = (car.get("plate") or "").strip().upper()
    if plate:
        f = _font(24)
        tw = d.textlength(plate, font=f)
        px1, py1 = (W - 36) * S, (H - 34) * S
        px0, py0 = px1 - tw - 70 * S, py1 - 46 * S
        d.rounded_rectangle((px0, py0, px1, py1), radius=8 * S, fill=(255, 255, 255), outline=(20, 20, 20), width=3 * S)
        d.rectangle((px0 + 8 * S, py0 + 8 * S, px0 + 30 * S, py1 - 8 * S), fill=(30, 120, 220))
        d.text((px0 + 44 * S, (py0 + py1) / 2), plate, font=f, fill=(15, 15, 15), anchor="lm")

    # пометка, что это не фото
    note = "Иллюстрация · фото скоро" if lang == "ru" else "Namunaviy rasm · surat tez orada"
    f = _font(17, False)
    nw = d.textlength(note, font=f)
    d.rounded_rectangle((36 * S, (H - 76) * S, 36 * S + nw + 28 * S, (H - 40) * S), radius=18 * S, fill=(0, 0, 0, 90))
    d.text((50 * S, (H - 58) * S), note, font=f, fill=(230, 238, 255), anchor="lm")

    return img.resize((W, H), Image.LANCZOS).convert("RGB")


def _key(car: dict, lang: str) -> str:
    fields = [VERSION, lang] + [str(car.get(k) or "") for k in
                                ("name", "description", "plate", "transmission", "price_per_day", "price_per_month",
                                 "color")]
    return hashlib.sha1("|".join(fields).encode()).hexdigest()[:12]


def generated_path(car: dict, lang: str = "uz", bare: bool = False) -> str:
    """Путь к картинке (рисуется один раз и хранится, пока данные карточки не изменятся)."""
    os.makedirs(GEN_DIR, exist_ok=True)
    kind = "bare" if bare else lang
    path = os.path.join(GEN_DIR, f"car_{car['id']}_{kind}_{_key(car, 'bare' if bare else lang)}.jpg")
    if not os.path.exists(path):
        for old in os.listdir(GEN_DIR):  # старые варианты этой машины
            if re.match(rf"car_{car['id']}_{kind}_", old):
                try:
                    os.remove(os.path.join(GEN_DIR, old))
                except OSError:
                    pass
        render(car, lang, bare).save(path, "JPEG", quality=88)
    return path


MAX_SIDE, QUALITY = 1280, 82  # фото машин: достаточно для телефона, весит ~150–300 КБ


def shrink_photo(path: str) -> None:
    """Уменьшить загруженное фото на месте (с камеры телефона приходят 3–8 МБ)."""
    from PIL import ImageOps
    try:
        with Image.open(path) as im:
            im = ImageOps.exif_transpose(im)
            big = max(im.size) > MAX_SIDE or os.path.getsize(path) > 400_000
            if not big:
                return
            im.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)
            im.convert("RGB").save(path + ".tmp", "JPEG", quality=QUALITY, optimize=True, progressive=True)
        os.replace(path + ".tmp", path)
    except Exception:
        logging.exception("Не удалось уменьшить фото %s", path)


def light_photo(path: str) -> str:
    """Лёгкая копия большого фото (для старых фото, загруженных до уменьшения)."""
    try:
        if os.path.getsize(path) <= 400_000:
            return path
        st = os.stat(path)
        os.makedirs(GEN_DIR, exist_ok=True)
        out = os.path.join(GEN_DIR, f"light_{hashlib.sha1(f'{path}|{st.st_mtime_ns}'.encode()).hexdigest()[:12]}.jpg")
        if not os.path.exists(out):
            from PIL import ImageOps
            with Image.open(path) as im:
                im = ImageOps.exif_transpose(im)
                im.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)
                im.convert("RGB").save(out, "JPEG", quality=QUALITY, optimize=True, progressive=True)
        return out
    except Exception:
        logging.exception("Не удалось сделать лёгкую копию %s", path)
        return path


THUMB_SIZES = (240, 480, 960)


def thumb(path: str, width: int) -> str:
    """Уменьшенная копия для приложения: список машин, витрина. Хранится, пока файл не изменится."""
    try:
        st = os.stat(path)
        os.makedirs(GEN_DIR, exist_ok=True)
        out = os.path.join(GEN_DIR, f"th{width}_{hashlib.sha1(f'{path}|{st.st_mtime_ns}'.encode()).hexdigest()[:12]}.jpg")
        if not os.path.exists(out):
            from PIL import ImageOps
            with Image.open(path) as im:
                im = ImageOps.exif_transpose(im)
                if im.width <= width:
                    return path
                im.thumbnail((width, width * 2), Image.LANCZOS)
                im.convert("RGB").save(out, "JPEG", quality=80, optimize=True, progressive=True)
        return out
    except Exception:
        logging.exception("Не удалось сделать миниатюру %s", path)
        return path


def version(path: str) -> int:
    """Версия файла для адреса картинки: меняется, когда файл заменили."""
    try:
        return int(os.stat(path).st_mtime)
    except OSError:
        return 0


def car_image(car: dict, lang: str = "uz") -> tuple[str, bool]:
    """(путь к картинке, сгенерирована ли она). Настоящее фото — в приоритете."""
    if car.get("photo") and os.path.exists(car["photo"]):
        return light_photo(car["photo"]), False
    try:
        return generated_path(car, lang), True
    except Exception:
        logging.exception("Не удалось нарисовать картинку машины #%s", car.get("id"))
        return "", True
