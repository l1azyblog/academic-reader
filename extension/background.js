import { SERVER, SITE_COOKIE, DEFAULT_MODEL } from "./config.js";

const GEMINI = "https://generativelanguage.googleapis.com/v1beta";
const LANGS = { uz: "Uzbek (Latin script)", en: "simple English", ru: "Russian" };
// Bu amallarni faqat popup chaqira oladi (content script — yo'q)
const POPUP_ONLY = new Set(["login", "logout", "testKey"]);
const local = chrome.storage.local;
let notebookCache = null; // { at, list }

class AppError extends Error {
  constructor(message, status = 0) { super(message); this.status = status; }
}

const clip = (s, n) => (s || "").slice(0, n);

// ---------------- Server API ----------------
// auth: "required" | "none"
async function api(path, { method = "GET", body, auth = "required" } = {}) {
  const headers = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (auth === "required") {
    const { token } = await local.get("token");
    if (!token) throw new AppError("Saqlash uchun kengaytma belgisini bosib, saytga kiring.", 401);
    headers.Authorization = `Bearer ${token}`;
  }

  let res;
  try {
    res = await fetch(SERVER + path, {
      method, headers, body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new AppError("Serverga ulanib bo'lmadi. Server ishlayaptimi?");
  }
  const data = await res.json().catch(() => null);
  if (res.status === 401 && headers.Authorization) {
    await clearSession();
    throw new AppError(serverError(data) || "Sessiya muddati tugagan. Qaytadan kiring.", 401);
  }
  if (!res.ok) throw new AppError(serverError(data) || `Server xatosi (${res.status})`, res.status);
  return data;
}

function serverError(data) {
  if (!data) return "";
  if (typeof data.detail === "string") return data.detail;
  if (Array.isArray(data.detail)) return data.detail.map((d) => d.msg).join("; "); // FastAPI 422
  return "";
}

// ---------------- Sessiya ----------------
async function login({ email, password }) {
  email = (email || "").trim();
  if (!email || !password) throw new AppError("Email va parolni kiriting.");
  if (password.length < 8) throw new AppError("Parol kamida 8 belgidan iborat.");
  const data = await api("/api/login", { method: "POST", body: { email, password }, auth: "none" });
  if (!data?.token) throw new AppError("Server javobida token topilmadi.");
  await local.set({ token: data.token });
  const user = await api("/api/me");
  await local.set({ user });
  await setSiteCookie(data.token);
  notebookCache = null;
  return user;
}

async function logout() {
  try { await api("/api/logout", { method: "POST" }); } catch { /* baribir chiqamiz */ }
  await clearSession();
}

async function clearSession() {
  notebookCache = null;
  await local.remove(["token", "user", "lastNotebookId"]);
  if (SITE_COOKIE) await chrome.cookies.remove({ url: SERVER, name: SITE_COOKIE }).catch(() => {});
}

// Sayt bilan bir xil cookie: main.py dagi set_login_cookie bilan mos
async function setSiteCookie(token) {
  if (!SITE_COOKIE) return;
  try {
    await chrome.cookies.set({
      url: SERVER, name: SITE_COOKIE, value: token, path: "/",
      httpOnly: true, secure: SERVER.startsWith("https://"), sameSite: "lax",
      expirationDate: Math.floor(Date.now() / 1000) + 30 * 86400,
    });
  } catch (e) {
    console.warn("Sayt cookie'sini o'rnatib bo'lmadi:", e);
  }
}

// ---------------- Daftarlar va itemlar ----------------
async function getNotebooks({ force } = {}) {
  if (!force && notebookCache && Date.now() - notebookCache.at < 60_000) return withLast(notebookCache.list);
  const data = await api("/api/notebooks");
  const list = (Array.isArray(data) ? data : []).map((n) => ({ id: n.id, name: n.name }));
  notebookCache = { at: Date.now(), list };
  return withLast(list);
}

async function withLast(list) {
  const { lastNotebookId } = await local.get("lastNotebookId");
  const valid = list.some((n) => n.id === lastNotebookId);
  return { list, lastId: valid ? lastNotebookId : list[0]?.id ?? null };
}

async function createNotebook({ name }) {
  name = clip((name || "").trim(), 100);
  if (!name) throw new AppError("Daftar nomini kiriting.");
  const nb = await api("/api/notebooks", { method: "POST", body: { name } });
  if (nb?.id != null) await local.set({ lastNotebookId: nb.id });
  return getNotebooks({ force: true });
}

async function saveItem({ notebookId, kind, text, meaning, context, url }) {
  if (!notebookId) throw new AppError("Daftarni tanlang.");
  const nid = Number(notebookId);
  // main.py dagi ItemIn cheklovlariga moslash
  const data = await api("/api/items", {
    method: "POST",
    body: {
      notebook_id: nid,
      kind,
      text: clip(text, 2000),
      meaning: clip(meaning, 20000),
      context: clip(context, 2000) || null,
      source_url: url && url.length <= 2000 ? url : null,
    },
  });
  await local.set({ lastNotebookId: nid });
  return { id: data?.id ?? null };
}

function lookup({ word }) {
  return api("/api/lookup", { method: "POST", body: { text: clip(word, 64) }, auth: "none" });
}

// ---------------- Gemini (BYOK) ----------------
async function geminiSettings() {
  const s = await local.get(["geminiKey", "geminiModel", "explainLang"]);
  if (!s.geminiKey) throw new AppError("Gemini kaliti kiritilmagan. Kengaytma belgisini bosib, kalitni saqlang.");
  return { key: s.geminiKey, model: s.geminiModel || DEFAULT_MODEL, lang: LANGS[s.explainLang] || LANGS.uz };
}

async function gemini(path, key, init = {}) {
  let res;
  try {
    res = await fetch(`${GEMINI}/${path}`, {
      ...init,
      headers: { "x-goog-api-key": key, "Content-Type": "application/json" },
    });
  } catch {
    throw new AppError("Gemini'ga ulanib bo'lmadi. Internetni tekshiring.");
  }
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    const msg = data?.error?.message || "";
    if (res.status === 429) throw new AppError("Gemini limiti tugadi. Birozdan keyin urinib ko'ring.", 429);
    if (res.status === 404) throw new AppError("Model topilmadi. Kengaytma oynasida model nomini tekshiring.", 404);
    if (res.status === 403 || /api key/i.test(msg)) throw new AppError("Gemini kaliti noto'g'ri yoki ruxsati yo'q.", res.status);
    throw new AppError(`Gemini xatosi (${res.status}) ${msg}`.trim(), res.status);
  }
  return data;
}

function sentencePrompt(sentence, context, lang) {
  return `You help a university student understand an academic text.
Explain the SENTENCE below in ${lang}, in plain everyday words, as if to a first-year student.

Rules:
- 2 to 4 short sentences. Plain text only: no markdown, no bullet points, no headings.
- Explain the meaning, not the grammar. Do not translate word by word.
- Keep important technical terms in their original form in parentheses.
- Use the CONTEXT only to resolve what "this", "it", abbreviations etc. refer to.

SENTENCE:
"""${clip(sentence, 1500)}"""

CONTEXT:
"""${clip(context, 1500)}"""`;
}

function wordPrompt(word, context, lang) {
  return `A university student selected the word "${clip(word, 64)}" in an academic text.
In ${lang}, give a short, simple definition of this word as it is used in the sentence below.
1-2 sentences, plain text only, no markdown.

SENTENCE:
"""${clip(context, 600)}"""`;
}

async function explain({ text, context, mode }) {
  const { key, model, lang } = await geminiSettings();
  const prompt = mode === "word" ? wordPrompt(text, context, lang) : sentencePrompt(text, context, lang);
  const data = await gemini(`models/${encodeURIComponent(model)}:generateContent`, key, {
    method: "POST",
    body: JSON.stringify({ contents: [{ role: "user", parts: [{ text: prompt }] }] }),
  });
  const cand = data?.candidates?.[0];
  const out = (cand?.content?.parts ?? [])
    .filter((p) => !p.thought)
    .map((p) => p.text ?? "")
    .join("")
    .trim();
  if (!out) {
    throw new AppError(cand?.finishReason === "SAFETY"
      ? "Gemini bu matnni izohlamadi (xavfsizlik filtri)."
      : "Gemini bo'sh javob qaytardi.");
  }
  return out;
}

// Kalit + model nomini bepul tekshirish (generatsiyasiz)
async function testKey({ key, model }) {
  key = (key || "").trim();
  if (!key) throw new AppError("Kalitni kiriting.");
  const m = (model || DEFAULT_MODEL).trim();
  const info = await gemini(`models/${encodeURIComponent(m)}`, key);
  return { model: info?.displayName || m };
}

// ---------------- Xabarlar ----------------
const handlers = {
  status: async () => {
    const s = await local.get(["token", "user", "geminiKey", "geminiModel", "explainLang"]);
    return {
      loggedIn: !!s.token, user: s.user ?? null, hasKey: !!s.geminiKey,
      model: s.geminiModel || DEFAULT_MODEL, lang: s.explainLang || "uz", server: SERVER,
    };
  },
  login, logout, testKey, lookup, explain, saveItem, createNotebook,
  notebooks: getNotebooks,
  openItem: async ({ id }) => { await chrome.tabs.create({ url: `${SERVER}/item/${Number(id)}` }); },
};

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  const handler = handlers[msg?.type];
  if (!handler) return false;
  if (POPUP_ONLY.has(msg.type) && sender.tab) {
    sendResponse({ ok: false, error: "Ruxsat yo'q." });
    return false;
  }
  Promise.resolve()
    .then(() => handler(msg))
    .then(
      (data) => sendResponse({ ok: true, data: data ?? null }),
      (err) => sendResponse({ ok: false, error: err?.message || String(err), status: err?.status ?? 0 }),
    );
  return true; // javob asinxron
});
