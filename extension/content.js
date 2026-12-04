// Academic Reader — belgilangan matn uchun floating card
(() => {
  if (window.__academicReader) return;
  window.__academicReader = true;

  const MAX_LEN = 1500;
  const MAX_WORD = 64; // main.py: LookupIn.text max_length
  const BLOCKS = "p, li, td, th, dd, dt, blockquote, figcaption, caption, h1, h2, h3, h4, h5, h6, article, section, div";
  const WORD_RE = /^\p{L}[\p{L}\p{M}'’-]*$/u;

  let host = null, root = null, bubbleEl = null, cardEl = null;
  let sel = null;    // { kind, text, context, url, rect }
  let result = null; // { kind, meaning } — saqlanadigan natija
  let seq = 0;       // eski so'rov javoblarini e'tiborsiz qoldirish uchun

  // ---------- yordamchilar ----------
  function send(type, payload = {}) {
    return new Promise((resolve, reject) => {
      const dead = () => reject(new Error("Kengaytma yangilandi — sahifani qayta yuklang."));
      try {
        chrome.runtime.sendMessage({ type, ...payload }, (res) => {
          if (chrome.runtime.lastError || !res) return dead();
          if (res.ok) resolve(res.data);
          else reject(Object.assign(new Error(res.error), { status: res.status }));
        });
      } catch { dead(); }
    });
  }

  function h(tag, attrs = {}, ...children) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (k === "class") el.className = v;
      else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
      else el.setAttribute(k, v);
    }
    for (const c of children.flat()) if (c != null && c !== false) el.append(c); // matn — xavfsiz textNode
    return el;
  }

  const collapse = (s) => s.replace(/\s+/g, " ");
  const trimEdges = (s) => s.replace(/^[^\p{L}\p{N}]+|[^\p{L}\p{N}]+$/gu, "");
  const inside = (e) => host && e.composedPath().includes(host);

  function ensureHost() {
    if (host) return;
    host = document.createElement("academic-reader-root");
    host.style.cssText = "all:initial;position:absolute;top:0;left:0;width:0;height:0;z-index:2147483647;";
    root = host.attachShadow({ mode: "closed" });
    root.append(h("style", {}, CSS));
    document.documentElement.append(host);
  }

  // ---------- kontekst ----------
  function sentenceAround(text, start, end) {
    const isEnd = (i) => /[.!?]/.test(text[i]) && text[i + 1] === " " && /[\p{Lu}\d"“(\[]/u.test(text[i + 2] || "");
    let a = 0, b = text.length;
    for (let i = start - 1; i >= 0; i--) if (isEnd(i)) { a = i + 2; break; }
    for (let i = end; i < text.length; i++) if (isEnd(i)) { b = i + 1; break; }
    return text.slice(a, b).trim();
  }

  function getContext(range, kind) {
    try {
      let el = range.commonAncestorContainer;
      if (el.nodeType !== 1) el = el.parentElement;
      const block = el.closest(BLOCKS) || el;
      const norm = (s) => collapse(s).trimStart();
      const full = norm(block.textContent || "");
      const before = document.createRange();
      before.setStart(block, 0);
      before.setEnd(range.startContainer, range.startOffset);
      const start = norm(before.toString()).length;
      const end = start + collapse(range.toString()).trim().length;
      if (kind === "word") return sentenceAround(full, start, end).slice(0, 600);
      return full.slice(Math.max(0, start - 500), end + 500).trim().slice(0, 2000);
    } catch {
      return "";
    }
  }

  // ---------- belgilash ----------
  function onSelection() {
    const s = window.getSelection();
    if (!s || s.isCollapsed || !s.rangeCount) return;
    const raw = collapse(s.toString()).trim();
    if (raw.length < 2 || raw.length > MAX_LEN || !/\p{L}/u.test(raw)) return;

    const range = s.getRangeAt(0);
    const node = range.commonAncestorContainer;
    const anchor = node.nodeType === 1 ? node : node.parentElement;
    if (anchor?.closest("input, textarea, [contenteditable]:not([contenteditable='false'])")) return;

    const r = range.getBoundingClientRect();
    if (!r.width && !r.height) return;

    const word = trimEdges(raw).replace(/['’]s$/i, ""); // "model's" → "model"
    const kind = WORD_RE.test(word) && word.length <= MAX_WORD ? "word" : "sentence";
    sel = {
      kind,
      text: kind === "word" ? word : raw,
      context: getContext(range, kind),
      url: location.href,
      rect: { top: r.top + scrollY, bottom: r.bottom + scrollY, left: r.left + scrollX, right: r.right + scrollX },
    };
    showBubble();
  }

  document.addEventListener("mouseup", (e) => {
    if (e.button !== 0 || inside(e)) return;
    setTimeout(onSelection, 0);
  }, true);

  document.addEventListener("mousedown", (e) => {
    if (inside(e)) return;
    hideBubble();
    closeCard();
  }, true);

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") { hideBubble(); closeCard(); }
  }, true);

  // ---------- bubble ----------
  function showBubble() {
    ensureHost();
    hideBubble();
    bubbleEl = h("button", {
      class: "ar-bubble",
      title: "Academic Reader: izohlash",
      onmousedown: (e) => e.preventDefault(), // belgilash yo'qolmasin
      onclick: openCard,
    }, "AR");
    bubbleEl.style.top = `${sel.rect.bottom + 6}px`;
    bubbleEl.style.left = `${Math.min(sel.rect.right, scrollX + innerWidth - 40)}px`;
    root.append(bubbleEl);
  }

  function hideBubble() { bubbleEl?.remove(); bubbleEl = null; }

  // ---------- card ----------
  function closeCard() {
    seq++;
    cardEl?.remove();
    cardEl = null;
  }

  function place(el, rect) {
    const W = Math.min(380, innerWidth - 16);
    el.style.width = `${W}px`;
    el.style.left = `${Math.min(Math.max(rect.left, scrollX + 8), scrollX + innerWidth - W - 8)}px`;
    const spaceBelow = scrollY + innerHeight - rect.bottom;
    if (spaceBelow < 280 && rect.top - scrollY > 280) {
      el.style.top = `${rect.top - 10}px`;
      el.style.transform = "translateY(-100%)";
    } else {
      el.style.top = `${rect.bottom + 10}px`;
    }
  }

  function openCard() {
    hideBubble();
    closeCard();
    const my = ++seq;
    const s = sel;
    result = null;

    const loading = s.kind === "word" ? "Lug'atdan qidirilmoqda…" : "Gemini izohlamoqda…";
    const body = h("div", { class: "ar-body" }, h("div", { class: "ar-muted" }, loading));
    const footer = h("div", { class: "ar-footer" });
    cardEl = h("div", { class: "ar-card", role: "dialog" },
      h("div", { class: "ar-head" },
        h("span", { class: "ar-badge" }, s.kind === "word" ? "so'z" : "gap"),
        h("span", { class: "ar-title", title: s.text }, s.text),
        h("button", { class: "ar-x", title: "Yopish", onclick: closeCard }, "×")),
      body, footer);
    root.append(cardEl);
    place(cardEl, s.rect);
    load(s, my, body, footer);
  }

  async function load(s, my, body, footer) {
    try {
      if (s.kind === "word") {
        // dictionary.py: { found, word, phonetic, senses[], examples[], error? }
        const data = await send("lookup", { word: s.text });
        if (my !== seq) return;
        if (!data?.found || !data.senses?.length) {
          body.replaceChildren(notFound(s, my, body, footer, data?.error));
          return;
        }
        result = { kind: "word", meaning: JSON.stringify(data) };
        body.replaceChildren(renderWord(data));
      } else {
        const text = await send("explain", { text: s.text, context: s.context, mode: "sentence" });
        if (my !== seq) return;
        result = { kind: "sentence", meaning: text };
        body.replaceChildren(h("p", { class: "ar-ai" }, text));
      }
      renderFooter(footer, s, my);
    } catch (e) {
      if (my === seq) body.replaceChildren(h("div", { class: "ar-error" }, e.message));
    }
  }

  function notFound(s, my, body, footer, error) {
    return h("div", {},
      h("p", { class: error ? "ar-error" : "ar-muted" }, error || `“${s.text}” lug'atda topilmadi.`),
      h("button", {
        class: "ar-btn",
        onclick: async () => {
          body.replaceChildren(h("div", { class: "ar-muted" }, "Gemini izohlamoqda…"));
          try {
            const text = await send("explain", { text: s.text, context: s.context, mode: "word" });
            if (my !== seq) return;
            // item.html lug'at formatini kutadi — AI izohini shu formatda saqlaymiz
            const data = {
              found: true,
              word: s.text.toLowerCase(),
              phonetic: null,
              senses: [{ part_of_speech: "AI izohi", definition: text }],
              examples: [],
              source: "gemini",
            };
            result = { kind: "word", meaning: JSON.stringify(data) };
            body.replaceChildren(
              h("p", { class: "ar-ai" }, text),
              h("p", { class: "ar-muted ar-small" }, "Izoh Gemini tomonidan, kontekst asosida."));
            renderFooter(footer, s, my);
          } catch (err) {
            if (my === seq) body.replaceChildren(h("div", { class: "ar-error" }, err.message));
          }
        },
      }, "AI bilan izohlash"));
  }

  function renderWord(d) {
    const wrap = h("div", { class: "ar-dict" });
    if (d.phonetic) wrap.append(h("div", { class: "ar-phon" }, d.phonetic));
    wrap.append(h("ol", {}, d.senses.map((s) =>
      h("li", {}, s.part_of_speech ? h("em", { class: "ar-pos" }, `${s.part_of_speech}: `) : null, s.definition || ""))));
    if (d.examples?.length) {
      wrap.append(
        h("div", { class: "ar-sub" }, "Misollar"),
        h("ol", { type: "a" }, d.examples.map((e) => h("li", { class: "ar-ex" }, e))));
    }
    return wrap;
  }

  // ---------- saqlash ----------
  async function renderFooter(footer, s, my) {
    footer.replaceChildren(h("span", { class: "ar-muted ar-small" }, "Daftarlar yuklanmoqda…"));
    let nb;
    try {
      nb = await send("notebooks");
    } catch (e) {
      if (my === seq) {
        footer.replaceChildren(h("span", { class: "ar-muted ar-small" },
          e.status === 401 ? "Saqlash uchun kengaytma belgisini bosib, saytga kiring." : e.message));
      }
      return;
    }
    if (my !== seq) return;
    if (!nb.list.length) { footer.replaceChildren(newNotebookForm(footer, s, my)); return; }

    const select = h("select", { class: "ar-select" },
      nb.list.map((n) => h("option", { value: String(n.id) }, n.name)),
      h("option", { value: "__new" }, "+ Yangi daftar…"));
    if (nb.lastId != null) select.value = String(nb.lastId);
    select.addEventListener("change", () => {
      if (select.value === "__new") footer.replaceChildren(newNotebookForm(footer, s, my));
    });
    const btn = h("button", { class: "ar-btn ar-primary", onclick: () => save(footer, s, my, select.value, btn) }, "Saqlash");
    footer.replaceChildren(select, btn);
  }

  function newNotebookForm(footer, s, my) {
    const input = h("input", { class: "ar-input", placeholder: "Yangi daftar nomi", maxlength: "100" });
    const err = h("div", { class: "ar-error ar-small" });
    const btn = h("button", {
      class: "ar-btn",
      onclick: async () => {
        btn.disabled = true;
        err.textContent = "";
        try {
          await send("createNotebook", { name: input.value });
          if (my === seq) renderFooter(footer, s, my);
        } catch (e) {
          btn.disabled = false;
          err.textContent = e.message;
        }
      },
    }, "Yaratish");
    input.addEventListener("keydown", (e) => {
      e.stopPropagation(); // sahifa klaviatura yorliqlari ushlab qolmasin
      if (e.key === "Enter") btn.click();
    });
    setTimeout(() => input.focus(), 0);
    return h("div", { class: "ar-col" }, h("div", { class: "ar-row" }, input, btn), err);
  }

  async function save(footer, s, my, notebookId, btn) {
    if (!result) return;
    footer.querySelector(".ar-error")?.remove();
    btn.disabled = true;
    btn.textContent = "Saqlanmoqda…";
    try {
      const { id } = await send("saveItem", {
        notebookId, kind: result.kind, text: s.text, meaning: result.meaning,
        context: s.context, url: s.url,
      });
      if (my !== seq) return;
      footer.replaceChildren(
        h("span", { class: "ar-ok" }, "✓ Daftarga saqlandi"),
        id != null ? h("button", { class: "ar-btn", onclick: () => send("openItem", { id }) }, "View More →") : null);
    } catch (e) {
      btn.disabled = false;
      btn.textContent = "Saqlash";
      footer.append(h("div", { class: "ar-error ar-small" }, e.message));
    }
  }

  // ---------- uslub ----------
  const CSS = `
    * { box-sizing: border-box; font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }
    .ar-bubble { position:absolute; width:30px; height:30px; border-radius:50%; border:none; cursor:pointer;
      background:#2563eb; color:#fff; font-size:11px; font-weight:700; box-shadow:0 2px 8px rgba(0,0,0,.25); }
    .ar-bubble:hover { background:#1d4ed8; }
    .ar-card { position:absolute; background:#fff; color:#1f2328; border:1px solid #e5e7eb; border-radius:12px;
      box-shadow:0 10px 30px rgba(0,0,0,.18); font-size:14px; line-height:1.5; overflow:hidden; }
    .ar-head { display:flex; align-items:center; gap:8px; padding:10px 12px; border-bottom:1px solid #eee; }
    .ar-badge { flex:none; font-size:11px; padding:2px 8px; border-radius:999px; background:#eef2ff; color:#2563eb; }
    .ar-title { flex:1; font-weight:600; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
    .ar-x { border:none; background:none; font-size:20px; line-height:1; cursor:pointer; color:#888; padding:0 4px; }
    .ar-body { padding:12px; max-height:300px; overflow:auto; }
    .ar-body p { margin:0 0 8px; }
    .ar-ai { white-space:pre-wrap; }
    .ar-phon { color:#6b7280; margin-bottom:4px; }
    .ar-pos { color:#2563eb; }
    .ar-sub { font-weight:600; margin-top:8px; }
    .ar-dict ol { margin:2px 0 4px; padding-left:20px; }
    .ar-ex { color:#6b7280; font-size:13px; }
    .ar-footer { display:flex; flex-wrap:wrap; gap:8px; align-items:center; padding:10px 12px;
      border-top:1px solid #eee; background:#fafafa; }
    .ar-row { display:flex; gap:8px; width:100%; }
    .ar-col { display:flex; flex-direction:column; gap:4px; width:100%; }
    .ar-select, .ar-input { flex:1; min-width:0; padding:6px 8px; border:1px solid #ccc; border-radius:8px;
      font-size:13px; background:#fff; color:inherit; }
    .ar-btn { padding:6px 12px; border:1px solid #ccc; border-radius:8px; background:#fff; color:inherit;
      font-size:13px; cursor:pointer; }
    .ar-btn:disabled { opacity:.6; cursor:default; }
    .ar-primary { background:#2563eb; border-color:#2563eb; color:#fff; }
    .ar-muted { color:#6b7280; }
    .ar-small { font-size:12px; width:100%; }
    .ar-error { color:#dc2626; }
    .ar-ok { color:#15803d; font-weight:600; flex:1; }
    @media (prefers-color-scheme: dark) {
      .ar-card { background:#1f1f22; color:#eee; border-color:#333; }
      .ar-head, .ar-footer { border-color:#333; }
      .ar-footer { background:#18181b; }
      .ar-select, .ar-input, .ar-btn { background:#2a2a2e; border-color:#444; }
      .ar-primary { background:#2563eb; border-color:#2563eb; }
      .ar-badge { background:#26304f; color:#9fb4ff; }
      .ar-pos { color:#9fb4ff; }
      .ar-phon, .ar-ex, .ar-muted { color:#aaa; }
    }
  `;
})();
