import json
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Cookie, Form, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from auth import current_user, login_user, logout_user, register_user
from db import get_db

router = APIRouter(include_in_schema=False)
templates = Jinja2Templates(directory=Path(__file__).parent / "templates")
templates.env.filters["date"] = lambda ts: datetime.fromtimestamp(ts).strftime("%d.%m.%Y")

COOKIE_AGE = 30 * 86400


# ---------- Yordamchilar ----------
def page_user(token: str | None) -> int | None:
    """Sahifalar uchun: kirgan bo'lsa user_id, aks holda None."""
    if not token:
        return None
    try:
        return current_user(token)
    except HTTPException:
        return None


def redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


def login_and_redirect(token: str) -> RedirectResponse:
    resp = redirect("/notebooks")
    resp.set_cookie("token", token, httponly=True, samesite="lax", max_age=COOKIE_AGE)
    return resp


def auth_page(request: Request, mode: str, error: str | None = None, email: str = ""):
    return templates.TemplateResponse(
        request, "auth.html",
        {"mode": mode, "error": error, "email": email},
        status_code=400 if error else 200,
    )


# ---------- Bosh sahifa ----------
@router.get("/")
def home(token: str | None = Cookie(None)):
    return redirect("/notebooks" if page_user(token) else "/login")


# ---------- Kirish / Ro'yxatdan o'tish ----------
@router.get("/login")
def login_page(request: Request, token: str | None = Cookie(None)):
    if page_user(token):
        return redirect("/notebooks")
    return auth_page(request, "login")


@router.post("/login")
def login_submit(request: Request, email: str = Form(...), password: str = Form(...)):
    try:
        token = login_user(email, password)
    except HTTPException as e:
        return auth_page(request, "login", e.detail, email)
    return login_and_redirect(token)


@router.get("/register")
def register_page(request: Request, token: str | None = Cookie(None)):
    if page_user(token):
        return redirect("/notebooks")
    return auth_page(request, "register")


@router.post("/register")
def register_submit(request: Request, email: str = Form(...), password: str = Form(...)):
    error = None
    if "@" not in email or len(email) < 5:
        error = "Email noto'g'ri kiritildi"
    elif len(password) < 8:
        error = "Parol kamida 8 belgidan iborat bo'lishi kerak"
    else:
        try:
            register_user(email, password)
        except HTTPException as e:
            error = e.detail
    if error:
        return auth_page(request, "register", error, email)
    return login_and_redirect(login_user(email, password))


@router.post("/logout")
def logout(token: str | None = Cookie(None)):
    if token:
        logout_user(token)
    resp = redirect("/login")
    resp.delete_cookie("token")
    return resp


# ---------- Daftarlar ----------
@router.get("/notebooks")
def notebooks_page(request: Request, token: str | None = Cookie(None)):
    user_id = page_user(token)
    if not user_id:
        return redirect("/login")
    with get_db() as db:
        notebooks = db.execute(
            """SELECT n.id, n.name, n.created, COUNT(i.id) AS item_count
               FROM notebooks n LEFT JOIN items i ON i.notebook_id = n.id
               WHERE n.user_id = ? GROUP BY n.id ORDER BY n.created DESC""",
            (user_id,),
        ).fetchall()
    return templates.TemplateResponse(
        request, "notebooks.html", {"user": user_id, "notebooks": notebooks}
    )


@router.post("/notebooks")
def create_notebook(name: str = Form(...), token: str | None = Cookie(None)):
    user_id = page_user(token)
    if not user_id:
        return redirect("/login")
    name = name.strip()[:100]
    if name:
        with get_db() as db:
            db.execute(
                "INSERT INTO notebooks (user_id, name, created) VALUES (?, ?, strftime('%s','now'))",
                (user_id, name),
            )
    return redirect("/notebooks")


