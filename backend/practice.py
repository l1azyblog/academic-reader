"""Takrorlash sahifalari: kartochkalar (SM-2) va testlar."""
import time

from fastapi import APIRouter, Cookie, Form, Request

import quiz as quizlib
import srs
from db import get_db
from pages import page_user, redirect, templates

router = APIRouter(include_in_schema=False)


def own_notebook(user_id: int, notebook_id: int | None):
    if not notebook_id:
        return None
    with get_db() as db:
        return db.execute(
            "SELECT id, name FROM notebooks WHERE id = ? AND user_id = ?", (notebook_id, user_id)
        ).fetchone()


# ---------- Umumiy sahifa ----------
@router.get("/practice")
def practice_home(request: Request, token: str | None = Cookie(None)):
    user_id = page_user(token)
    if not user_id:
        return redirect("/login")
    with get_db() as db:
        notebooks = db.execute(
            """SELECT n.id, n.name, COUNT(i.id) AS total,
                      COALESCE(SUM(r.due <= ?), 0) AS due
               FROM notebooks n
               LEFT JOIN items i ON i.notebook_id = n.id
               LEFT JOIN reviews r ON r.item_id = i.id
               WHERE n.user_id = ?
               GROUP BY n.id ORDER BY n.created DESC""",
            (time.time(), user_id),
        ).fetchall()
    return templates.TemplateResponse(request, "practice.html", {
        "user": user_id,
        "notebooks": notebooks,
        "total": sum(n["total"] for n in notebooks),
        "due": sum(n["due"] for n in notebooks),
    })


# ---------- Kartochkalar ----------
@router.get("/practice/cards")
def cards_page(request: Request, notebook: int | None = None, token: str | None = Cookie(None)):
    user_id = page_user(token)
    if not user_id:
        return redirect("/login")
    nb = own_notebook(user_id, notebook)
    if notebook and not nb:
        return redirect("/practice")
    nb_id = nb["id"] if nb else None

    card = srs.next_card(user_id, nb_id)
    ctx = {"user": user_id, "notebook": nb, "card": card,
           "left": srs.due_count(user_id, nb_id), "grades": srs.GRADES}
    if card:
        ctx["word"] = quizlib.word_data(card)
        ctx["previews"] = srs.previews(card)
    else:
        nxt = srs.next_due(user_id, nb_id)
        ctx["next_wait"] = srs.fmt_wait(nxt - time.time()) if nxt else None
    return templates.TemplateResponse(request, "cards.html", ctx)


@router.post("/practice/cards/{item_id}")
def cards_grade(item_id: int, grade: str = Form(...), notebook: str = Form(""),
                token: str | None = Cookie(None)):
    user_id = page_user(token)
    if not user_id:
        return redirect("/login")
    if grade in srs.QUALITY:
        srs.review(user_id, item_id, srs.QUALITY[grade])
    return redirect("/practice/cards" + (f"?notebook={notebook}" if notebook.isdigit() else ""))


# ---------- Test ----------
@router.get("/practice/quiz")
def quiz_page(request: Request, notebook: int | None = None, token: str | None = Cookie(None)):
    user_id = page_user(token)
    if not user_id:
        return redirect("/login")
    nb = own_notebook(user_id, notebook)
    if notebook and not nb:
        return redirect("/practice")

    built = quizlib.build_quiz(user_id, nb["id"] if nb else None)
    ctx = {"user": user_id, "notebook": nb, "quiz_id": None, "questions": []}
    if built:
        quiz_id, questions = built
        ctx.update(quiz_id=quiz_id, questions=quizlib.question_views(user_id, questions))
    return templates.TemplateResponse(request, "quiz.html", ctx)


@router.post("/practice/quiz")
async def quiz_submit(request: Request, token: str | None = Cookie(None)):
    user_id = page_user(token)
    if not user_id:
        return redirect("/login")
    form = await request.form()
    answers = {
        int(k[1:]): int(v)
        for k, v in form.items()
        if k.startswith("q") and k[1:].isdigit() and str(v).isdigit()
    }
    result = quizlib.grade_quiz(user_id, str(form.get("quiz_id", "")), answers)
    if result is None:  # muddati o'tgan yoki allaqachon baholangan test
        return redirect("/practice")
    return templates.TemplateResponse(request, "quiz_result.html", {"user": user_id, **result})
