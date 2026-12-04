import { DEFAULT_MODEL, SERVER } from "./config.js";

const $ = (id) => document.getElementById(id);

function send(type, payload = {}) {
  return new Promise((resolve, reject) => {
    chrome.runtime.sendMessage({ type, ...payload }, (res) => {
      if (chrome.runtime.lastError) return reject(new Error(chrome.runtime.lastError.message));
      res?.ok ? resolve(res.data) : reject(new Error(res?.error || "Noma'lum xato"));
    });
  });
}

function msg(el, text, kind = "") {
  el.textContent = text;
  el.className = `msg ${kind}`;
}

async function refresh() {
  const st = await send("status");
  $("loggedIn").hidden = !st.loggedIn;
  $("loggedOut").hidden = st.loggedIn;
  $("who").textContent = st.user?.email ?? "";
  $("key").value = "";
  $("key").placeholder = st.hasKey ? "Saqlangan ✓ — almashtirish uchun yangisini kiriting" : "AIza…";
  $("model").value = st.model;
  $("lang").value = st.lang;
  $("removeKey").hidden = !st.hasKey;
}

$("loginForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const btn = e.submitter;
  btn.disabled = true;
  msg($("accountMsg"), "Kirilmoqda…");
  try {
    await send("login", { email: $("email").value.trim(), password: $("password").value });
    $("password").value = "";
    msg($("accountMsg"), "");
    await refresh();
  } catch (err) {
    msg($("accountMsg"), err.message, "err");
  } finally {
    btn.disabled = false;
  }
});

$("logout").addEventListener("click", async () => {
  await send("logout").catch(() => {});
  await refresh();
});

document.querySelectorAll("[data-open]").forEach((el) =>
  el.addEventListener("click", (e) => {
    e.preventDefault();
    chrome.tabs.create({ url: SERVER + el.dataset.open });
  }));

$("saveKey").addEventListener("click", async () => {
  const update = { geminiModel: $("model").value.trim() || DEFAULT_MODEL, explainLang: $("lang").value };
  const key = $("key").value.trim();
  if (key) update.geminiKey = key;
  await chrome.storage.local.set(update);
  await refresh();
  msg($("keyMsg"), "Saqlandi.", "ok");
});

$("testKey").addEventListener("click", async () => {
  const key = $("key").value.trim() || (await chrome.storage.local.get("geminiKey")).geminiKey || "";
  msg($("keyMsg"), "Tekshirilmoqda…");
  try {
    const r = await send("testKey", { key, model: $("model").value.trim() });
    msg($("keyMsg"), `Ishlayapti ✓ (${r.model})`, "ok");
  } catch (err) {
    msg($("keyMsg"), err.message, "err");
  }
});

$("removeKey").addEventListener("click", async (e) => {
  e.preventDefault();
  await chrome.storage.local.remove("geminiKey");
  await refresh();
  msg($("keyMsg"), "Kalit o'chirildi.", "ok");
});

refresh();