@router.get("/notebooks/{notebook_id}")
def notebook_page(request: Request, notebook_id: int, token: str | None = Cookie(None)):
    user_id = page_user(token)
    if not user_id:
        return redirect("/login")
    with get_db() as db:
        notebook = db.execute(
            "SELECT * FROM notebooks WHERE id = ? AND user_id = ?", (notebook_id, user_id)
        ).fetchone()
        if not notebook:
            return redirect("/notebooks")
        items = db.execute(
            "SELECT * FROM items WHERE notebook_id = ? ORDER BY created DESC", (notebook_id,)
        ).fetchall()
    return templates.TemplateResponse(
        request, "notebook.html", {"user": user_id, "notebook": notebook, "items": items}
    )


@router.post("/notebooks/{notebook_id}/delete")
def delete_notebook(notebook_id: int, token: str | None = Cookie(None)):
    user_id = page_user(token)
    if not user_id:
        return redirect("/login")
    with get_db() as db:
        db.execute("DELETE FROM notebooks WHERE id = ? AND user_id = ?", (notebook_id, user_id))
    return redirect("/notebooks")


# ---------- Batafsil ko'rish (View More) ----------
@router.get("/item/{item_id}")
def item_page(request: Request, item_id: int, token: str | None = Cookie(None)):
    user_id = page_user(token)
    if not user_id:
        return redirect("/login")
    with get_db() as db:
        item = db.execute(
            """SELECT i.*, n.name AS notebook_name FROM items i
               JOIN notebooks n ON n.id = i.notebook_id
               WHERE i.id = ? AND i.user_id = ?""",
            (item_id, user_id),
        ).fetchone()
        if not item:
            return redirect("/notebooks")
        review = db.execute("SELECT due FROM reviews WHERE item_id = ?", (item_id,)).fetchone()

    # So'z uchun ma'no JSON ko'rinishida saqlanadi; AI izohi esa oddiy matn
    word = None
    if item["kind"] == "word":
        try:
            data = json.loads(item["meaning"])
            if isinstance(data, dict) and data.get("found"):
                word = data
        except json.JSONDecodeError:
            pass

    return templates.TemplateResponse(request, "item.html", {
        "user": user_id,
        "item": item,
        "word": word,
        "due": review["due"] if review else None,
    })


@router.post("/item/{item_id}/delete")
def delete_item(item_id: int, token: str | None = Cookie(None)):
    user_id = page_user(token)
    if not user_id:
        return redirect("/login")
    with get_db() as db:
        row = db.execute(
            "SELECT notebook_id FROM items WHERE id = ? AND user_id = ?", (item_id, user_id)
        ).fetchone()
        if not row:
            return redirect("/notebooks")
        db.execute("DELETE FROM items WHERE id = ?", (item_id,))
    return redirect(f"/notebooks/{row['notebook_id']}")


# ---------- Sozlamalar ----------
@router.get("/settings")
def settings_page(request: Request, token: str | None = Cookie(None)):
    user_id = page_user(token)
    if not user_id:
        return redirect("/login")
    with get_db() as db:
        user = db.execute("SELECT email, created FROM users WHERE id = ?", (user_id,)).fetchone()
    return templates.TemplateResponse(
        request, "settings.html", {"user": user_id, "account": user}
    )


@router.get("/export")
def export_file(token: str | None = Cookie(None)):
    user_id = page_user(token)
    if not user_id:
        return redirect("/login")
    with get_db() as db:
        data = {
            "notebooks": [dict(r) for r in db.execute(
                "SELECT * FROM notebooks WHERE user_id = ?", (user_id,))],
            "items": [dict(r) for r in db.execute(
                "SELECT * FROM items WHERE user_id = ?", (user_id,))],
        }
    return JSONResponse(
        data, headers={"Content-Disposition": 'attachment; filename="academic-reader-export.json"'}
    )


@router.post("/account/delete")
def delete_account(token: str | None = Cookie(None)):
    user_id = page_user(token)
    if not user_id:
        return redirect("/login")
    with get_db() as db:
        db.execute("DELETE FROM users WHERE id = ?", (user_id,))   # qolganlari CASCADE bilan o'chadi
    resp = redirect("/register")
    resp.delete_cookie("token")
    return resp
