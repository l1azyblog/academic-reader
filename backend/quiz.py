"""AI'siz testlar: 3 xil savol, variantlar foydalanuvchining o'z yozuvlaridan olinadi."""
import json
import random
import re
import secrets
import time

import srs
from cache import cache_get, cache_set
from db import get_db

QUIZ_SIZE = 10
OPTIONS = 4
BLANK = "_____"

PROMPTS = {
    "meaning_to_word": "Bu qaysi so'zning ma'nosi?",
    "fill_blank": "Bo'sh joyga qaysi so'z mos keladi?",
    "explanation_to_sentence": "Bu izoh qaysi gapga tegishli?",
}


# ---------- Yozuvdan ma'lumot olish ----------
def word_data(item) -> dict | None:
    """So'z yozuvining lug'at JSON'i (found=True bo'lsa)."""
    if item["kind"] != "word":
        return None
    try:
        data = json.loads(item["meaning"])
    except (TypeError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) and data.get("found") else None


def short_meaning(item) -> str:
    data = word_data(item)
    if data:
        for s in data.get("senses") or []:
            if s.get("definition"):
                return s["definition"]
    return item["meaning"]


def _word_re(word: str):
    return re.compile(rf"(?<!\w){re.escape(word)}(?!\w)", re.IGNORECASE)


def mask(text: str, word: str) -> str:
    """Ta'rif ichida so'zning o'zi uchrasa, javobni oshkor qilmaslik uchun yashiramiz."""
    return _word_re(word).sub(BLANK, text)


def blank_context(item) -> str | None:
    ctx = item["context"] or ""
    rx = _word_re(item["text"])
    return rx.sub(BLANK, ctx, count=1) if rx.search(ctx) else None


def label(item) -> str:
    text = item["text"]
    return text if len(text) <= 220 else text[:220] + "…"


# ---------- Test tuzish ----------
def _load_items(user_id: int, notebook_id: int | None):
    sql = """SELECT i.*, COALESCE(r.due, 0) AS due FROM items i
             LEFT JOIN reviews r ON r.item_id = i.id WHERE i.user_id = ?"""
    args = [user_id]
    if notebook_id:
        sql += " AND i.notebook_id = ?"
        args.append(notebook_id)
    with get_db() as db:
        return db.execute(sql, args).fetchall()


def _distractors(item, same: list, k: int) -> list:
    """Bir xil turdagi, matni takrorlanmaydigan noto'g'ri variantlar."""
    seen = {item["text"].strip().lower()}
    out = []
    for o in random.sample(same, len(same)):
        key = o["text"].strip().lower()
        if key not in seen:
            seen.add(key)
            out.append(o)
            if len(out) == k:
                break
    return out


def build_quiz(user_id: int, notebook_id: int | None = None, size: int = QUIZ_SIZE):
    """Test tuzadi va serverda saqlaydi. Natija: (quiz_id, savollar) yoki None."""
    now = time.time()
    items = _load_items(user_id, notebook_id)
    by_kind = {"word": [], "sentence": []}
    for it in items:
        by_kind[it["kind"]].append(it)

    questions = []
    # Avval takrorlash vaqti kelganlar, keyin qolganlari tasodifiy tartibda
    for it in sorted(items, key=lambda i: (i["due"] > now, random.random())):
        others = _distractors(it, by_kind[it["kind"]], OPTIONS - 1)
        if not others:
            continue
        if it["kind"] == "word":
            types = ["meaning_to_word"] + (["fill_blank"] if blank_context(it) else [])
        else:
            types = ["explanation_to_sentence"]
        options = [o["id"] for o in others] + [it["id"]]
        random.shuffle(options)
        questions.append({"item_id": it["id"], "type": random.choice(types), "options": options})
        if len(questions) == size:
            break

    if not questions:
        return None
    random.shuffle(questions)
    quiz_id = secrets.token_urlsafe(16)
    # To'g'ri javoblar HTML'ga chiqmaydi — server tomonda, cache jadvalida turadi
    cache_set(f"quiz:{quiz_id}", {"user_id": user_id, "notebook_id": notebook_id, "questions": questions})
    return quiz_id, questions


def question_views(user_id: int, questions: list) -> list:
    """Shablon uchun savollar: matn, variantlar."""
    ids = {q["item_id"] for q in questions} | {o for q in questions for o in q["options"]}
    with get_db() as db:
        rows = db.execute(
            f"SELECT * FROM items WHERE user_id = ? AND id IN ({','.join('?' * len(ids))})",
            (user_id, *ids),
        ).fetchall()
    items = {r["id"]: r for r in rows}

    views = []
    for q in questions:
        it = items.get(q["item_id"])
        if not it:
            continue  # yozuv o'chirib yuborilgan
        if q["type"] == "fill_blank":
            body = blank_context(it) or mask(short_meaning(it), it["text"])
        elif q["type"] == "meaning_to_word":
            body = mask(short_meaning(it), it["text"])
        else:
            body = it["meaning"]
        views.append({
            "item_id": it["id"],
            "type": q["type"],
            "prompt": PROMPTS[q["type"]],
            "body": body,
            "options": [{"id": o, "label": label(items[o])} for o in q["options"] if o in items],
        })
    return views


# ---------- Baholash ----------
def grade_quiz(user_id: int, quiz_id: str, answers: dict[int, int]):
    key = f"quiz:{quiz_id}"
    quiz = cache_get(key)
    if not quiz or quiz.get("user_id") != user_id:
        return None

    ids = [q["item_id"] for q in quiz["questions"]]
    with get_db() as db:
        db.execute("DELETE FROM cache WHERE key = ?", (key,))  # bitta test bir marta baholanadi
        due = {r["item_id"]: r["due"] for r in db.execute(
            f"SELECT item_id, due FROM reviews WHERE item_id IN ({','.join('?' * len(ids))})", ids)}

    now = time.time()
    results = []
    for v in question_views(user_id, quiz["questions"]):
        chosen = answers.get(v["item_id"])
        correct = chosen == v["item_id"]
        labels = {o["id"]: o["label"] for o in v["options"]}
        results.append({
            **v,
            "correct": correct,
            "chosen_label": labels.get(chosen, "—"),
            "answer_label": labels.get(v["item_id"], ""),
        })
        # Xato → kartochka qayta o'rganishga; to'g'ri → faqat vaqti kelgan bo'lsa oldinga suriladi
        if not correct:
            srs.review(user_id, v["item_id"], srs.QUALITY["again"])
        elif due.get(v["item_id"], 0) <= now:
            srs.review(user_id, v["item_id"], srs.QUALITY["good"])

    return {
        "score": sum(r["correct"] for r in results),
        "total": len(results),
        "results": results,
        "notebook_id": quiz.get("notebook_id"),
    }
