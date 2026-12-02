import json
import time

from db import get_db

MAX_ENTRIES = 5000           # ko'pi bilan nechta yozuv
TTL = 30 * 86400             # har bir yozuv 30 kun yashaydi


def cache_get(key: str):
    now = time.time()
    with get_db() as db:
        row = db.execute("SELECT value, expires FROM cache WHERE key = ?", (key,)).fetchone()
        if not row:
            return None
        if row["expires"] < now:
            db.execute("DELETE FROM cache WHERE key = ?", (key,))
            return None
        db.execute("UPDATE cache SET last_used = ? WHERE key = ?", (now, key))
        return json.loads(row["value"])


def cache_set(key: str, value):
    now = time.time()
    with get_db() as db:
        db.execute(
            "INSERT OR REPLACE INTO cache (key, value, last_used, expires) VALUES (?, ?, ?, ?)",
            (key, json.dumps(value, ensure_ascii=False), now, now + TTL),
        )
        # 1) muddati o'tganlarni o'chirish
        db.execute("DELETE FROM cache WHERE expires < ?", (now,))
        # 2) limitdan oshsa, eng uzoq ishlatilmaganlarini o'chirish
        db.execute(
            """DELETE FROM cache WHERE key IN (
                   SELECT key FROM cache ORDER BY last_used DESC LIMIT -1 OFFSET ?
               )""",
            (MAX_ENTRIES,),
        )
