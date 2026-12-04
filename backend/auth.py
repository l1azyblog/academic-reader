import hashlib
import hmac
import secrets
import time

from fastapi import Cookie, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from db import get_db
import os

COOKIE_SECURE = os.getenv("COOKIE_SECURE") == "1"   # serverda 1, localhost'da 0

ITERATIONS = 200_000           # parolni shifrlash kuchi
SESSION_DAYS = 30              # kirish necha kun amal qiladi
bearer = HTTPBearer(auto_error=False)


# ---------- Parollar ----------
def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERATIONS)
    return f"{salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    salt_hex, digest_hex = stored.split("$")
    check = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt_hex), ITERATIONS)
    return hmac.compare_digest(check.hex(), digest_hex)


# ---------- Foydalanuvchilar ----------
def register_user(email: str, password: str) -> int:
    email = email.strip().lower()
    with get_db() as db:
        if db.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
            raise HTTPException(400, "Bu email allaqachon ro'yxatdan o'tgan")
        cur = db.execute(
            "INSERT INTO users (email, password_hash, created) VALUES (?, ?, ?)",
            (email, hash_password(password), time.time()),
        )
        user_id = cur.lastrowid
        if user_id is None:
                    raise HTTPException(500, "Foydalanuvchini yaratib bo'lmadi")
        # Har bir yangi foydalanuvchiga bitta boshlang'ich daftar
        db.execute(
            "INSERT INTO notebooks (user_id, name, created) VALUES (?, ?, ?)",
            (user_id, "Umumiy", time.time()),
        )
        return user_id


def login_user(email: str, password: str) -> str:
    email = email.strip().lower()
    with get_db() as db:
        user = db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        if not user or not verify_password(password, user["password_hash"]):
            raise HTTPException(401, "Email yoki parol noto'g'ri")
        token = secrets.token_urlsafe(32)
        db.execute(
            "INSERT INTO sessions (token, user_id, created) VALUES (?, ?, ?)",
            (token, user["id"], time.time()),
        )
        return token


def logout_user(token: str):
    with get_db() as db:
        db.execute("DELETE FROM sessions WHERE token = ?", (token,))


# ---------- Kim kirganini aniqlash ----------
def get_token(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
    token: str | None = Cookie(None),
) -> str:
    """Kengaytma tokenni 'Authorization: Bearer ...' sarlavhasida yuboradi,
    sayt esa cookie orqali. Ikkalasi ham qabul qilinadi."""
    value = creds.credentials if creds else token
    if not value:
        raise HTTPException(401, "Avval tizimga kiring")
    return value


def current_user(token: str = Depends(get_token)) -> int:
    with get_db() as db:
        row = db.execute(
            "SELECT user_id, created FROM sessions WHERE token = ?", (token,)
        ).fetchone()
        if not row:
            raise HTTPException(401, "Qaytadan kiring")
        if time.time() - row["created"] > SESSION_DAYS * 86400:
            db.execute("DELETE FROM sessions WHERE token = ?", (token,))
            raise HTTPException(401, "Kirish muddati tugadi, qaytadan kiring")
        return row["user_id"]

def set_login_cookie(response, token: str):
    response.set_cookie(
        "token", token, httponly=True, samesite="lax",
        secure=COOKIE_SECURE, max_age=SESSION_DAYS * 86400,
    )
