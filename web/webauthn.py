"""Вход по отпечатку / Face ID в браузере (WebAuthn, «ключ доступа»).

Работает в Safari на iPhone и в Chrome на Android. Телефон хранит закрытый
ключ и подписывает задание сервера только после отпечатка или лица;
сервер хранит открытый ключ и проверяет подпись (ECDSA P-256, без внешних библиотек).
"""
import base64
import hashlib
import json
import secrets
import time

# Кривая P-256
_P = 0xFFFFFFFF00000001000000000000000000000000FFFFFFFFFFFFFFFFFFFFFFFF
_A = _P - 3
_B = 0x5AC635D8AA3A93E7B3EBBD55769886BC651D06B0CC53B0F63BCE3C3E27D2604B
_N = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
_G = (0x6B17D1F2E12C4247F8BCE6E563A440F277037D812DEB33A0F4A13945D898C296,
      0x4FE342E2FE1A7F9B8EE7EB4A7C0F9E162BCE33576B315ECECBB6406837BF51F5)

CHALLENGE_TTL = 120
_challenges: dict[tuple[int, str], tuple[bytes, float]] = {}


def b64d(s: str) -> bytes:
    s = str(s)
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def b64e(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


# ---------- задания (challenge) ----------
def new_challenge(session_id: int, kind: str) -> str:
    now = time.time()
    for k in [k for k, (_, t) in _challenges.items() if t < now]:
        _challenges.pop(k, None)
    ch = secrets.token_bytes(32)
    _challenges[(session_id, kind)] = (ch, now + CHALLENGE_TTL)
    return b64e(ch)


def take_challenge(session_id: int, kind: str) -> bytes | None:
    item = _challenges.pop((session_id, kind), None)
    if not item or item[1] < time.time():
        return None
    return item[0]


# ---------- эллиптическая кривая ----------
def _inv(x: int, m: int) -> int:
    return pow(x, -1, m)


def _add(p, q):
    if p is None:
        return q
    if q is None:
        return p
    if p[0] == q[0] and (p[1] + q[1]) % _P == 0:
        return None
    if p == q:
        lam = (3 * p[0] * p[0] + _A) * _inv(2 * p[1], _P) % _P
    else:
        lam = (q[1] - p[1]) * _inv(q[0] - p[0], _P) % _P
    x = (lam * lam - p[0] - q[0]) % _P
    return x, (lam * (p[0] - x) - p[1]) % _P


def _mul(k: int, p):
    r = None
    while k:
        if k & 1:
            r = _add(r, p)
        p = _add(p, p)
        k >>= 1
    return r


def _on_curve(pt) -> bool:
    x, y = pt
    return 0 <= x < _P and 0 <= y < _P and (y * y - (x * x * x + _A * x + _B)) % _P == 0


def _der_sig(sig: bytes) -> tuple[int, int]:
    """ECDSA-подпись в DER: SEQUENCE { INTEGER r, INTEGER s }."""
    if len(sig) < 8 or sig[0] != 0x30:
        raise ValueError("bad sig")
    i = 2 if sig[1] < 0x80 else 2 + (sig[1] & 0x7F)
    out = []
    for _ in range(2):
        if sig[i] != 0x02:
            raise ValueError("bad sig")
        ln = sig[i + 1]
        out.append(int.from_bytes(sig[i + 2:i + 2 + ln], "big"))
        i += 2 + ln
    return out[0], out[1]


def verify_es256(pub_xy: bytes, data: bytes, sig_der: bytes) -> bool:
    try:
        if len(pub_xy) != 64:
            return False
        q = (int.from_bytes(pub_xy[:32], "big"), int.from_bytes(pub_xy[32:], "big"))
        if not _on_curve(q):
            return False
        r, s = _der_sig(sig_der)
        if not (1 <= r < _N and 1 <= s < _N):
            return False
        e = int.from_bytes(hashlib.sha256(data).digest(), "big")
        w = _inv(s, _N)
        pt = _add(_mul(e * w % _N, _G), _mul(r * w % _N, q))
        return pt is not None and pt[0] % _N == r
    except Exception:
        return False


def pub_from_spki(spki: bytes) -> bytes:
    """Открытый ключ P-256 из SubjectPublicKeyInfo (как отдаёт response.getPublicKey())."""
    ec_oid = bytes.fromhex("2a8648ce3d0201")      # id-ecPublicKey
    p256_oid = bytes.fromhex("2a8648ce3d030107")  # prime256v1
    if ec_oid not in spki or p256_oid not in spki or len(spki) < 65 or spki[-65] != 0x04:
        raise ValueError("not p256")
    return spki[-64:]


# ---------- проверка ответов браузера ----------
def _client_data(raw: bytes, typ: str, challenge: bytes, origin: str) -> None:
    cd = json.loads(raw.decode())
    if cd.get("type") != typ:
        raise ValueError("type")
    if b64d(cd.get("challenge", "")) != challenge:
        raise ValueError("challenge")
    if cd.get("origin") != origin:
        raise ValueError("origin")


def _auth_data(ad: bytes, rp_id: str) -> tuple[int, int]:
    if len(ad) < 37 or ad[:32] != hashlib.sha256(rp_id.encode()).digest():
        raise ValueError("rp")
    flags = ad[32]
    if not flags & 0x01 or not flags & 0x04:  # пользователь присутствует и подтвердил себя
        raise ValueError("uv")
    return flags, int.from_bytes(ad[33:37], "big")


def check_registration(resp: dict, challenge: bytes, origin: str, rp_id: str) -> tuple[str, bytes]:
    """Возвращает (id ключа, открытый ключ x||y)."""
    _client_data(b64d(resp["clientDataJSON"]), "webauthn.create", challenge, origin)
    if int(resp.get("alg", -7)) != -7:
        raise ValueError("alg")
    pub = pub_from_spki(b64d(resp["publicKey"]))
    ad = b64d(resp["authenticatorData"])
    _auth_data(ad, rp_id)
    cred_id = str(resp["id"])
    if not cred_id or len(cred_id) > 1400:
        raise ValueError("id")
    return cred_id, pub


def check_assertion(resp: dict, challenge: bytes, origin: str, rp_id: str,
                    cred_id: str, pub: bytes, old_count: int) -> int:
    """Проверяет вход. Возвращает новый счётчик подписей."""
    if str(resp.get("id")) != cred_id:
        raise ValueError("cred")
    raw_cd = b64d(resp["clientDataJSON"])
    _client_data(raw_cd, "webauthn.get", challenge, origin)
    ad = b64d(resp["authenticatorData"])
    _, count = _auth_data(ad, rp_id)
    if not verify_es256(pub, ad + hashlib.sha256(raw_cd).digest(), b64d(resp["signature"])):
        raise ValueError("sig")
    if count and old_count and count <= old_count:
        raise ValueError("counter")  # ключ скопирован?
    return count
