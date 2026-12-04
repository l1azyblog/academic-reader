"""SM-2 asosidagi takrorlash (spaced repetition)."""
import time

from db import get_db

DAY = 86400
RELEARN = 10 * 60   # unutilgan kartochka 10 daqiqadan keyin qayta chiqadi

# (kalit, tugma matni, SM-2 bahosi 0–5)
GRADES = [
    ("again", "Bilmadim", 1),
    ("hard", "Qiyin", 3),
    ("good", "Yaxshi", 4),
    ("easy", "Oson", 5),
]
QUALITY = {key: q for key, _, q in GRADES}


def next_state(reps: int, interval: int, ease: float, quality: int, now: float | None = None) -> dict:
    """SM-2: bahoga qarab keyingi holatni hisoblaydi. Bazaga tegmaydi (sinash oson)."""
    now = time.time() if now is None else now
    ease = max(1.3, ease + 0.1 - (5 - quality) * (0.08 + (5 - quality) * 0.02))
    if quality < 3:
        return {"reps": 0, "interval": 0, "ease": round(ease, 3), "due": now + RELEARN}
    reps += 1
    if reps == 1:
        interval = 1
    elif reps == 2:
        interval = 6
    else:
        interval = max(1, round(interval * ease))
    return {"reps": reps, "interval": interval, "ease": round(ease, 3), "due": now + interval * DAY}


def fmt_wait(seconds: float) -> str:
    seconds = max(0, seconds)
    if seconds < 3600:
        return f"{max(1, round(seconds / 60))} daqiqa"
    if seconds < DAY:
        return f"{round(seconds / 3600)} soat"
    days = round(seconds / DAY)
    return f"{days} kun" if days < 31 else f"{round(days / 30)} oy"


def _scope(user_id: int, notebook_id: int | None):
    where, args = "i.user_id = ?", [user_id]
    if notebook_id:
        where += " AND i.notebook_id = ?"
        args.append(notebook_id)
    return where, args


def next_card(user_id: int, notebook_id: int | None = None):
    where, args = _scope(user_id, notebook_id)
    with get_db() as db:
        return db.execute(
            f"""SELECT i.*, r.reps, r.interval, r.ease, r.due
                FROM items i JOIN reviews r ON r.item_id = i.id
                WHERE {where} AND r.due <= ?
                ORDER BY r.due LIMIT 1""",
            (*args, time.time()),
        ).fetchone()


def due_count(user_id: int, notebook_id: int | None = None) -> int:
    where, args = _scope(user_id, notebook_id)
    with get_db() as db:
        row = db.execute(
            f"""SELECT COUNT(*) AS n FROM items i JOIN reviews r ON r.item_id = i.id
                WHERE {where} AND r.due <= ?""",
            (*args, time.time()),
        ).fetchone()
    return row["n"]


def next_due(user_id: int, notebook_id: int | None = None) -> float | None:
    where, args = _scope(user_id, notebook_id)
    with get_db() as db:
        row = db.execute(
            f"""SELECT MIN(r.due) AS due FROM items i JOIN reviews r ON r.item_id = i.id
                WHERE {where}""",
            args,
        ).fetchone()
    return row["due"] if row else None


def previews(card) -> dict:
    """Har bir tugma ostida 'keyingi marta qachon' ko'rsatish uchun."""
    now = time.time()
    return {
        key: fmt_wait(next_state(card["reps"], card["interval"], card["ease"], q, now)["due"] - now)
        for key, _, q in GRADES
    }


def review(user_id: int, item_id: int, quality: int) -> bool:
    with get_db() as db:
        row = db.execute(
            """SELECT r.reps, r.interval, r.ease FROM items i
               LEFT JOIN reviews r ON r.item_id = i.id
               WHERE i.id = ? AND i.user_id = ?""",
            (item_id, user_id),
        ).fetchone()
        if not row:
            return False
        s = next_state(row["reps"] or 0, row["interval"] or 0, row["ease"] or 2.5, quality)
        db.execute(
            """INSERT INTO reviews (item_id, reps, interval, ease, due) VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(item_id) DO UPDATE SET
                 reps = excluded.reps, interval = excluded.interval,
                 ease = excluded.ease, due = excluded.due""",
            (item_id, s["reps"], s["interval"], s["ease"], s["due"]),
        )
        return True
