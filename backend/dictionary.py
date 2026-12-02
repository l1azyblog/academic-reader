from urllib.parse import quote

import httpx

from cache import cache_get, cache_set

API_URL = "https://api.dictionaryapi.dev/api/v2/entries/en/{}"


async def define_word(word: str) -> dict:
    word = word.strip().lower()
    key = f"word:{word}"

    cached = cache_get(key)
    if cached is not None:
        return cached

    try:
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.get(API_URL.format(quote(word)))
    except httpx.HTTPError:
        # Tarmoq xatosi keshga saqlanmaydi
        return {"found": False, "word": word, "error": "Lug'at serveriga ulanib bo'lmadi"}

    if r.status_code == 404:
        # Lug'atda yo'q (masalan, ilmiy termin). Kengaytma buni AI orqali izohlaydi.
        result = {"found": False, "word": word}
        cache_set(key, result)
        return result

    if r.status_code != 200:
        return {"found": False, "word": word, "error": "Lug'at vaqtincha ishlamayapti"}

    phonetic, senses, examples = None, [], []
    for entry in r.json():
        phonetic = phonetic or entry.get("phonetic")
        for meaning in entry.get("meanings", []):
            defs = meaning.get("definitions", [])
            if defs and len(senses) < 3:
                senses.append({
                    "part_of_speech": meaning.get("partOfSpeech"),
                    "definition": defs[0].get("definition"),
                })
            for d in defs:
                if d.get("example") and len(examples) < 3:   # misollar: a, b, c
                    examples.append(d["example"])

    result = {
        "found": True,
        "word": word,
        "phonetic": phonetic,
        "senses": senses,
        "examples": examples,
    }
    cache_set(key, result)
    return result
