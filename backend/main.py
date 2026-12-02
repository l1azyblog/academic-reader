import time
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from auth import current_user, get_token, login_user, logout_user, register_user
from db import get_db, init_db
from dictionary import define_word

from pages import router as pages_router



init_db()
app = FastAPI(title="Academic Reader API")

# Kengaytmadan keladigan so'rovlarga ruxsat
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"chrome-extension://.*",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------- Kiruvchi ma'lumot shakllari ----------
class Credentials(BaseModel):
    email: str = Field(min_length=5, max_length=254)
    password: str = Field(min_length=8, max_length=128)


class LookupIn(BaseModel):
    text: str = Field(min_length=1, max_length=64)


class NotebookIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)


class ItemIn(BaseModel):
    notebook_id: int
    kind: Literal["word", "sentence"]
    text: str = Field(min_length=1, max_length=2000)
    meaning: str = Field(min_length=1, max_length=20000)   # so'z uchun: JSON matn
    context: str | None = Field(None, max_length=2000)
    source_url: str | None = Field(None, max_length=2000)


# ---------- Yordamchi ----------
def own_notebook(db, notebook_id: int, user_id: int):
    nb = db.execute(
        "SELECT * FROM notebooks WHERE id = ? AND user_id = ?", (notebook_id, user_id)
    ).fetchone()
    if not nb:
        raise HTTPException(404, "Daftar topilmadi")
    return nb


def set_login_cookie(response: Response, token: str):
    response.set_cookie("token", token, httponly=True, samesite="lax", max_age=30 * 86400)


# ---------- Kirish ----------
@app.post("/api/register")
def register(data: Credentials, response: Response):
    register_user(data.email, data.password)
    token = login_user(data.email, data.password)       # darhol kirgizib qo'yamiz
    set_login_cookie(response, token)
    return {"token": token}


@app.post("/api/login")
def login(data: Credentials, response: Response):
    token = login_user(data.email, data.password)
    set_login_cookie(response, token)
    return {"token": token}


@app.post("/api/logout")
def logout(response: Response, token: str = Depends(get_token)):
    logout_user(token)
    response.delete_cookie("token")
    return {"ok": True}


@app.get("/api/me")
def me(user_id: int = Depends(current_user)):
    with get_db() as db:
        u = db.execute("SELECT id, email, created FROM users WHERE id = ?", (user_id,)).fetchone()
        return dict(u)


# ---------- So'z ma'nosi ----------
@app.post("/api/lookup")
async def lookup(data: LookupIn):
    text = data.text.strip()
    if " " in text:
        raise HTTPException(400, "Gaplar kengaytmada AI orqali izohlanadi")
    return await define_word(text)


# ---------- Daftarlar ----------
@app.get("/api/notebooks")
def list_notebooks(user_id: int = Depends(current_user)):
    with get_db() as db:
        rows = db.execute(
            """SELECT n.id, n.name, n.created, COUNT(i.id) AS item_count
               FROM notebooks n LEFT JOIN items i ON i.notebook_id = n.id
               WHERE n.user_id = ?
               GROUP BY n.id ORDER BY n.created DESC""",
            (user_id,),
        ).fetchall()
        return [dict(r) for r in rows]


@app.post("/api/notebooks")
def create_notebook(data: NotebookIn, user_id: int = Depends(current_user)):
    with get_db() as db:
        cur = db.execute(
            "INSERT INTO notebooks (user_id, name, created) VALUES (?, ?, ?)",
            (user_id, data.name.strip(), time.time()),
        )
        return {"id": cur.lastrowid, "name": data.name.strip()}


@app.delete("/api/notebooks/{notebook_id}")
def delete_notebook(notebook_id: int, user_id: int = Depends(current_user)):
    with get_db() as db:
        own_notebook(db, notebook_id, user_id)
        db.execute("DELETE FROM notebooks WHERE id = ?", (notebook_id,))
        return {"ok": True}


@app.get("/api/notebooks/{notebook_id}/items")
def notebook_items(notebook_id: int, user_id: int = Depends(current_user)):
    with get_db() as db:
        own_notebook(db, notebook_id, user_id)
        rows = db.execute(
            "SELECT * FROM items WHERE notebook_id = ? ORDER BY created DESC", (notebook_id,)
        ).fetchall()
        return [dict(r) for r in rows]


# ---------- Saqlangan so'z va gaplar ----------
@app.post("/api/items")
def save_item(data: ItemIn, user_id: int = Depends(current_user)):
    now = time.time()
    with get_db() as db:
        own_notebook(db, data.notebook_id, user_id)
        cur = db.execute(
            """INSERT INTO items (user_id, notebook_id, kind, text, meaning, context, source_url, created)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (user_id, data.notebook_id, data.kind, data.text.strip(),
             data.meaning, data.context, data.source_url, now),
        )
        item_id = cur.lastrowid
        db.execute("INSERT INTO reviews (item_id, due) VALUES (?, ?)", (item_id, now))
        return {"id": item_id}


@app.get("/api/items/{item_id}")
def get_item(item_id: int, user_id: int = Depends(current_user)):
    with get_db() as db:
        row = db.execute(
            "SELECT * FROM items WHERE id = ? AND user_id = ?", (item_id, user_id)
        ).fetchone()
        if not row:
            raise HTTPException(404, "Topilmadi")
        return dict(row)


@app.delete("/api/items/{item_id}")
def delete_item(item_id: int, user_id: int = Depends(current_user)):
    with get_db() as db:
        cur = db.execute("DELETE FROM items WHERE id = ? AND user_id = ?", (item_id, user_id))
        if cur.rowcount == 0:
            raise HTTPException(404, "Topilmadi")
        return {"ok": True}


# ---------- Ma'lumotlarni yuklab olish (foydalanuvchiga egalik) ----------
@app.get("/api/export")
def export_data(user_id: int = Depends(current_user)):
    with get_db() as db:
        notebooks = [dict(r) for r in db.execute(
            "SELECT * FROM notebooks WHERE user_id = ?", (user_id,))]
        items = [dict(r) for r in db.execute(
            "SELECT * FROM items WHERE user_id = ?", (user_id,))]
        return {"exported_at": time.time(), "notebooks": notebooks, "items": items}

app.include_router(pages_router)
