// grove, in your browser. No build step: plain JS, xterm.js for terminals.
"use strict";

// ================================================================ helpers

const $ = (s, el = document) => el.querySelector(s);
const IS_MAC = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent);
const MOD = IS_MAC ? "⌘" : "Ctrl";

function h(tag, attrs, ...kids) {
  const [name, ...classes] = tag.split(".");
  const el = document.createElement(name || "div");
  if (classes.length) el.className = classes.join(" ");
  if (attrs && (typeof attrs !== "object" || attrs instanceof Node || Array.isArray(attrs))) { kids.unshift(attrs); attrs = null; }
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") el.className += (el.className ? " " : "") + v;
    else if (k === "style" && typeof v === "object") Object.assign(el.style, v);
    else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
    else if (k === "html") el.innerHTML = v;
    else if (k === "value") el.value = v;
    else if (k in el && typeof v !== "string") el[k] = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  add(el, kids);
  return el;
}
function add(el, kids) {
  for (const k of kids.flat(Infinity)) {
    if (k === null || k === undefined || k === false) continue;
    el.append(k instanceof Node ? k : document.createTextNode(String(k)));
  }
}
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const plural = (n, word, many) => `${n} ${n === 1 ? word : many || word + "s"}`;

function ago(t) {
  if (!t) return "";
  const s = Math.max(0, Date.now() / 1000 - t);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  return `${Math.floor(s / 86400)}d ago`;
}
function dur(a, b) {
  if (!a) return "";
  const s = Math.max(0, Math.round((b || Date.now() / 1000) - a));
  if (s < 60) return `${s}s`;
  if (s < 3600) return `${Math.floor(s / 60)}m ${s % 60}s`;
  return `${Math.floor(s / 3600)}h ${Math.floor((s % 3600) / 60)}m`;
}
function slug(name) {
  return name.toLowerCase().trim().replace(/[^a-z0-9._-]+/g, "-").replace(/-+/g, "-").replace(/^[-.]+|[-.]+$/g, "").slice(0, 60) || "feature";
}

/** Keep a list's elements: re-made only when an item's signature changes (so focus and typing survive). */
function keyed(box, items, keyOf, sigOf, make) {
  const old = new Map([...box.children].filter((e) => e.dataset.key).map((e) => [e.dataset.key, e]));
  const first = !box.dataset.drawn;
  box.dataset.drawn = "1";
  let prev = null, i = 0;
  for (const it of items) {
    const k = String(keyOf(it)), sig = sigOf(it);
    let el = old.get(k);
    if (el && el.dataset.sig !== sig) { const n = make(it); n.dataset.key = k; n.dataset.sig = sig; el.replaceWith(n); el = n; }
    else if (!el) { // new here: it slides in once (the first time, one after the other)
      el = make(it); el.dataset.key = k; el.dataset.sig = sig;
      el.classList.add("enter");
      el.style.setProperty("--i", first ? Math.min(i, 12) : 0);
      el.addEventListener("animationend", (e) => { if (e.target === el) el.classList.remove("enter"); }, { once: true });
    }
    i++;
    old.delete(k);
    const want = prev ? prev.nextElementSibling : box.firstElementChild;
    if (el !== want) box.insertBefore(el, want);
    prev = el;
  }
  for (const el of old.values()) el.remove();
}

// ---------------------------------------------------------------- motion (the TUI's, in the page)

const CALM = matchMedia("(prefers-reduced-motion: reduce)");
/** The TUI's spinner. Its frame comes from the clock, so a row that's drawn again doesn't start over. */
const SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏";
const spinFrame = () => SPINNER[Math.floor(Date.now() / 80) % SPINNER.length];
const spinner = (title) => h("span.brl", { title }, spinFrame());
const SPINNING = document.getElementsByClassName("brl");
setInterval(() => {
  if (document.hidden || !SPINNING.length) return;
  const c = CALM.matches ? "⠿" : spinFrame();
  for (const el of SPINNING) if (el.textContent !== c) el.textContent = c;
}, 80);

/** grove's mark, pixel by pixel, with when each pixel appears as it grows (as in logo.py: trunks up, crowns outwards). */
let PIXELS = null;
function logoPixels() {
  if (PIXELS) return PIXELS;
  const D8 = [[2, 4], [1, 6], [0, 8], [0, 8], [0, 8], [0, 8], [1, 6], [2, 4]];
  const D10 = [[3, 4], [1, 8], [1, 8], [0, 10], [0, 10], [0, 10], [0, 10], [1, 8], [1, 8], [3, 4]];
  const crown = (rows, x, y) => rows.flatMap(([o, w], r) => Array.from({ length: w }, (_, k) => [x + o + k, y + r]));
  const trunk = (x, y, w, hh) => Array.from({ length: w * hh }, (_, n) => [x + Math.floor(n / hh), y + (n % hh)]);
  const shapes = [["t", trunk(3, 16, 2, 4), 0.22, 0.14], ["c", crown(D8, 0, 7), 0.36, 0.24], ["t", trunk(15, 15, 2, 5), 0.30, 0.16],
    ["c", crown(D8, 12, 6), 0.46, 0.24], ["t", trunk(9, 12, 2, 8), 0, 0.26], ["c", crown(D10, 5, 0), 0.24, 0.34]];
  const lit = new Map();
  for (const [kind, cells, start, span] of shapes) {
    for (const [i, j] of cells) for (const [di, dj] of [[0, 0], [1, 0], [-1, 0], [0, 1], [0, -1]]) lit.delete(`${i + di},${j + dj}`);
    if (kind === "t") {
      const js = cells.map((c) => c[1]), top = Math.min(...js), bottom = Math.max(...js);
      for (const [i, j] of cells) lit.set(`${i},${j}`, start + (span * (bottom - j)) / Math.max(1, bottom - top));
    } else {
      const cx = cells.reduce((a, c) => a + c[0], 0) / cells.length + 0.5, cy = cells.reduce((a, c) => a + c[1], 0) / cells.length + 0.5;
      const d = ([i, j]) => Math.hypot(i + 0.5 - cx, j + 0.5 - cy), far = Math.max(...cells.map(d));
      for (const c of cells) lit.set(`${c[0]},${c[1]}`, start + (span * d(c)) / far);
    }
  }
  const end = Math.max(...lit.values());
  PIXELS = [...lit].map(([k, t]) => [...k.split(",").map(Number), t / end]);
  return PIXELS;
}
/** The mark as an SVG of pixels; grow() plays the TUI's splash on it (light pixels that settle into mint). */
function logoMark(cls = "mark", ms = 900) {
  const NS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", "0 0 20 20");
  svg.setAttribute("shape-rendering", "crispEdges");
  svg.setAttribute("class", "px " + cls);
  svg.style.setProperty("--spark", `${Math.round(ms * 0.08)}ms`);
  for (const [x, y, t] of logoPixels()) {
    const r = document.createElementNS(NS, "rect");
    r.setAttribute("x", x); r.setAttribute("y", y); r.setAttribute("width", 1.02); r.setAttribute("height", 1.02);
    r.style.setProperty("--at", `${Math.round(t * ms)}ms`);
    svg.append(r);
  }
  svg.grow = () => { svg.classList.remove("grow"); void svg.getBoundingClientRect(); svg.classList.add("grow"); };
  return svg;
}

// Alf's logo, as pixels: A its arch (pink → violet → indigo, top to bottom), F the floor, W the letters a, l, f
const ALF_PIXELS = [
  "..AAA............WW...WWWW",
  ".AAAAA...........WW..WWWWW",
  ".AAAAA...........WW..WW...",
  ".AAAAA....WWWWW..WW.WWWWW.",
  ".AAAAA...WW..WW..WW.WWWWW.",
  ".AAAAA..WW...WW..WW..WW...",
  ".AAAAA..WW...WW..WW..WW...",
  ".AAAAA..WW...WW..WW..WW...",
  ".AAAAA...WW..WW..WW..WW...",
  ".AAAAA....WWWWW..WW..WW...",
  "FFFFFFF...................",
];
let alfLogos = 0;
/** Alf's logo, large: crisp pixels in an SVG; the letters in the text colour, so it suits light and dark. */
function alfLogo() {
  const id = `alf-arch-${++alfLogos}`;
  const fill = { A: `url(#${id})`, F: "#C4B5FD", W: "currentColor" };
  let rects = "";
  ALF_PIXELS.forEach((row, y) => {
    for (let x = 0; x < row.length;) {
      const c = row[x];
      let n = 1;
      while (row[x + n] === c) n++;
      if (fill[c]) rects += `<rect x="${x}" y="${y}" width="${n}" height="1" fill="${fill[c]}"/>`;
      x += n;
    }
  });
  return h("span.alf-logo", { title: "Alf", html: `<svg viewBox="0 0 ${ALF_PIXELS[0].length} ${ALF_PIXELS.length}" shape-rendering="crispEdges" aria-label="Alf">`
    + `<defs><linearGradient id="${id}" gradientUnits="userSpaceOnUse" x1="0" y1="0" x2="0" y2="10"><stop offset="0" stop-color="#F0ABFC"/><stop offset=".45" stop-color="#A78BFA"/><stop offset="1" stop-color="#6366F1"/></linearGradient></defs>${rects}</svg>` });
}
const ALF = `<svg class="alf-glyph" viewBox="0 0 12 14"><path d="M1 13.5V5.5A5 5 0 0 1 11 5.5V13.5Z" fill="#A78BFA"/></svg>`;

// ================================================================ talking to grove

async function answer(r) {
  const text = await r.text().catch(() => "");
  try { return JSON.parse(text); } catch { return { error: text.trim().slice(0, 300) || `grove answered ${r.status}` }; }
}
async function get(path, params = {}) {
  const r = await fetch(`/api/${path}?` + new URLSearchParams(params), { cache: "no-store" });
  const data = await answer(r);
  if (!r.ok || data.error) throw new Error(data.error || `grove answered ${r.status}`);
  return data;
}
async function post(name, body = {}) {
  const r = await fetch(`/api/${name}`, { method: "POST", headers: { "Content-Type": "application/json", "X-Grove": "1" }, body: JSON.stringify(body) });
  const data = await answer(r);
  if (!r.ok || data.error) throw new Error(data.error || `grove answered ${r.status}`);
  return data;
}
/** A button's action: errors become a toast; the state is fetched again after. */
async function act(name, body = {}, quiet = false) {
  try {
    const r = await post(name, body);
    refresh();
    return r;
  } catch (e) {
    if (!quiet) toast(e.message, "error");
    throw e;
  }
}

// ================================================================ the app's state

const G = {
  st: null,
  repo: localStorage.getItem("grove.repo") || "",
  view: { kind: "overview" },
  tab: JSON.parse(localStorage.getItem("grove.tabs") || "{}"), // wt -> tab
  seen: new Set(),
  started: Date.now() / 1000,
  follow: localStorage.getItem("grove.follow") !== "0",
  prevFeatures: {},
  dialogUpdate: null,
  lastWt: "",
  live: false,
  shownSeen: JSON.parse(localStorage.getItem("grove.shown") || "{}"), // wt -> newest shown time seen
};
const R = () => G.st?.repo || null;
const feature = (key) => R()?.features.find((f) => f.key === key) || null;
const agentLabel = (key) => G.st?.agents.find((a) => a.key === key)?.label || key;

let pending = null, again = false, version = 0;
/** Fetch the state and draw it. Resolves once what's drawn is newer than this call. */
function refresh() {
  if (pending) { again = true; return pending; }
  pending = (async () => {
    try {
      do {
        again = false;
        try {
          const st = await get("state", { repo: G.repo });
          if (G.st && st.boot !== G.st.boot) { location.reload(); return; }
          G.st = st;
          if (st.repo && st.repo.id !== G.repo) { G.repo = st.repo.id; localStorage.setItem("grove.repo", G.repo); }
          render();
        } catch (e) {
          console.warn("grove:", e);
        }
      } while (again);
    } finally { pending = null; }
  })();
  return pending;
}

function listen() {
  const es = new EventSource("/api/events");
  const live = (on) => { if (G.live !== on) { G.live = on; if (G.st) renderStatus(); } };
  es.onopen = () => live(true);
  es.onmessage = (e) => { live(true); const v = +e.data; if (v !== version) { version = v; refresh(); } };
  es.onerror = () => { live(false); es.close(); setTimeout(listen, 1500); };
}

// ---------------------------------------------------------------- where you are (the address)

function go(view, push = true) {
  G.view = view;
  if (view.wt) G.lastWt = view.wt;
  const parts = [G.repo || "-", view.kind];
  if (view.wt) parts.push(view.wt);
  if (view.term) parts.push(view.term);
  const hash = "#" + parts.join("/");
  if (push && location.hash !== hash) history.pushState(null, "", hash);
  render();
}
function fromHash() {
  const [repo, kind, a] = location.hash.slice(1).split("/");
  if (repo && repo !== "-") G.repo = repo;
  if (kind === "feature" && a) G.view = { kind, wt: a };
  else if (kind === "term" && a) G.view = { kind, term: a };
  else if (kind === "settings") G.view = { kind };
  else G.view = { kind: "overview" };
}
window.addEventListener("popstate", () => { fromHash(); refresh(); });

function setTab(wt, tab) {
  G.tab[wt] = tab;
  localStorage.setItem("grove.tabs", JSON.stringify(G.tab));
}

// ================================================================ rendering

function render() {
  if (!G.st) return;
  renderTop();
  renderSide();
  renderMain();
  renderStatus();
  for (const [id, tv] of TERMS) if (!G.st.terms.find((t) => t.id === id)) tv.dispose();
  notices();
  watchTransitions();
  renderInbox();
  if (G.dialogUpdate) G.dialogUpdate();
}

function renderTop() {
  const st = G.st, r = R();
  $("#top").classList.toggle("busy", !!r?.features.some((f) => f.running));
  const pick = $("#repo-pick");
  const sig = JSON.stringify([st.repos.map((x) => [x.id, x.name]), r?.id]);
  if (pick.dataset.sig !== sig) {
    pick.dataset.sig = sig;
    pick.textContent = "";
    if (st.repos.length) {
      const sel = h("select", { title: "Repository", onchange: (e) => {
        if (e.target.value === "+") { e.target.value = r?.id || ""; addRepoDialog(); return; }
        G.repo = e.target.value; localStorage.setItem("grove.repo", G.repo); go({ kind: "overview" }); refresh();
      } }, st.repos.map((x) => h("option", { value: x.id, selected: x.id === r?.id }, x.name)), h("option", { value: "+" }, "+ Add a repository…"));
      pick.append(h("span.sep", "/"), sel);
    }
  }
  const acts = $("#top-actions");
  const n = r?.suggestions || 0;
  const sig2 = JSON.stringify([n, st.updates.length, !!r, !!st.restart_needed]);
  if (acts.dataset.sig === sig2) return;
  acts.dataset.sig = sig2;
  acts.textContent = "";
  if (n) acts.append(h("button.sug", { onclick: suggestionsDialog, title: "What your agents suggest for grove's tasks and settings" }, `✨ ${plural(n, "suggestion")}`));
  if (st.restart_needed) acts.append(h("button.upd", { onclick: restartDialog, title: "A newer grove is installed: it shows once grove restarts" }, "↻ Restart grove"));
  else if (st.updates.length) acts.append(h("button.upd", { onclick: updateDialog, title: "A newer grove is out" }, "↑ Update"));
  if (r) acts.append(h("button", { onclick: () => deployDialog(G.view.kind === "feature" ? G.view.wt : ""), title: "Deploy to Alf", html: `${ALF}<span>Deploy</span>` }));
  acts.append(
    h("button.ghost", { onclick: toolsDialog, title: "Install or sign in the tools grove runs" }, "Tools"),
    h("button.ghost.icon", { onclick: () => go({ kind: "settings" }), title: "Settings (s)" }, "⚙"),
    h("button.ghost.icon", { onclick: helpDialog, title: "How grove works (?)" }, "?"),
  );
}

// ---------------------------------------------------------------- the sidebar

function featureDot(f) {
  if (f.asks.length) return h("span.dot.ask", { title: "Waiting for you" });
  if (f.running) return spinner("Running");
  if (f.failed) return h("span.dot.fail", { title: "A task failed" });
  if (f.waiting) return h("span.dot.wait", { title: "Tasks done: Done adding runs the end tasks" });
  if (f.interrupted) return h("span.dot.fail", { title: "Interrupted" });
  if (f.total && f.done === f.total) return h("span.dot.ok", { title: "Done" });
  return h("span.dot", { title: "Idle" });
}

function renderSide() {
  const side = $("#side"), r = R(), st = G.st;
  if (!side.firstChild) {
    side.append(h("div.scroll"), h("div.side-foot"));
  }
  const scroll = side.firstChild, foot = side.lastChild;
  const v = G.view;
  const sig = JSON.stringify([v, r && [r.features.map((f) => [f.key, f.name, f.branch, f.running, f.asks.length, f.failed, f.waiting, f.done, f.total, f.pinned, f.interrupted, f.terms]), r.chats], st.terms.map((t) => [t.id, t.alive, t.label, t.kind]), st.alf_ad, st.repos.length, appCard.sig()]);
  if (scroll.dataset.sig === sig) return;
  scroll.dataset.sig = sig;
  scroll.textContent = "";
  if (!r) {
    scroll.append(h("div.item.new", { onclick: addRepoDialog }, h("span.glyph", "+"), h("span.name", "Add a repository")));
    return;
  }
  scroll.append(h("div.item" + (v.kind === "overview" ? ".on" : ""), { onclick: () => go({ kind: "overview" }) }, h("span.glyph", "▦"), h("span.name", "Overview")));

  const feats = h("div.side-sec", h("div.side-head", h("span", "Features"), h("button.ghost", { onclick: newFeatureDialog, title: "New feature (n)" }, "+")));
  for (const f of r.features) {
    const on = v.kind === "feature" && v.wt === f.key;
    feats.append(h("div.item.feat" + (on ? ".on" : ""), { onclick: () => go({ kind: "feature", wt: f.key }), title: f.main ? f.path : `${f.path}\nRight-click: pin, rename, remove…`,
      oncontextmenu: (e) => { e.preventDefault(); featureMenu(e, f); } },
      featureDot(f),
      h("div.grow",
        h("div.name", f.pinned ? h("span.star", "★ ") : null, f.main ? f.branch || f.name : f.name),
        h("div.sub", f.main ? "main checkout" : "⎇ " + f.branch)),
      f.total ? h("span.meta", `${f.done}/${f.total}`) : null,
      f.main ? null : h("button.ghost.icon.x", { title: "Remove this feature… (Delete)", onclick: (e) => { e.stopPropagation(); removeFeatureDialog(f); } }, "✕")));
  }
  feats.append(h("div.item.new", { onclick: newFeatureDialog }, h("span.glyph", "+"), h("span", "New feature")));
  scroll.append(feats);

  const chats = h("div.side-sec", h("div.side-head", h("span", "Chats"), h("button.ghost", { onclick: () => chatDialog(), title: "New chat (c)" }, "+")));
  for (const c of r.chats) {
    const on = v.kind === "term" && c.term && v.term === c.term;
    chats.append(h("div.item" + (on ? ".on" : ""), { onclick: () => openChat(c), oncontextmenu: (e) => { e.preventDefault(); chatDialog(c); }, title: "Right-click: rename, new conversation, remove" },
      h("span.glyph", c.term ? h("span.dot.live") : "›"),
      h("div.grow", h("div.name", c.name), h("div.sub", agentLabel(c.agent) + (c.opened ? " · " + ago(c.opened) : ""))),
      h("button.ghost.small.icon", { onclick: (e) => { e.stopPropagation(); chatDialog(c); }, title: "Chat settings" }, "⋯")));
  }
  if (!r.chats.length) chats.append(h("div.item.new", { onclick: () => chatDialog() }, h("span.glyph", "+"), h("span", "New chat")));
  scroll.append(chats);

  const loose = st.terms.filter((t) => !["agent", "shell", "chat"].includes(t.kind));
  if (loose.length) {
    const sec = h("div.side-sec", h("div.side-head", h("span", "Terminals")));
    for (const t of loose) {
      const on = v.kind === "term" && v.term === t.id;
      sec.append(h("div.item" + (on ? ".on" : ""), { onclick: () => go({ kind: "term", term: t.id }) },
        h("span.glyph", t.alive ? h("span.dot.live") : h("span.faint", t.exit_code ? "✗" : "✓")),
        h("div.grow", h("div.name", t.label), h("div.sub", t.alive ? "running" : `ended${t.exit_code ? ` (exit ${t.exit_code})` : ""}`)),
        h("button.ghost.small.icon", { onclick: (e) => { e.stopPropagation(); act("term/close", { term: t.id }); if (G.view.term === t.id) go({ kind: "overview" }); }, title: "Close" }, "×")));
    }
    scroll.append(sec);
  }
  if (appCard.show()) scroll.append(appCard.el());
  if (st.alf_ad) {
    scroll.append(h("div.ad",
      h("h4", { html: `${ALF} grove, always on` }),
      h("p", "Run grove on an Alf computer: it stays up until you delete it, so your agents keep working while your laptop sleeps."),
      h("div.row", h("button.small.primary", { onclick: computerDialog }, "Set it up"),
        h("button.small.ghost", { onclick: () => { act("settings/set", { name: "alf_ad", value: false }); toast("Hidden for good. Settings brings it back."); } }, "Hide"))));
  }
  foot.textContent = "";
  foot.append(h("button.ghost.small", { onclick: addRepoDialog, title: "Add a repository to grove" }, "+ Repository"),
    h("span.grow"), h("button.ghost.small", { onclick: () => go({ kind: "settings" }) }, "⚙ Settings"));
}

// ---------------------------------------------------------------- the main area

let current = null;
function viewKey() {
  const v = G.view;
  return [G.repo, v.kind, v.wt || "", v.term || ""].join("|");
}
function renderMain() {
  const main = $("#main");
  const r = R();
  if (G.view.kind === "feature" && r && !feature(G.view.wt)) G.view = { kind: "overview" };
  if (G.view.kind === "term" && !G.st.terms.find((t) => t.id === G.view.term)) G.view = { kind: "overview" };
  const key = !r && G.view.kind !== "term" && G.view.kind !== "settings" ? "welcome" : viewKey();
  if (!current || current.key !== key) {
    current?.destroy?.();
    main.textContent = "";
    current = key === "welcome" ? welcomeView()
      : G.view.kind === "feature" ? featureView(G.view.wt)
      : G.view.kind === "term" ? termPage(G.view.term)
      : G.view.kind === "settings" ? settingsView()
      : overviewView();
    current.key = key;
    main.append(current.el);
  }
  current.update?.();
}

function welcomeView() {
  const mark = logoMark("mark", 1100);
  requestAnimationFrame(() => mark.grow());
  return { el: h("div.view", h("div.empty",
    mark,
    h("h2", "Welcome to grove"),
    h("p", "Add a repository: one on this computer, or one to clone. Then add a feature, and tell its agent what to do."),
    h("button.primary", { onclick: addRepoDialog }, "Add a repository"))) };
}

// ---------------------------------------------------------------- overview

function overviewView() {
  const cards = h("div.cards");
  const warn = h("div");
  const el = h("div.view",
    h("div.view-head", h("h1", h("span.path", "~/"), h("span.t", ""), h("i.caret")), h("div.tools",
      h("button", { onclick: () => chatDialog() }, "New chat", h("span.k", "c")),
      h("button.primary", { onclick: newFeatureDialog }, "+ New feature", h("span.k", "n")))),
    h("div.overview", warn, h("h2", "Features"), cards));
  // a soft light follows the pointer over the cards
  cards.addEventListener("pointermove", (e) => {
    const c = e.target.closest?.(".card");
    if (!c) return;
    const b = c.getBoundingClientRect();
    c.style.setProperty("--mx", `${e.clientX - b.left}px`);
    c.style.setProperty("--my", `${e.clientY - b.top}px`);
  });
  return {
    el,
    update() {
      const r = R();
      el.querySelector(".view-head .t").textContent = r.name;
      warn.textContent = "";
      const def = G.st.agents.find((a) => a.key === G.st.default_agent);
      if (G.st.config_error) warn.append(h("div.hold", "⚠ config.toml: " + G.st.config_error, h("button.small", { onclick: () => go({ kind: "settings" }) }, "Fix it")));
      if (def && !def.installed) warn.append(h("div.hold", `${def.label} isn't installed on this computer, so its tasks can't run.`, h("button.small.primary", { onclick: toolsDialog }, "Install it")));
      if (r.error) warn.append(h("div.hold", "⚠ " + r.error));
      keyed(cards, [...r.features, { key: "+new" }], (f) => f.key, (f) => JSON.stringify(f.key === "+new" ? 0 : [f.name, f.branch, f.activity, f.running, f.asks.length, f.failed, f.waiting, f.done, f.total, f.changed, f.ahead, f.agent_label, f.pinned, f.interrupted, f.paused]), (f) => {
        if (f.key === "+new") return h("div.card.new", { onclick: newFeatureDialog }, h("b", h("span.plus", "+"), " New feature"), h("span", "A name: grove makes its branch, here and on the remote, and a folder for it."));
        const cls = f.asks.length ? "ask" : f.failed || f.interrupted ? "fail" : "";
        return h("div.card" + (f.running ? ".running" : "") + (f.asks.length ? ".asking" : ""), { onclick: () => go({ kind: "feature", wt: f.key }) },
          h("div.top", featureDot(f), h("span.name", f.pinned ? "★ " : "", f.main ? f.branch || f.name : f.name), h("span.grow"),
            f.changed ? h("span.pill.amber", `±${f.changed}`) : null, f.ahead ? h("span.pill.blue", `↑${f.ahead}`) : null),
          h("div.branch", f.main ? "main checkout · " + f.path : "⎇ " + f.branch),
          h("div.act" + (cls ? "." + cls : ""), f.activity || (f.total ? "All done." : "Nothing queued yet.")),
          f.total ? h("div.bar", h("i", { style: { width: `${Math.round((100 * f.done) / f.total)}%` } })) : null,
          h("div.foot", h("span", f.agent_label), f.total ? h("span", `${f.done}/${f.total} done`) : null, f.paused ? h("span", "paused") : null));
      });
    },
  };
}

// ---------------------------------------------------------------- a feature

const TAB_NAMES = { output: "Output", changes: "Changes", preview: "Preview", files: "Files" };

function featureView(wt) {
  const list = h("div");
  const qtitle = h("span.n");
  const qempty = h("div.qempty", "Nothing queued. Tell the agent what to do, below.");
  const hold = h("div.hold");
  const clearBtn = h("button.ghost.small", { onclick: () => act("queue/clear", { repo: G.repo, wt }), title: "Clear finished tasks" }, "Clear done");
  const defaults = h("div.defaults", { onclick: () => go({ kind: "settings" }), title: "Default tasks: click to edit" });
  const composer = makeComposer(wt);
  const queueCol = h("div.queue-col",
    h("div.scroll", h("div.qhead", "Queue ", qtitle, clearBtn), list, qempty),
    hold,
    h("div.composer", composer.el, defaults));
  const queueGrip = grip(queueCol, "queue", 260, (box) => box.width - 320);
  const tabsBar = h("div.tabs");
  const body = h("div.tab-body");
  const pane = h("div.pane", tabsBar, body);
  const head = h("div.view-head");
  const el = h("div.view", head, h("div.feature", queueCol, queueGrip, pane));
  let tabObj = null, tabName = "";
  const state = { pick: null }; // the task whose output is shown (null: follow along)

  function showTab(name) {
    if (name === tabName && tabObj) return;
    tabObj?.destroy?.();
    body.textContent = "";
    tabName = name;
    setTab(wt, name);
    const f = feature(wt);
    if (name === "output") tabObj = outputTab(wt, state);
    else if (name === "changes") tabObj = changesTab(wt);
    else if (name === "preview") tabObj = previewTab(wt);
    else if (name === "files") tabObj = filesTab(wt);
    else if (name.startsWith("term:")) tabObj = termTab(name.slice(5), true);
    else tabObj = outputTab(wt, state);
    body.append(tabObj.el);
    tabObj.update?.(f);
    drawTabs(f);
  }
  function drawTabs(f) {
    const terms = [];
    if (f.terms.agent) terms.push({ id: f.terms.agent, label: f.agent_label, glyph: "✦" });
    if (f.terms.shell) terms.push({ id: f.terms.shell, label: "Shell", glyph: "$" });
    const sig = JSON.stringify([tabName, terms, f.ports.length]);
    if (tabsBar.dataset.sig === sig) return;
    tabsBar.dataset.sig = sig;
    tabsBar.textContent = "";
    for (const [k, label] of Object.entries(TAB_NAMES)) {
      tabsBar.append(h("div.tab" + (tabName === k ? ".on" : ""), { onmousedown: (e) => e.button === 0 && showTab(k) }, label, k === "preview" && f.ports.length ? h("span.n", f.ports.length) : null));
    }
    for (const t of terms) {
      const info = G.st.terms.find((x) => x.id === t.id);
      tabsBar.append(h("div.tab" + (tabName === "term:" + t.id ? ".on" : ""), { onmousedown: (e) => e.button === 0 && showTab("term:" + t.id), title: info?.alive ? "Running" : "Ended" },
        h("span", { style: { color: info?.alive ? "var(--green)" : "var(--faint)" } }, t.glyph), t.label,
        h("span.x", { onmousedown: (e) => e.stopPropagation(), onclick: (e) => { e.stopPropagation(); act("term/close", { term: t.id }); if (tabName === "term:" + t.id) showTab("output"); }, title: "Close it" }, "×")));
    }
    tabsBar.append(h("div.fill"));
    moveInk();
  }
  /** The line under the open tab slides from the one before. */
  function moveInk() {
    const was = tabsBar._ink;
    const ink = h("i.ink");
    tabsBar.append(ink);
    const place = (x, w, anim) => { ink.style.transition = anim ? "" : "none"; ink.style.transform = `translateX(${x}px)`; ink.style.width = `${w}px`; };
    if (was) place(was.x, was.w, false);
    requestAnimationFrame(() => {
      const on = tabsBar.querySelector(".tab.on");
      if (!on) { ink.style.width = "0"; return; }
      tabsBar._ink = { x: on.offsetLeft, w: on.offsetWidth };
      if (!was) place(on.offsetLeft, on.offsetWidth, false);
      else { void ink.offsetWidth; place(on.offsetLeft, on.offsetWidth, true); }
    });
  }

  function drawHead(f) {
    const sig = JSON.stringify([f.name, f.branch, f.changed, f.ahead, f.upstream, f.pinned, f.agent, f.access, f.model, f.alive, f.paused, f.running, f.pending, f.interrupted, f.session, f.terms, R().remote, f.main, f.has_access, G.st.agents.length]);
    if (head.dataset.sig === sig) return;
    head.dataset.sig = sig;
    head.textContent = "";
    const canRun = !f.alive && (f.pending > 0 || f.interrupted);
    const pills = h("div.pills", h("span.pill", "⎇ " + (f.branch || "detached")));
    if (f.changed) pills.append(h("span.pill.amber", { title: "Files changed, not committed" }, `±${f.changed} changed`));
    if (f.ahead) pills.append(h("span.pill.blue", { title: "Commits not pushed yet" }, `↑${f.ahead} to push`));
    if (!f.main && R().remote && !f.upstream) pills.append(h("span.pill", { title: `The branch isn't on ${R().remote} yet` }, "local only"), h("button.small.ghost", { onclick: () => act("feature/publish", { repo: G.repo, wt }) }, `Push to ${R().remote}`));
    const agentSel = h("select.compact", { title: "The agent that runs this feature's prompts", onchange: (e) => act("feature/agent", { repo: G.repo, wt, agent: e.target.value }).then(() => toast(`${f.name} now uses ${agentLabel(e.target.value)}. The next prompt starts a new conversation.`)) },
      G.st.agents.map((a) => h("option", { value: a.key, selected: a.key === f.agent }, a.label + (a.installed ? "" : " (not installed)"))));
    const accSel = h("select.compact", { disabled: !f.has_access, title: f.has_access ? accessHelp(f) : `${f.agent_label}'s run line in config.toml has no {access}, so it decides this itself`,
      onchange: (e) => act("feature/access", { repo: G.repo, wt, access: e.target.value }).then(() => { if (e.target.value === "all") toast(`${f.name}: the agent may now do anything on this computer without asking.`, "warn"); }) },
      G.st.access.map((a) => h("option", { value: a.key, selected: a.key === f.access }, a.label)));
    const agentOpen = f.terms.agent && G.st.terms.find((t) => t.id === f.terms.agent)?.alive;
    const modelSw = modelToggle(f);
    head.append(
      h("h1", featureDot(f), h("span.t", { title: f.path, ondblclick: () => renameDialog(f) }, f.main ? f.branch || f.name : f.name), f.pinned ? h("span", { style: { color: "var(--star)" } }, "★") : null),
      pills,
      h("div.tools",
        agentSel, accSel, modelSw,
        h("button" + (canRun ? ".primary" : ""), { disabled: !canRun, onclick: () => act("queue/run", { repo: G.repo, wt }), title: "Run the queue (r)" }, "▶ Run"),
        h("button", { disabled: !f.alive || f.paused, onclick: () => act("queue/pause", { repo: G.repo, wt }).then(() => toast("Pausing after the current task")), title: "Pause after the current task (p)" }, f.alive && f.paused ? "‖ Pausing…" : "‖ Pause"),
        h("button", { disabled: !f.alive, onclick: () => act("queue/stop", { repo: G.repo, wt }).then(() => toast("Stopped. The task is back in the queue.")), title: "Stop now (x)" }, "■ Stop"),
        h("button", { onclick: () => openAgent(f), title: "Talk to the agent here, continuing the queue's conversation (o)" }, agentOpen ? `● ${f.agent_label}` : `Open ${f.agent_label}`),
        h("button.ghost", { onclick: () => openTerm({ kind: "shell", repo: G.repo, wt }, wt), title: "A shell in the feature's folder (t)" }, "$ Shell"),
        h("button.ghost.icon", { onclick: (e) => featureMenu(e, f), title: "More" }, "⋯")));
  }

  function modelToggle(f) {
    const models = agentModels(f);
    if (!models.length) return null;
    return h("div.seg.model", { title: `The model ${f.agent_label} uses for this feature's prompts (m cycles). "default" is ${f.agent_label}'s own.` },
      h("span.lbl", "model"),
      ["", ...models].map((m) => h("button" + (m === (f.model || "") ? ".on" : ""), { onclick: () => setModel(f, m) }, m || "default")));
  }

  function drawQueue(f) {
    qtitle.textContent = f.total ? `${f.done}/${f.total}` : "";
    clearBtn.hidden = !f.tasks.some((t) => t.status === "done" || t.status === "skipped");
    qempty.hidden = f.tasks.length > 0;
    const shown = outputTarget(f, state);
    keyed(list, f.tasks, (t) => t.id, (t) => JSON.stringify([t, shown === t.id, f.alive, t.status === "running" ? Math.floor(Date.now() / 1000) : 0]), (t) => taskRow(f, t, shown === t.id, () => { state.pick = t.id; showTab("output"); tabObj.update?.(feature(wt)); drawQueue(feature(wt)); }));
    const at = R().at_end;
    hold.hidden = !f.hold;
    if (f.hold) {
      const sig = JSON.stringify([f.waiting, at]);
      if (hold.dataset.sig !== sig) {
        hold.dataset.sig = sig;
        hold.className = "hold" + (f.waiting ? " waiting" : "");
        hold.textContent = "";
        hold.append(h("div.grow", f.waiting ? "Tasks done. " : "When you're done adding: ", h("span.ends", at.join(" → "))),
          h("button.small" + (f.waiting ? ".primary" : ""), { onclick: () => act("queue/done", { repo: G.repo, wt }), title: `That's all the tasks for now: once the queue is empty, run ${at.join(" → ")}` }, "Done adding"));
      }
    }
    const r = R();
    const parts = [];
    if (r.after_each.length) parts.push("after each prompt: " + r.after_each.join(", "));
    if (r.at_end.length) parts.push("when done: " + r.at_end.join(" → "));
    if (r.base_moved?.length) parts.push("when main moves on: " + r.base_moved.join(", "));
    defaults.textContent = (parts.join("  ·  ") || "no default tasks") + "  (edit)";
  }

  let tick = null;
  const view = {
    el,
    update() {
      const f = feature(wt);
      if (!f) return;
      drawHead(f);
      drawQueue(f);
      if (!tabObj) {
        let want = G.tab[wt] || "output";
        if (want.startsWith("term:") && !Object.values(f.terms).includes(want.slice(5))) want = "output";
        showTab(want);
      } else {
        if (tabName.startsWith("term:") && !Object.values(f.terms).includes(tabName.slice(5))) showTab("output");
        drawTabs(f);
        tabObj.update?.(f);
      }
    },
    destroy() { tabObj?.destroy?.(); clearInterval(tick); composer.destroy(); },
    showTab,
    focusComposer: () => composer.focus(),
  };
  tick = setInterval(() => { const f = feature(wt); if (f && f.running) drawQueue(f); }, 1000);
  return view;
}

function accessHelp(f) {
  const a = G.st.access.find((x) => x.key === f.access);
  return a ? `${f.agent_label}: ${a.help[f.grove_prompts ? "grove_prompts" : ""]} Changes apply from the next prompt.` : "";
}

function outputTarget(f, state) {
  if (state.pick && f.tasks.find((t) => t.id === state.pick)) return state.pick;
  state.pick = null;
  const running = f.tasks.find((t) => t.status === "running");
  if (running) return running.id;
  const started = f.tasks.filter((t) => t.started).sort((a, b) => b.started - a.started);
  return started[0]?.id || null;
}

const STATUS = { pending: "·", done: "✓", failed: "✗", skipped: "–" };
const GROUPS = { on_create: "on create", before_each: "before", after_each: "after", at_end: "at end", base_moved: "base moved", fix: "fix" };

function taskRow(f, t, on, pick) {
  const st = h("span.st." + t.status, t.status === "running" ? (f.alive ? spinner() : "⚠") : STATUS[t.status] || "·");
  const info = [];
  if (t.auto) info.push(GROUPS[t.group] || t.group);
  if (t.status === "running" && t.started) info.push(dur(t.started));
  else if (t.started && t.finished) info.push(dur(t.started, t.finished));
  if (t.status === "failed" && t.exit_code !== null) info.push(`exit ${t.exit_code}`);
  if (t.note) info.push(t.note);
  if (t.images?.length) info.push(`📎 ${plural(t.images.length, "image")}`);
  const op = (name, extra = {}) => (e) => { e.stopPropagation(); act("task/op", { repo: G.repo, wt: f.key, id: t.id, op: name, ...extra }); };
  const ops = h("div.ops");
  if (t.status === "pending") ops.append(h("button.ghost", { onclick: op("up"), title: "Earlier" }, "↑"), h("button.ghost", { onclick: op("down"), title: "Later" }, "↓"));
  if (t.status === "pending" || t.status === "failed") ops.append(h("button.ghost", { onclick: (e) => { e.stopPropagation(); editTaskDialog(f, t); }, title: "Edit" }, "✎"));
  if (["failed", "done", "skipped"].includes(t.status)) ops.append(h("button.ghost", { onclick: op("retry"), title: "Run it again" }, "↻"));
  if (t.status === "pending" || t.status === "failed") ops.append(h("button.ghost", { onclick: op("skip"), title: "Skip it" }, "⤼"));
  if (t.status !== "running") ops.append(h("button.ghost", { onclick: op("remove"), title: "Remove it" }, "✕"));
  return h(`div.task.${t.status}${t.auto ? ".auto" : ""}${on ? ".on" : ""}`, { onclick: pick, title: t.text },
    st,
    h("div.body", h("div.title", h("span.kind." + t.kind, t.kind === "prompt" ? "✦" : "$"), t.title), info.length ? h("div.info", info.map((i) => h("span", i))) : null),
    ops);
}

const IMAGE_ACCEPT = "image/png,image/jpeg,image/gif,image/webp,image/svg+xml";
const attachmentUrl = (wt, t, n) => "/api/attachment?" + new URLSearchParams({ repo: G.repo, wt, task: t.id, n });

function makeComposer(wt) {
  let kind = localStorage.getItem("grove.kind") === "shell" ? "shell" : "prompt";
  const ta = h("textarea", { rows: 2, spellcheck: true });
  const seg = h("div.seg");
  const hint = h("span.hint");
  const addBtn = h("button.small.primary", { onclick: () => submit() }, "Add");
  // images going along with the prompt: 📎, pasted, or dropped on the box
  let pics = [];
  const picker = h("input", { type: "file", accept: IMAGE_ACCEPT, multiple: true, hidden: true, onchange: () => { addPics(picker.files); picker.value = ""; } });
  const clip = h("button.ghost.small.icon.clip", { onclick: () => picker.click(), title: "Attach images: a diagram, a screenshot (or paste or drop them here)" }, "📎");
  const thumbs = h("div.thumbs");
  function drawPics() {
    thumbs.textContent = "";
    thumbs.hidden = !pics.length;
    pics.forEach((p, i) => thumbs.append(h("div.thumb", { title: p.name }, h("img", { src: p.data, alt: p.name }),
      h("button.x", { onclick: () => { pics.splice(i, 1); drawPics(); }, title: "Leave it out" }, "✕"))));
  }
  function addPics(files) {
    for (const file of files || []) {
      if (!file.type.startsWith("image/")) { toast(`${file.name || "That"} isn't an image: only images can go along with a prompt.`, "warn"); continue; }
      if (file.size > 15 * 1024 * 1024) { toast(`${file.name} is bigger than 15 MB.`, "warn"); continue; }
      if (pics.length >= 10) { toast("At most 10 images for one prompt.", "warn"); break; }
      if (kind !== "prompt") { kind = "prompt"; localStorage.setItem("grove.kind", kind); draw(); }
      const name = file.name || `pasted-${pics.length + 1}.${(file.type.split("/")[1] || "png").replace("jpeg", "jpg").replace("svg+xml", "svg")}`;
      const r = new FileReader();
      r.onload = () => { pics.push({ name, data: r.result }); drawPics(); };
      r.readAsDataURL(file);
    }
  }
  function draw() {
    ta.className = kind === "shell" ? "shell" : "";
    ta.placeholder = kind === "prompt" ? "Tell the agent what to do next… (paste or drop images to attach them)" : "A command to run in the feature's folder, e.g. npm test";
    clip.hidden = kind !== "prompt";
    thumbs.classList.toggle("off", kind !== "prompt");
    seg.textContent = "";
    seg.append(h("button" + (kind === "prompt" ? ".on" : ""), { onclick: () => { kind = "prompt"; localStorage.setItem("grove.kind", kind); draw(); ta.focus(); }, title: "Sent to the agent" }, "✦ Prompt"),
      h("button" + (kind === "shell" ? ".on" : ""), { onclick: () => { kind = "shell"; localStorage.setItem("grove.kind", kind); draw(); ta.focus(); }, title: "Run in a shell" }, "$ Shell"));
    hint.innerHTML = `<kbd>↵</kbd> add · <kbd>⇧↵</kbd> new line`;
  }
  function grow() { ta.style.height = "auto"; ta.style.height = Math.min(260, ta.scrollHeight + 2) + "px"; }
  async function submit() {
    const text = ta.value.trim();
    const images = kind === "prompt" ? pics : [];
    if (!text && !images.length) return;
    addBtn.disabled = true;
    try {
      await act("task/add", { repo: G.repo, wt, kind, text, images });
      ta.value = "";
      pics = []; drawPics();
      localStorage.removeItem("grove.draft." + wt);
      grow();
    } finally { addBtn.disabled = false; ta.focus(); }
  }
  ta.value = localStorage.getItem("grove.draft." + wt) || "";
  ta.addEventListener("input", () => { grow(); localStorage.setItem("grove.draft." + wt, ta.value); });
  ta.addEventListener("paste", (e) => {
    const files = [...(e.clipboardData?.files || [])].filter((f) => f.type.startsWith("image/"));
    if (files.length) { e.preventDefault(); addPics(files); }
  });
  ta.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing && !e.altKey) { e.preventDefault(); submit(); }
    if (e.key === "Escape") ta.blur();
  });
  draw();
  drawPics();
  setTimeout(grow);
  const box = h("div.box", ta, thumbs, h("div.bar", seg, clip, picker, hint, addBtn));
  box.addEventListener("dragover", (e) => { if ([...e.dataTransfer.types].includes("Files")) { e.preventDefault(); box.classList.add("drop"); } });
  box.addEventListener("dragleave", (e) => { if (!box.contains(e.relatedTarget)) box.classList.remove("drop"); });
  box.addEventListener("drop", (e) => { if (!e.dataTransfer.files.length) return; e.preventDefault(); box.classList.remove("drop"); addPics(e.dataTransfer.files); });
  return { el: box, focus: () => ta.focus(), destroy() {} };
}

/** One ask, a little at a time: a question's options are one click each, and several questions come one after the other. */
function askCard(f, a) {
  const send = (reply) => act("ask/answer", { repo: G.repo, wt: f.key, id: a.id, reply });
  const card = h("div.ask");
  const more = (label, fill) => { // what you rarely need waits behind a link
    const link = h("button.link", { onclick: () => { link.replaceWith(fill()); } }, label);
    return link;
  };
  if (a.kind !== "question") {
    const instead = () => {
      const inp = h("input", { placeholder: "Tell it what to do instead, then Enter", onkeydown: (e) => { if (e.key === "Enter" && inp.value.trim()) send({ allow: false, message: inp.value.trim() }); } });
      setTimeout(() => inp.focus());
      return inp;
    };
    card.append(h("div.ask-q", `${f.agent_label} wants to ${a.what}`),
      a.detail ? h("pre", a.detail) : null,
      h("div.btns",
        h("button.small.success", { onclick: () => send({ allow: true }) }, "Allow"),
        h("button.small.danger", { onclick: () => send({ allow: false }) }, "Don't allow"),
        h("span.grow"),
        more("More…", () => h("div.btns.wide",
          h("button.small", { onclick: () => send({ allow: true, always: true }), title: "Allow this now, and the same kind of thing in this feature from now on" }, `Always allow ${a.rule} here`),
          instead()))));
    return card;
  }
  const qs = a.questions || [];
  const d = INBOX.drafts.get(a.id) || { step: 0, picked: qs.map(() => []) };
  INBOX.drafts.set(a.id, d);
  function finish() {
    const answers = {};
    qs.forEach((q, i) => { answers[String(q.question || "")] = d.picked[i].join(", "); });
    send({ answers });
  }
  function next() { if (d.step < qs.length - 1) { d.step++; draw(); } else finish(); }
  function draw() {
    const i = d.step, q = qs[i] || {}, multi = !!q.multiSelect, picked = d.picked[i];
    card.textContent = "";
    if (qs.length > 1) { // where you are: the questions as steps, the answered ones can be gone back to
      card.append(h("div.steps", qs.map((x, j) => h("button.step" + (j === i ? ".on" : "") + (d.picked[j].length ? ".done" : ""),
        { disabled: j > i && !d.picked.slice(0, j).every((p) => p.length), onclick: () => { d.step = j; draw(); }, title: String(x.question || "") },
        (d.picked[j].length && j !== i ? "✓ " : "") + (x.header || `Question ${j + 1}`))),
        h("span.of", `${i + 1} of ${qs.length}`)));
    }
    card.append(h("div.ask-q", String(q.question || "")));
    const opts = h("div.opts");
    for (const o of q.options || []) {
      const label = String(o.label || "");
      const on = picked.includes(label);
      opts.append(h("button.opt" + (on ? ".on" : ""), { onclick: () => {
        if (multi) { d.picked[i] = on ? picked.filter((x) => x !== label) : [...picked, label]; draw(); return; }
        d.picked[i] = [label]; next();
      } }, h("span.mark", multi ? (on ? "☑" : "☐") : on ? "●" : "○"), h("span.grow", h("span.l", label), o.description ? h("span.d", String(o.description)) : null)));
    }
    const own = picked.find((x) => !(q.options || []).some((o) => o.label === x));
    card.append(opts);
    const foot = h("div.btns");
    if (i > 0) foot.append(h("button.link", { onclick: () => { d.step--; draw(); } }, "← Back"));
    foot.append(own ? h("span.faint", `Your answer: ${own}`) : more("Something else…", () => {
      const inp = h("input", { placeholder: "Your own answer, then Enter", onkeydown: (e) => {
        if (e.key !== "Enter" || !inp.value.trim()) return;
        d.picked[i] = multi ? [...picked, inp.value.trim()] : [inp.value.trim()];
        next();
      } });
      setTimeout(() => inp.focus());
      return inp;
    }));
    foot.append(h("span.grow"), h("button.link", { onclick: () => send({ allow: false }), title: "Don't answer: it carries on without one" }, "Skip"));
    if (multi) foot.append(h("button.small.primary", { disabled: !picked.length, onclick: next }, i < qs.length - 1 ? "Next →" : "Send"));
    card.append(foot);
  }
  draw();
  return card;
}

function featureMenu(e, f) {
  const items = [
    [f.pinned ? "Unpin" : "Pin to the top", () => act("feature/pin", { repo: G.repo, wt: f.key }), "P"],
    ["Rename…", () => renameDialog(f)],
    ["New conversation", () => act("feature/fresh", { repo: G.repo, wt: f.key }).then(() => toast("The next prompt starts a fresh conversation")), "", !f.session],
    ["Open in your editor", () => act("feature/editor", { repo: G.repo, wt: f.key }).then((r) => r.term && go({ kind: "term", term: r.term }))],
    ["Deploy to Alf…", () => deployDialog(f.key)],
    null,
    ["Remove feature…", () => removeFeatureDialog(f), "", f.main, "danger"],
  ];
  menu(e.currentTarget, items, e.type === "contextmenu" ? { x: e.clientX, y: e.clientY } : null);
}

/** A small menu under its button, or at the mouse (a right-click). */
function menu(anchor, items, at = null) {
  const r = anchor.getBoundingClientRect();
  const place = at ? { top: Math.min(at.y, innerHeight - 40 * items.length) + "px", left: Math.min(at.x, innerWidth - 228) + "px" }
    : { top: r.bottom + 4 + "px", right: Math.max(8, innerWidth - r.right) + "px" };
  const box = h("div.dlg", { style: { position: "fixed", ...place, width: "220px", padding: "4px", zIndex: 70, maxHeight: "none" } });
  const close = () => { box.remove(); document.removeEventListener("mousedown", out, true); };
  const out = (e) => { if (!box.contains(e.target)) close(); };
  for (const it of items) {
    if (!it) { box.append(h("div", { style: { borderTop: "1px solid var(--border)", margin: "4px 0" } })); continue; }
    const [label, fn, key, disabled, cls] = it;
    box.append(h("div.item" + (cls ? "." + cls : ""), { style: { minHeight: "28px", color: cls === "danger" ? "var(--red)" : "", opacity: disabled ? ".4" : "", pointerEvents: disabled ? "none" : "" }, onclick: () => { close(); fn(); } },
      h("span.grow", label), key ? h("kbd", key) : null));
  }
  document.body.append(box);
  setTimeout(() => document.addEventListener("mousedown", out, true));
}

// ---------------------------------------------------------------- Output

function outputTab(wt, state) {
  const title = h("span.title.grow");
  const pics = h("div.pics");
  const followBtn = h("button.small", { onclick: () => { state.pick = null; tab.update(feature(wt)); } }, "Follow the queue");
  const out = h("div.out");
  const el = h("div.view", h("div.subbar", title, followBtn), pics, out);
  let shown = null, offset = 0, busy = false, timer = null, dead = false;
  async function pump() {
    if (busy || dead || !shown) return;
    busy = true;
    clearTimeout(timer);
    try {
      const want = shown;
      const r = await get("log", { repo: G.repo, wt, task: want, offset });
      if (want !== shown || dead) return;
      if (r.reset) { out.textContent = ""; }
      const stick = out.scrollHeight - out.scrollTop - out.clientHeight < 40;
      const live = offset > 0 && !r.reset; // what arrives as it's written fades in; a whole log at once doesn't
      for (const it of r.items) {
        if (it.md !== undefined) out.append(h("div.md" + (live ? ".new" : ""), { html: it.md }));
        else {
          let box = out.lastElementChild;
          if (!box || !box.classList.contains("text")) { box = h("div.text"); out.append(box); }
          for (const line of it.text) box.append(h("div" + (live ? ".new" : ""), { html: line || "" }));
        }
      }
      offset = r.offset;
      if (stick && r.items.length) out.scrollTop = out.scrollHeight;
      const f = feature(wt), t = f?.tasks.find((x) => x.id === shown);
      if (r.offset < r.size || (t && t.status === "running")) timer = setTimeout(pump, r.offset < r.size ? 150 : 900);
    } catch (e) {
      timer = setTimeout(pump, 3000);
    } finally { busy = false; }
  }
  const tab = {
    el,
    update(f) {
      if (!f) return;
      const target = outputTarget(f, state);
      followBtn.hidden = !state.pick;
      const t = f.tasks.find((x) => x.id === target);
      title.textContent = "";
      if (t) title.append(h("span", t.title), h("span.muted", `  ${t.status}${t.status === "running" && t.started ? " · " + dur(t.started) : ""}`));
      else title.append(h("span.muted", "Nothing has run here yet."));
      const picSig = t ? JSON.stringify([t.id, t.images]) : "";
      if (pics.dataset.sig !== picSig) {
        pics.dataset.sig = picSig;
        pics.textContent = "";
        (t?.images || []).forEach((name, n) => pics.append(h("a.thumb", { href: attachmentUrl(wt, t, n), target: "_blank", rel: "noopener", title: `${name}: open it full size` },
          h("img", { src: attachmentUrl(wt, t, n), alt: name, loading: "lazy" }), h("span", name))));
        pics.hidden = !pics.children.length;
      }
      if (target !== shown) {
        shown = target; offset = 0; out.textContent = "";
        if (!target) out.append(h("div.empty", h("p", "What the agent says and does shows up here, as it works.")));
      }
      pump();
    },
    destroy() { dead = true; clearTimeout(timer); },
  };
  return tab;
}

// ---------------------------------------------------------------- Changes

function changesTab(wt) {
  const pickSel = h("select.compact", { onchange: () => { pick = pickSel.value; file = ""; load(); } });
  const fullBtn = h("button.small.ghost", { onclick: () => large(!el.classList.contains("full")), title: "Large: the whole window (Esc: back)" }, "⤢ Large");
  const tree = h("div.ftree");
  const diff = h("div.diff");
  const count = h("span.muted");
  const box = h("div.changes", tree, grip(tree, "ftree", 160, (b) => b.width - 240), diff);
  const el = h("div.view.changes-view", h("div.subbar", h("span", "Changes:"), pickSel, count, h("span.grow"), h("button.small.ghost", { onclick: () => load(), title: "Look again" }, "↻"), fullBtn), box);
  let pick = "", file = "", files = [], last = 0, dead = false, loading = false;
  const esc2 = (e) => { if (e.key === "Escape" && el.classList.contains("full") && !$("#modal-root").children.length) large(false); };
  function large(on) { el.classList.toggle("full", on); fullBtn.textContent = on ? "⤡ Smaller" : "⤢ Large"; }
  document.addEventListener("keydown", esc2);
  async function load() {
    if (loading || dead) return;
    loading = true;
    try {
      const r = await get("changes", { repo: G.repo, wt, pick });
      if (dead) return;
      pick = r.picked;
      pickSel.textContent = "";
      for (const x of r.ranges) pickSel.append(h("option", { value: x.key, selected: x.key === pick }, (x.kind === "prompt" ? "✦ " : x.kind === "shell" ? "$ " : "") + x.label));
      files = r.files;
      count.textContent = files.length ? plural(files.length, "file") : "";
      drawTree();
      await showDiff();
    } catch (e) {
      diff.textContent = "";
      diff.append(h("div.empty", h("p", e.message)));
    } finally { loading = false; last = Date.now(); }
  }
  function drawTree() {
    tree.textContent = "";
    if (!files.length) { tree.append(h("div.empty", h("p", pick === "branch" || pick === "head" ? "No changes yet." : "Nothing changed."))); return; }
    tree.append(h("div.f" + (file === "" ? ".on" : ""), { onclick: () => { file = ""; drawTree(); showDiff(); } }, h("span.s", "∗"), h("span.nm", "All files"),
      h("span.nums", h("span.a", "+" + files.reduce((a, f) => a + f.added, 0)), h("span.d", "−" + files.reduce((a, f) => a + f.removed, 0)))));
    let dir = null;
    for (const f of files) {
      const d = f.path.includes("/") ? f.path.slice(0, f.path.lastIndexOf("/")) : "";
      if (d !== dir) { dir = d; if (d) tree.append(h("div.dir", d + "/")); }
      tree.append(h("div.f" + (file === f.path ? ".on" : ""), { onclick: () => { file = f.path; drawTree(); showDiff(); }, title: f.old_path ? `${f.old_path} → ${f.path}` : f.path },
        h("span.s." + (f.status === "?" ? "A" : f.status), f.status === "?" ? "U" : f.status),
        h("span.nm", { style: { paddingLeft: d ? "8px" : "" } }, f.path.slice(d ? d.length + 1 : 0)),
        f.binary ? h("span.nums.faint", "bin") : h("span.nums", h("span.a", "+" + f.added), h("span.d", "−" + f.removed))));
    }
  }
  async function showDiff() {
    if (!files.length) { diff.textContent = ""; return; }
    try {
      const r = await get("diff", { repo: G.repo, wt, pick, file });
      drawDiff(diff, r.diff);
    } catch (e) { diff.textContent = e.message; }
  }
  load();
  return {
    el,
    update() { if (Date.now() - last > 4000) load(); },
    destroy() { dead = true; document.removeEventListener("keydown", esc2); },
  };
}

function drawDiff(box, text) {
  const rows = [];
  let o = 0, n = 0;
  for (const line of text.split("\n")) {
    if (line.startsWith("diff --git")) { const m = line.match(/ b\/(.*)$/); rows.push(`<tr class="file"><td colspan="3">${esc(m ? m[1] : line)}</td></tr>`); continue; }
    if (/^(index |--- |\+\+\+ |new file|deleted file|similarity|rename |old mode|new mode|Binary)/.test(line)) { if (line.startsWith("Binary")) rows.push(`<tr class="meta"><td></td><td></td><td class="c">${esc(line)}</td></tr>`); continue; }
    const m = line.match(/^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@(.*)/);
    if (m) { o = +m[1]; n = +m[2]; rows.push(`<tr class="hunk"><td class="ln">…</td><td class="ln">…</td><td class="c">${esc(line)}</td></tr>`); continue; }
    if (line.startsWith("+")) rows.push(`<tr class="add"><td class="ln"></td><td class="ln">${n++}</td><td class="c">${esc(line)}</td></tr>`);
    else if (line.startsWith("-")) rows.push(`<tr class="del"><td class="ln">${o++}</td><td class="ln"></td><td class="c">${esc(line)}</td></tr>`);
    else if (line.startsWith("\\")) rows.push(`<tr class="meta"><td></td><td></td><td class="c">${esc(line)}</td></tr>`);
    else if (line.startsWith("…")) rows.push(`<tr class="meta"><td></td><td></td><td class="c">${esc(line)}</td></tr>`);
    else if (line || o || n) { rows.push(`<tr><td class="ln">${o++}</td><td class="ln">${n++}</td><td class="c">${esc(line)}</td></tr>`); }
  }
  box.innerHTML = `<table>${rows.join("")}</table>`;
  box.scrollTop = 0;
}

// ---------------------------------------------------------------- Preview & Files (on the preview port: another origin)

function previewOrigin() {
  const l = G.st.links;
  if (l.preview) return l.preview;
  return `${location.protocol}//${location.hostname}:${l.preview_port}`;
}
function previewUrl(port, page = "/") {
  return `${previewOrigin()}/_grove/go?` + new URLSearchParams({ k: G.st.links.pkey, port, path: page || "/" });
}
function fileUrl(src, view = false) {
  return previewOrigin() + src + (src.includes("?") ? "&" : "?") + "k=" + encodeURIComponent(G.st.links.pkey) + (view ? "&view=1" : "");
}

const PREVIEW = {}; // wt -> {port, page}

function previewTab(wt) {
  const chips = h("div.chips");
  const addr = h("input", { placeholder: "/", onkeydown: (e) => { if (e.key === "Enter") { const p = PREVIEW[wt]; if (p) { p.page = addr.value.startsWith("/") ? addr.value : "/" + addr.value; load(); } } } });
  const frameBox = h("div", { style: { flex: 1, display: "flex", minHeight: 0 } });
  const portIn = h("input", { placeholder: "port", style: { width: "90px" }, onkeydown: (e) => { if (e.key === "Enter" && +portIn.value) { PREVIEW[wt] = { port: +portIn.value, page: "/" }; load(); } } });
  const el = h("div.view",
    h("div.subbar", chips,
      h("div.addr", h("span", "localhost:"), h("span.port", ""), addr),
      h("button.small.ghost.icon", { onclick: () => load(true), title: "Reload" }, "↻"),
      h("button.small.ghost.icon", { onclick: () => { const p = PREVIEW[wt]; if (p) window.open(previewUrl(p.port, p.page), "_blank"); }, title: "Open in a new tab" }, "↗")),
    frameBox);
  let shownKey = null;
  function load(force = false) {
    const p = PREVIEW[wt];
    $(".port", el).textContent = p ? p.port : "";
    addr.value = p ? p.page : "";
    const key = p ? `${p.port}${p.page}` : "";
    if (key === shownKey && !force) return;
    shownKey = key;
    frameBox.textContent = "";
    if (!p) {
      frameBox.append(h("div.empty", h("h2", "No dev server here yet"),
        h("p", "When something in this feature's folder listens on a port (npm run dev, say), it shows up here. Ask the agent to start it, or run it in the Shell."),
        h("div.row", { style: { justifyContent: "center" } }, h("span.muted", "Or a port:"), portIn, h("button.small", { onclick: () => { if (+portIn.value) { PREVIEW[wt] = { port: +portIn.value, page: "/" }; load(); } } }, "Show"))));
      return;
    }
    frameBox.append(h("iframe.frame", { src: previewUrl(p.port, p.page), allow: "clipboard-read; clipboard-write; fullscreen", title: "Preview" }));
  }
  const tab = {
    el,
    update(f) {
      const ports = f.ports.map((x) => x.port);
      if (!PREVIEW[wt] && ports.length) PREVIEW[wt] = { port: ports[0], page: "/" };
      const sig = JSON.stringify([f.ports, PREVIEW[wt]?.port]);
      if (chips.dataset.sig !== sig) {
        chips.dataset.sig = sig;
        chips.textContent = "";
        for (const x of f.ports) chips.append(h("div.chip" + (PREVIEW[wt]?.port === x.port ? ".on" : ""), { onclick: () => { PREVIEW[wt] = { port: x.port, page: "/" }; chips.dataset.sig = ""; tab.update(feature(wt)); }, title: x.command || "" }, h("span.dot.live"), `:${x.port}`, x.name ? h("span.faint", x.name) : null));
      }
      load();
    },
  };
  return tab;
}

function filesTab(wt) {
  const list = h("div.flist");
  const stage = h("div.stage");
  const bar = h("div.subbar");
  const el = h("div.files", list, grip(list, "ftree", 160, (b) => b.width - 240), h("div.viewer", bar, stage));
  let items = [], sel = "", last = 0, dead = false;
  async function load() {
    try {
      const r = await get("files", { repo: G.repo, wt });
      if (dead) return;
      items = [...r.shown.map((x) => ({ ...x, shown: true })), ...r.images];
      if (!sel || !items.find((x) => idOf(x) === sel)) sel = items[0] ? idOf(items[0]) : "";
      draw();
    } catch (e) { list.textContent = e.message; }
    last = Date.now();
  }
  const idOf = (x) => x.id || x.path;
  function draw() {
    list.textContent = "";
    const shown = items.filter((x) => x.shown), images = items.filter((x) => !x.shown);
    list.append(h("h3", "Shown to you"));
    if (!shown.length) list.append(h("div.qempty", "Nothing yet. Agents show you things with grove's show tool: a page, a picture, a file."));
    for (const x of shown) list.append(fileItem(x));
    list.append(h("h3", "Pictures changed lately"));
    if (!images.length) list.append(h("div.qempty", "No others changed today."));
    for (const x of images) list.append(fileItem(x));
    showSel();
  }
  function fileItem(x) {
    const kind = x.kind === "page" ? "page" : x.kind === "link" ? "link" : x.type;
    const thumb = h("div.thumb", kind === "image" ? null : { page: "web", link: "↗", video: "▶", pdf: "pdf", markdown: "md", text: "txt" }[kind] || "file");
    if (kind === "image") thumb.style.backgroundImage = `url("${fileUrl(x.src)}")`;
    const name = x.kind === "page" ? `localhost:${x.port}${x.page || ""}` : x.kind === "link" ? x.url : x.name;
    return h("div.fitem" + (sel === idOf(x) ? ".on" : ""), { onclick: () => { sel = idOf(x); draw(); } }, thumb,
      h("div.grow", h("div.nm", name), h("div.cap", x.caption || (x.by ? `${x.by} · ${ago(x.time)}` : x.time ? ago(x.time) : x.path || ""))));
  }
  function showSel() {
    const x = items.find((i) => idOf(i) === sel);
    bar.textContent = ""; stage.textContent = "";
    if (!x) { stage.append(h("div.empty", h("p", "Pick something on the left."))); return; }
    if (x.kind === "page") {
      bar.append(h("span.title.grow", `localhost:${x.port}${x.page || "/"}`), h("button.small", { onclick: () => { PREVIEW[wt] = { port: x.port, page: x.page || "/" }; current.showTab("preview"); } }, "Open in Preview"));
      stage.append(h("iframe", { src: previewUrl(x.port, x.page) }));
      return;
    }
    if (x.kind === "link") {
      bar.append(h("span.title.grow", x.url));
      stage.append(h("div.empty", h("p", x.caption || "A page on the web."), h("a.btn", { href: x.url, target: "_blank", rel: "noopener" }, "Open it ↗")));
      return;
    }
    const url = fileUrl(x.src);
    bar.append(h("span.title.grow", x.path || x.name), x.caption ? h("span.muted.ellipsis", x.caption) : null, h("a.btn.small", { href: url, target: "_blank", rel: "noopener", class: "btn" }, "↗"));
    if (x.type === "image") { const img = h("img", { src: url, onclick: () => img.classList.toggle("zoom") }); stage.append(img); }
    else if (x.type === "video") stage.append(h("video", { src: url, controls: true }));
    else if (x.type === "markdown" || x.type === "text") stage.append(h("iframe.dark", { src: fileUrl(x.src, true) }));
    else stage.append(h("iframe", { src: url }));
  }
  load();
  return { el, update() { if (Date.now() - last > 5000) load(); }, destroy() { dead = true; }, reload: load };
}

/** An agent showed something in the feature you're looking at: show it (unless you don't follow). */
async function watchShown() {
  const v = G.view;
  if (v.kind !== "feature" || !G.follow) return;
  const f = feature(v.wt);
  if (!f) return;
  try {
    const r = await get("files", { repo: G.repo, wt: v.wt });
    const newest = r.shown[0];
    if (!newest) return;
    const seen = G.shownSeen[v.wt] || 0;
    if (newest.time > seen) {
      G.shownSeen[v.wt] = newest.time;
      localStorage.setItem("grove.shown", JSON.stringify(G.shownSeen));
      if (!seen || newest.time < G.started) return; // from before this page: not news
      if (newest.kind === "page") { PREVIEW[v.wt] = { port: newest.port, page: newest.page || "/" }; current?.showTab?.("preview"); }
      else if (newest.kind === "link") toast(`${newest.by || "The agent"} shows you ${newest.url}`, "info", [{ label: "Open ↗", fn: () => window.open(newest.url, "_blank") }]);
      else current?.showTab?.("files");
    }
  } catch { /* later */ }
}

// ---------------------------------------------------------------- terminals

const THEME = {
  background: "#0D1017", foreground: "#D6DAE4", cursor: "#D6DAE4", cursorAccent: "#0D1017", selectionBackground: "rgba(122,162,255,0.35)",
  black: "#1A1F2B", red: "#FF6B7A", green: "#5BD69A", yellow: "#F2B950", blue: "#7AA2FF", magenta: "#B49CFF", cyan: "#5EEAD4", white: "#D6DAE4",
  brightBlack: "#4E566A", brightRed: "#FF8FA3", brightGreen: "#73E6AC", brightYellow: "#F2C485", brightBlue: "#94B4FF", brightMagenta: "#CDB2FA", brightCyan: "#A3DEFF", brightWhite: "#FFFFFF",
};
const TERMS = new Map();

class TermView {
  constructor(id) {
    this.id = id;
    this.host = h("div.xterm-host");
    this.opened = false;
    this.ws = null;
    this.closed = false;
    this.retry = 0;
    this.size = [0, 0];
    this.onstate = () => {};
    this.ended = null;
    this.term = new Terminal({
      fontFamily: '"JetBrains Mono", "SF Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, "Liberation Mono", monospace',
      fontSize: +localStorage.getItem("grove.fontSize") || 13, lineHeight: 1.15, cursorBlink: true, scrollback: 10000,
      allowProposedApi: true, macOptionIsMeta: false, macOptionClickForcesSelection: true, theme: THEME,
      drawBoldTextInBrightColors: false, rightClickSelectsWord: false, scrollSensitivity: 1, smoothScrollDuration: 0,
    });
    this.fitter = new FitAddon.FitAddon();
    this.term.loadAddon(this.fitter);
    this.term.loadAddon(new WebLinksAddon.WebLinksAddon((e, uri) => openLink(uri)));
    try { this.term.loadAddon(new Unicode11Addon.Unicode11Addon()); this.term.unicode.activeVersion = "11"; } catch { /* fine */ }
    // While the last output is replayed, its queries (cursor position, colors…) were answered long ago: don't again.
    this.replaying = false;
    this.term.onData((d) => { if (!this.replaying) this.send("0" + d); });
    this.term.onBinary((d) => { if (!this.replaying) this.send("0" + d); });
    this.term.parser.registerOscHandler(52, (data) => {
      const b64 = data.slice(data.indexOf(";") + 1);
      if (!b64 || b64 === "?") return true;
      try { copy(new TextDecoder().decode(Uint8Array.from(atob(b64), (c) => c.charCodeAt(0)))); } catch { /* not base64 */ }
      return true;
    });
    this.term.attachCustomKeyEventHandler((e) => this.key(e));
    this.ro = new ResizeObserver(() => { clearTimeout(this.rt); this.rt = setTimeout(() => this.fit(), 25); });
  }

  key(e) {
    if (e.type !== "keydown") return true;
    if (e.key === "Enter" && e.shiftKey && !e.ctrlKey && !e.metaKey && !e.altKey) { this.send("0\x1b\r"); return false; } // a new line in Claude Code & co.
    const mod = IS_MAC ? e.metaKey : e.ctrlKey;
    if (!IS_MAC && e.ctrlKey && (e.key === "c" || e.key === "C") && (e.shiftKey || this.term.hasSelection())) { copy(this.term.getSelection()); this.term.clearSelection(); return false; }
    if (!IS_MAC && e.ctrlKey && (e.key === "v" || e.key === "V")) return false; // the browser pastes
    if (IS_MAC && e.metaKey && e.key === "k") { this.term.clear(); return false; }
    if (mod && (e.key === "=" || e.key === "+" || e.key === "-" || e.key === "0")) {
      const size = e.key === "0" ? 13 : Math.max(9, Math.min(24, this.term.options.fontSize + (e.key === "-" ? -1 : 1)));
      localStorage.setItem("grove.fontSize", size);
      for (const t of TERMS.values()) { t.term.options.fontSize = size; t.fit(); }
      e.preventDefault();
      return false;
    }
    if (mod && ["1", "2", "3", "4", "5", "6", "7", "8", "9"].includes(e.key)) return false; // browser tabs
    return true;
  }

  mount(box) {
    box.append(this.host);
    if (!this.opened) {
      this.term.open(this.host);
      try {
        const gl = new WebglAddon.WebglAddon();
        gl.onContextLoss(() => gl.dispose());
        this.term.loadAddon(gl);
      } catch { /* the DOM renderer, then */ }
      this.opened = true;
      this.fit();
      this.connect();
    }
    this.ro.observe(this.host);
    this.term.focus(); // at once: typing goes here from the moment it's on screen
    requestAnimationFrame(() => { this.fit(); if (document.activeElement === document.body && !this.host.closest("#parking")) this.term.focus(); }); // it wasn't in the page yet
  }

  park() {
    this.ro.disconnect();
    $("#parking").append(this.host);
  }

  fit() {
    if (!this.opened || !this.host.isConnected || !this.host.clientWidth) return;
    try { this.fitter.fit(); } catch { return; }
    const size = [this.term.rows, this.term.cols];
    if (size[0] !== this.size[0] || size[1] !== this.size[1]) {
      this.size = size;
      this.send("1" + JSON.stringify({ rows: size[0], cols: size[1] }));
    }
  }

  connect() {
    if (this.closed) return;
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/api/pty/${this.id}?rows=${this.term.rows}&cols=${this.term.cols}`);
    ws.binaryType = "arraybuffer";
    this.ws = ws;
    ws.onopen = () => { this.retry = 0; this.connected = true; this.onstate(); };
    ws.onmessage = (e) => {
      if (typeof e.data === "string") {
        const m = JSON.parse(e.data);
        if (m.hello) { this.term.reset(); this.replaying = true; this.ended = null; this.info = m.hello; this.size = [0, 0]; this.fit(); this.onstate(); }
        if (m.live) this.term.write("", () => { this.replaying = false; });
        if ("exit" in m) { this.ended = { code: m.exit }; this.onstate(); refresh(); }
        return;
      }
      this.term.write(new Uint8Array(e.data));
    };
    ws.onclose = () => {
      this.connected = false;
      this.onstate();
      if (this.closed) return;
      if (!G.st?.terms.find((t) => t.id === this.id)) { this.dispose(); return; }
      this.retry = Math.min(this.retry + 1, 6);
      setTimeout(() => this.connect(), [300, 600, 1000, 2000, 3000, 5000][this.retry - 1]);
    };
  }

  send(data) {
    if (this.ws && this.ws.readyState === 1) this.ws.send(data);
  }

  dispose() {
    this.closed = true;
    try { this.ws?.close(); } catch { /* gone */ }
    this.ro.disconnect();
    this.term.dispose();
    this.host.remove();
    TERMS.delete(this.id);
  }
}

function termView(id) {
  let t = TERMS.get(id);
  if (!t) { t = new TermView(id); TERMS.set(id, t); }
  return t;
}

/** A terminal, with its bar: in a feature's tab (compact) or as a page of its own. */
function termTab(id, compact = false) {
  const tv = termView(id);
  const label = h("span.title");
  const status = h("span.term-status");
  const btns = h("div.row");
  const wrap = h("div.termwrap");
  const conn = h("div.conn", "reconnecting…");
  const endBox = h("div.term-ended");
  wrap.append(conn, endBox);
  const el = h("div.view", h("div.subbar", label, status, h("span.grow"), btns), wrap);
  function draw() {
    const info = G.st.terms.find((t) => t.id === id);
    if (!info) return;
    label.textContent = compact ? "" : info.label;
    status.textContent = "";
    status.append(info.alive ? h("span", { style: { color: "var(--green)" } }, "● running") : h("span.muted", `ended${info.exit_code ? ` (exit code ${info.exit_code})` : ""}`), h("span.faint", "  " + (info.cwd || "")));
    conn.hidden = !!tv.connected || !info.alive;
    btns.textContent = "";
    if (info.alive) btns.append(h("button.small.ghost", { onclick: () => act("term/stop", { term: id }), title: "Stop the program" }, "■ Stop"));
    if (info.kind === "deploy") btns.append(h("button.small.ghost", { onclick: () => deployDashboard(info) }, "Dashboard ↗"));
    btns.append(h("button.small.ghost", { onclick: () => restartTerm(info) }, info.kind === "deploy" ? "↻ Again" : "↻ Restart"));
    btns.append(h("button.small.ghost", { onclick: () => { act("term/close", { term: id }); if (G.view.kind === "term") go({ kind: "overview" }); } }, "Close"));
    endBox.hidden = info.alive;
    endBox.textContent = "";
    if (!info.alive) endBox.append(h("span.muted", `${info.label} ended${info.exit_code ? ` (exit code ${info.exit_code})` : ""}.`),
      h("button.small.primary", { onclick: () => restartTerm(info) }, info.kind === "chat" ? "Open it again" : "↻ Again"),
      h("button.small", { onclick: () => { act("term/close", { term: id }); if (G.view.kind === "term") go({ kind: "overview" }); } }, "Close"));
  }
  tv.onstate = draw;
  requestAnimationFrame(() => tv.mount(wrap));
  return {
    el,
    update: draw,
    destroy() { tv.onstate = () => {}; if (TERMS.has(id)) tv.park(); },
  };
}

function termPage(id) {
  const tab = termTab(id, false);
  return { el: tab.el, update: tab.update, destroy: tab.destroy };
}

async function restartTerm(info) {
  const r = await act("term/restart", { term: info.id });
  if (r.term && r.term !== info.id) {
    TERMS.get(info.id)?.dispose();
    if (G.view.kind === "term") go({ kind: "term", term: r.term }, false);
    else if (G.view.kind === "feature") { await refresh(); current?.showTab?.("term:" + r.term); }
  }
}

async function deployDashboard(info) {
  try {
    const r = await get("deploy", { repo: info.repo || G.repo, wt: info.wt || "" });
    const c = (r.configs || [])[0];
    window.open(c?.dashboard || "https://runalf.com/app", "_blank");
  } catch { window.open("https://runalf.com/app", "_blank"); }
}

/** Open a terminal (its kind and what it's for): in the feature's tab, or a page of its own. */
async function openTerm(body, wt) {
  const r = await act("term/open", body);
  if (r.confirm_queue) return r;
  if (!r.term) return r;
  await refresh();
  if (wt && G.view.kind === "feature" && G.view.wt === wt) current?.showTab?.("term:" + r.term);
  else if (wt) { setTab(wt, "term:" + r.term); go({ kind: "feature", wt }); }
  else go({ kind: "term", term: r.term });
  TERMS.get(r.term)?.term.focus(); // also when it was open already: the cursor goes to it
  return r;
}

async function openAgent(f) {
  const r = await openTerm({ kind: "agent", repo: G.repo, wt: f.key }, f.key);
  if (r && r.confirm_queue) {
    dialog({
      title: "The queue is running here",
      body: h("p", `${r.agent} is working on a queued task in ${f.name}. Opening a chat now means two sessions edit the same files.`),
      buttons: [
        { label: "Stop queue & open", cls: "primary", fn: () => openTerm({ kind: "agent", repo: G.repo, wt: f.key, queue: "stop" }, f.key) },
        { label: "Open anyway", fn: () => openTerm({ kind: "agent", repo: G.repo, wt: f.key, queue: "anyway" }, f.key) },
      ],
    });
  }
}

async function openChat(c) {
  if (c.term) { go({ kind: "term", term: c.term }); return; }
  await openTerm({ kind: "chat", repo: G.repo, chat: c.id });
}

/** A link in a terminal: one to a dev server here (localhost) opens in grove's Preview, which reaches it. */
function openLink(uri) {
  try {
    const u = new URL(uri);
    const port = +u.port || (u.protocol === "https:" ? 443 : 80);
    if (["localhost", "127.0.0.1", "0.0.0.0", "[::1]"].includes(u.hostname) && G.st && ![G.st.links.port, G.st.links.preview_port].includes(port)) {
      if (G.view.kind === "feature") {
        PREVIEW[G.view.wt] = { port, page: u.pathname + u.search };
        current?.showTab?.("preview");
        return;
      }
      window.open(previewUrl(port, u.pathname + u.search), "_blank");
      return;
    }
  } catch { /* not a URL */ }
  window.open(uri, "_blank", "noopener");
}

async function copy(text) {
  try { await navigator.clipboard.writeText(text); }
  catch {
    const ta = h("textarea", { style: { position: "fixed", opacity: 0 } }, text);
    document.body.append(ta); ta.select(); document.execCommand("copy"); ta.remove();
  }
}

// ---------------------------------------------------------------- settings

function settingsView() {
  const el = h("div.view", h("div.view-head", h("h1", "Settings"), h("div.tools",
    h("button", { onclick: toolsDialog }, "Tools"),
    h("button", { onclick: recommendDialog, title: "Your agent looks at the repository and suggests default tasks and settings" }, "✨ Recommend"))));
  const body = h("div.settings");
  el.append(body);
  let info = null, tasks = [], sel = -1;
  async function load() {
    try { info = await get("settings", { repo: G.repo }); tasks = info.tasks; draw(); }
    catch (e) { body.textContent = e.message; }
  }
  const set = (name, value) => act("settings/set", { name, value });
  function sw(name, label, help) {
    const s = G.st.settings;
    const input = h("input", { type: "checkbox", checked: !!s[name], onchange: (e) => set(name, e.target.checked) });
    return h("div.srow", h("div.l", h("b", label), h("small", help)), h("label.switch", input, h("i")));
  }
  function text(name, label, help, ph = "") {
    const s = G.st.settings;
    const input = h("input", { type: "text", value: s[name] ?? "", placeholder: ph, onchange: (e) => set(name, e.target.value) });
    return h("div.srow", h("div.l", h("b", label), h("small", help)), input);
  }
  function draw() {
    const s = G.st.settings;
    body.textContent = "";
    if (info.error) body.append(h("div.hold", "⚠ config.toml: " + info.error));
    body.append(
      h("section", h("h2", "Agents"), h("p", "Which coding agent runs new features' prompts, and how much it may do on its own. Each feature can change both."),
        h("div.srow", h("div.l", h("b", "Default agent"), h("small", "For new features and chats.")),
          h("select", { onchange: (e) => set("default_agent", e.target.value) }, G.st.agents.map((a) => h("option", { value: a.key, selected: a.key === G.st.default_agent }, a.label + (a.installed ? "" : " (not installed)"))))),
        h("div.srow", h("div.l", h("b", "What it may do"), h("small", "Ask first: you approve anything beyond editing the feature's files. Auto: its own judgement. Allow all: anything, without asking.")),
          h("select", { onchange: (e) => set("default_access", e.target.value) }, G.st.access.map((a) => h("option", { value: a.key, selected: a.key === s.default_access }, a.label))))),
      h("section", h("h2", "Features"), h("p", "A feature is a branch with a folder of its own (a git worktree), so agents work side by side without getting in each other's way."),
        text("branch_prefix", "Branch prefix", 'Put before each feature\'s branch, e.g. "grove/" makes grove/login-page.', "none"),
        text("worktree_dir", "Where features' folders go", "Relative to the repository. {repo} is its folder's name, {name} the feature's."),
        sw("autostart", "Start the queue on its own", "As soon as you add a task to a feature that's idle."),
        sw("wait_for_done", "End tasks wait for “Done adding”", "So commit, push and CI don't run while you're still adding tasks."),
        sw("keep_going", "Keep going after a failure", "A failed task (one the agent couldn't fix) is marked, and the queue goes on with the next. 3 failures in a row pause it.")),
      tasksSection(),
      h("section", h("h2", "grove"), h("p", ""),
        sw("notify", "Notifications", "When a queue finishes, stops on a failure, or an agent needs you."),
        h("div.srow", h("div.l", h("b", "In this browser"), h("small", "Notifications need your browser's OK, once.")),
          "Notification" in window ? (Notification.permission === "granted" ? h("span.pill.green", "allowed") : h("button.small", { onclick: () => Notification.requestPermission().then(draw) }, "Allow notifications")) : h("span.muted", "not available")),
        sw("check_updates", "Look for updates", "Asks GitHub for grove's latest commits, at most every 6 hours."),
        sw("check_tools", "Offer missing tools", "When the agent's command-line tool isn't installed."),
        sw("alf_ad", "“grove, always on” card", "The card about running grove on an Alf computer."),
        text("editor", "Editor", "For “Open in your editor” (when grove runs on the computer in front of you). Empty: cursor, code or zed.", "auto"),
        h("div.srow", h("div.l", h("b", "This repository"), h("small", R() ? R().path : "")), R() ? h("button.small.danger", { onclick: removeRepoDialog }, "Remove from grove") : null)),
      configSection());
  }
  function tasksSection() {
    const box = h("div.dtasks");
    const form = h("div");
    const sec = h("section", h("h2", "Default tasks"), h("p", "What grove adds to each feature's queue: when a feature is made, before or after each of your prompts, and when the queue is done (commit, push, CI…)."), box, form,
      h("div.row", { style: { marginTop: "10px" } },
        h("button.small", { onclick: () => { tasks.push({ name: "New task", when: "after_each", kind: "shell", run: "", enabled: true, on_fail: "stop", max_fixes: 3, scope: "repo" }); sel = tasks.length - 1; drawList(); } }, "+ New"),
        h("span.grow"), h("button.small.primary", { onclick: save }, "Save tasks")));
    function drawList() { drawRows(); drawForm(); }
    function drawRows() {
      box.textContent = "";
      if (!tasks.length) box.append(h("div.qempty", "No default tasks."));
      tasks.forEach((t, i) => {
        const w = info.when.find((x) => x.key === t.when);
        box.append(h("div.dtask" + (i === sel ? ".on" : "") + (t.enabled ? "" : ".off"), { onclick: () => { sel = i; drawList(); } },
          h("label.switch", { onclick: (e) => e.stopPropagation() }, h("input", { type: "checkbox", checked: t.enabled, onchange: (e) => { t.enabled = e.target.checked; drawList(); } }), h("i")),
          h("div", { style: { minWidth: 0 } }, h("div.nm", t.name), h("div.run", (t.kind === "prompt" ? "✦ " : "$ ") + t.run)),
          h("span.muted", w ? w.label : t.when),
          h("span.muted", t.scope === "repo" ? "this repo" : "all repos"),
          h("button.small.ghost", { onclick: (e) => { e.stopPropagation(); if (i > 0) { [tasks[i - 1], tasks[i]] = [tasks[i], tasks[i - 1]]; sel = i - 1; drawList(); } } }, "↑"),
          h("button.small.ghost", { onclick: (e) => { e.stopPropagation(); if (i < tasks.length - 1) { [tasks[i + 1], tasks[i]] = [tasks[i], tasks[i + 1]]; sel = i + 1; drawList(); } } }, "↓")));
      });
    }
    function drawForm() {
      form.textContent = "";
      const t = tasks[sel];
      if (!t) return;
      const fld = (label, input, wide) => h("label.field" + (wide ? ".wide" : ""), h("span", label), input);
      const upd = (k) => (e) => { t[k] = e.target.type === "number" ? +e.target.value : e.target.value; drawRows(); };
      form.append(h("div.dform",
        fld("Name", h("input", { value: t.name, oninput: upd("name") })),
        fld("When", h("select", { onchange: upd("when") }, info.when.map((w) => h("option", { value: w.key, selected: w.key === t.when }, w.label)))),
        fld("What", h("select", { onchange: (e) => { t.kind = e.target.value; drawList(); } }, h("option", { value: "shell", selected: t.kind === "shell" }, "$ A shell command"), h("option", { value: "prompt", selected: t.kind === "prompt" }, "✦ A prompt for the agent"))),
        fld("Applies to", h("select", { onchange: upd("scope") }, h("option", { value: "repo", selected: t.scope === "repo" }, "This repository"), h("option", { value: "global", selected: t.scope === "global" }, "All repositories"))),
        fld(t.kind === "prompt" ? "Prompt" : "Command", h("textarea", { class: t.kind === "shell" ? "mono" : "", value: t.run, oninput: upd("run") }), true),
        fld("If it fails", h("select", { onchange: (e) => { t.on_fail = e.target.value; drawForm(); } }, info.on_fail.map((o) => h("option", { value: o.key, selected: o.key === t.on_fail }, o.label)))),
        t.on_fail === "fix" ? fld("Give up after (fix attempts)", h("input", { type: "number", min: 1, max: 20, value: t.max_fixes, oninput: upd("max_fixes") })) : h("div"),
        h("div.row.wide", h("button.small.danger", { onclick: () => { tasks.splice(sel, 1); sel = -1; drawList(); } }, "Delete"), h("span.grow"),
          G.lastWt && feature(G.lastWt) ? h("button.small", { onclick: () => act("settings/run-default", { repo: G.repo, wt: G.lastWt, task: t }).then(() => toast(`Queued in ${feature(G.lastWt).name}`)) }, `Run it now in ${feature(G.lastWt).name}`) : null)));
    }
    async function save() {
      try { await post("settings/tasks", { repo: G.repo, tasks }); toast("Default tasks saved", "ok"); refresh(); }
      catch (e) { toast(e.message, "error"); }
    }
    drawList();
    return sec;
  }
  function configSection() {
    const ta = h("textarea.cfg", { spellcheck: false, value: info.config });
    return h("section", h("h2", "config.toml"), h("p", `Everything, including the agents' command lines: ${info.config_path}`), ta,
      h("div.row", { style: { marginTop: "8px" } }, h("span.grow"), h("button.small", { onclick: () => { ta.value = info.config; } }, "Undo changes"),
        h("button.small.primary", { onclick: async () => { try { await post("settings/config", { text: ta.value }); toast("config.toml saved", "ok"); info.config = ta.value; refresh(); } catch (e) { toast(e.message, "error"); } } }, "Save config.toml")));
  }
  load();
  let lastSig = "";
  return {
    el,
    update() { const sig = JSON.stringify([G.st.settings, G.st.default_agent, G.st.agents]); if (info && sig !== lastSig) { lastSig = sig; } },
  };
}

// ================================================================ dialogs

function dialog({ title, sub, body, buttons = [], wide = false, onclose, mark }) {
  const root = $("#modal-root");
  const footer = h("footer");
  const content = h("div.content", body);
  const dlg = h("div.dlg" + (wide ? ".wide" : ""), h("header", mark || null, h("div.grow", h("h3", title), sub ? h("div.sub", sub) : null), h("button.ghost.icon", { onclick: () => close(), title: "Close (Esc)" }, "✕")), content, footer);
  const back = h("div.back", { onmousedown: (e) => { if (e.target === back) close(); } }, dlg);
  let closed = false;
  function close() {
    if (closed) return;
    closed = true;
    back.classList.add("out");
    setTimeout(() => back.remove(), CALM.matches ? 0 : 150);
    document.removeEventListener("keydown", keys, true);
    if (G.dialogUpdate === api.update) G.dialogUpdate = null;
    onclose?.();
  }
  function setButtons(list) {
    footer.textContent = "";
    footer.hidden = !list.length;
    for (const b of list) {
      if (b.left) { footer.append(h("div.left", b.left)); continue; }
      const btn = h("button" + (b.cls ? "." + b.cls.split(" ").join(".") : ""), { disabled: b.disabled, onclick: async () => {
        if (!b.fn) { close(); return; }
        btn.disabled = true;
        try { const keep = await b.fn(api); if (keep !== true) close(); } catch (e) { if (e && e.message) err(e.message); } finally { btn.disabled = false; }
      } }, b.label);
      footer.append(btn);
    }
  }
  let errEl = null;
  function err(text) {
    errEl?.remove();
    errEl = text ? h("div.err", text) : null;
    if (errEl) content.append(errEl);
  }
  function keys(e) {
    if (e.key === "Escape") { e.stopPropagation(); close(); }
    if (e.key === "Enter" && e.target.tagName === "INPUT" && !e.isComposing) {
      const primary = footer.querySelector("button.primary:not(:disabled)");
      if (primary) { e.preventDefault(); primary.click(); }
    }
  }
  const api = { close, setButtons, err, content, dlg, update: null, setBody(b) { content.textContent = ""; add(content, [b]); } };
  setButtons(buttons);
  root.append(back);
  document.addEventListener("keydown", keys, true);
  const first = () => dlg.querySelector("[autofocus]") || dlg.querySelector("input, textarea, select") || footer.querySelector("button.primary");
  first()?.focus(); // at once: what you type right after opening it goes in (the key that opened it was prevented)
  setTimeout(() => { if (!dlg.contains(document.activeElement)) first()?.focus(); });
  return api;
}

function confirmDialog(title, text, label, cls = "primary") {
  return new Promise((resolve) => {
    dialog({ title, body: h("p", text), buttons: [{ label: "Cancel", fn: () => resolve(false) }, { label, cls, fn: () => resolve(true) }], onclose: () => resolve(false) });
  });
}

function newFeatureDialog() {
  const r = R();
  if (!r) { addRepoDialog(); return; }
  // the dialog opens at once, so what you type right after n goes into the name; the branches follow
  let info = { branches: [], current: "", prefix: "", remote: "" };
  const name = h("input.big", { placeholder: "e.g. Login page redesign", autofocus: true, oninput: () => note() });
  const base = h("select", h("option", { value: "" }, "…"));
  const agent = h("select", G.st.agents.map((a) => h("option", { value: a.key, selected: a.key === G.st.default_agent }, a.label + (a.installed ? "" : " (not installed)"))));
  const first = h("textarea", { placeholder: "What should the agent do first? (optional; one task per line)", rows: 3 });
  const push = h("input", { type: "checkbox" });
  const pushText = h("span");
  const pushRow = h("label.check", push, pushText);
  pushRow.hidden = true;
  const noteEl = h("div.note");
  base.onchange = note;
  push.onchange = note;
  function note() {
    const branch = info.prefix + slug(name.value || "your-feature");
    noteEl.innerHTML = `New branch <b>${esc(branch)}</b> from <b>${esc(base.value || "HEAD")}</b>, in a folder of its own` + (info.remote ? (push.checked ? `, and on <b>${esc(info.remote)}</b> too.` : ", only here.") : info.loaded ? ". (No remote: only here.)" : ".");
  }
  note();
  const loaded = get("branches", { repo: G.repo }).then((i) => {
    info = { ...i, loaded: true };
    base.replaceChildren(...(info.branches.length ? info.branches : [info.current || "HEAD"]).map((b) => h("option", { value: b, selected: b === info.current }, b)));
    push.checked = !!info.remote;
    pushText.textContent = `Create the branch on ${info.remote} too (git push -u)`;
    pushRow.hidden = !info.remote;
    note();
  }, () => { base.replaceChildren(h("option", { value: "HEAD" }, "HEAD")); note(); });
  dialog({
    title: "New feature",
    sub: "Name it: grove makes the branch, here and on the remote, and a folder (worktree) for it.",
    body: [name, noteEl, h("div.grid2", h("label.field", h("span", "Start from"), base), h("label.field", h("span", "Agent"), agent)), h("label.field", h("span", "First tasks"), first), pushRow],
    buttons: [{ label: "Cancel" }, { label: "Create feature", cls: "primary", fn: async (d) => {
      if (!name.value.trim()) throw new Error("Give it a name.");
      await loaded;
      const res = await act("feature/new", { repo: G.repo, name: name.value.trim(), base: base.value, agent: agent.value, tasks: first.value.split("\n").filter((x) => x.trim()), push: push.checked }, true);
      await refresh();
      go({ kind: "feature", wt: res.wt });
      setTimeout(() => current?.focusComposer?.(), 50);
    } }],
  });
}

async function removeFeatureDialog(f) {
  let info = {};
  try { info = await post("feature/info", { repo: G.repo, wt: f.key }); } catch (e) { toast(e.message, "error"); return; }
  const lose = info.only_here || 0;  // commits on no other branch or remote branch
  const delBranch = h("input", { type: "checkbox", checked: !lose });
  const delRemote = h("input", { type: "checkbox", checked: false });
  const force = h("input", { type: "checkbox", checked: false });
  const warn = [];
  if (info.running) warn.push(h("div.warn", "Its queue is running: removing stops it."));
  if (info.changed) warn.push(h("div.warn", `${plural(info.changed, "file")} changed and not committed: they're lost.`), h("label.check", force, h("span", "Yes, throw those changes away")));
  if (lose) warn.push(h("div.warn", `${plural(lose, "commit")} only on ${info.branch} (not pushed, not merged): the branch stays unless you tick deleting it, and then ${lose === 1 ? "it's" : "they're"} lost.`));
  const safe = !warn.length;
  if (safe) warn.push(h("p", "Nothing is lost: no uncommitted changes, and its commits are on other branches too."));
  const d = dialog({
    title: `Remove ${f.name}?`,
    sub: f.path,
    body: [...warn, h("label.check", delBranch, h("span", `Delete the branch ${info.branch} here`)),
      info.remote && info.upstream ? h("label.check", delRemote, h("span", `Delete it on ${info.remote} too (an open pull request from it closes)`)) : null],
    buttons: [{ label: "Cancel" }, { label: "Remove", cls: "danger solid", fn: async () => {
      if (info.changed && !force.checked) throw new Error("Tick the box to throw the changes away, or commit them first.");
      await act("feature/remove", { repo: G.repo, wt: f.key, force: force.checked || !!info.changed || (lose > 0 && delBranch.checked), delete_branch: delBranch.checked, delete_remote: delRemote.checked }, true);
      if (G.view.kind === "feature" && G.view.wt === f.key) go({ kind: "overview" });
    } }],
  });
  if (safe) d.dlg.querySelector("footer button.danger")?.focus(); // nothing to lose: Enter removes it
}

function renameDialog(f) {
  const name = h("input", { value: f.name, autofocus: true });
  dialog({ title: "Rename", sub: "Only the name grove shows: the branch and folder stay as they are.", body: name,
    buttons: [{ label: "Cancel" }, { label: "Rename", cls: "primary", fn: () => act("feature/rename", { repo: G.repo, wt: f.key, name: name.value }, true) }] });
}

function editTaskDialog(f, t) {
  let kind = t.kind;
  const ta = h("textarea", { value: t.text, rows: 6, autofocus: true });
  const seg = h("div.seg");
  const draw = () => { seg.textContent = ""; for (const [k, l] of [["prompt", "✦ Prompt"], ["shell", "$ Shell"]]) seg.append(h("button" + (kind === k ? ".on" : ""), { onclick: () => { kind = k; draw(); } }, l)); ta.className = kind === "shell" ? "mono" : ""; };
  draw();
  dialog({ title: "Edit task", body: [seg, ta], buttons: [{ label: "Cancel" }, { label: "Save", cls: "primary", fn: () => act("task/op", { repo: G.repo, wt: f.key, id: t.id, op: "edit", kind, text: ta.value }, true) }] });
}

function chatDialog(c) {
  const name = h("input", { value: c ? c.name : "", placeholder: "optional", autofocus: true });
  const agent = h("select", G.st.agents.map((a) => h("option", { value: a.key, selected: a.key === (c ? c.agent : G.st.default_agent) }, a.label + (a.installed ? "" : " (not installed)"))));
  const body = [h("p", c ? `${agentLabel(c.agent)} in the main checkout (${R().name}), ${c.opened ? "last opened " + new Date(c.opened * 1000).toLocaleString() : "not opened yet"}.` : `A conversation with an agent in the main checkout (${R().name}). It stays in the list: open it again any time, it picks up where it was.`),
    h("div.grid2", h("label.field", h("span", "Name"), name), h("label.field", h("span", "Agent"), agent))];
  if (!c) {
    dialog({ title: "New chat", body, buttons: [{ label: "Cancel" }, { label: "Start chat", cls: "primary", fn: async () => { const r = await act("chat/new", { repo: G.repo, name: name.value, agent: agent.value }, true); await refresh(); if (r.term) go({ kind: "term", term: r.term }); } }] });
    return;
  }
  dialog({ title: c.name, body, buttons: [
    { label: "Remove", cls: "danger", fn: () => act("chat/remove", { repo: G.repo, chat: c.id }, true).then(() => toast(`Removed “${c.name}”. Its conversation stays in ${agentLabel(c.agent)}'s history.`)) },
    { label: "New conversation", fn: async () => { await act("chat/update", { repo: G.repo, chat: c.id, name: name.value, agent: agent.value }, true); const r = await act("chat/fresh", { repo: G.repo, chat: c.id }, true); await refresh(); if (r.term) go({ kind: "term", term: r.term }); } },
    { label: "Save", fn: () => act("chat/update", { repo: G.repo, chat: c.id, name: name.value, agent: agent.value }, true) },
    { label: "Open", cls: "primary", fn: async () => { await act("chat/update", { repo: G.repo, chat: c.id, name: name.value, agent: agent.value }, true); await refresh(); const cc = R().chats.find((x) => x.id === c.id); if (cc) openChat(cc); } },
  ] });
}

async function addRepoDialog() {
  let mode = "here";
  const path = h("input", { placeholder: "/path/to/a/repository", autofocus: true });
  const url = h("input", { placeholder: "https://github.com/you/app, or you/app" });
  const browse = h("div.list.browse");
  const seg = h("div.seg");
  const pane = h("div", { style: { display: "flex", flexDirection: "column", gap: "10px" } });
  async function list(p) {
    try {
      const r = await get("browse", { path: p || "" });
      path.value = r.path;
      browse.textContent = "";
      if (r.parent) browse.append(h("div.li", { onclick: () => list(r.parent) }, h("span.faint", "↰"), h("span", "..")));
      for (const d of r.dirs) browse.append(h("div.li", { onclick: () => list(d.path), ondblclick: () => d.repo && addPath(d.path) }, h("span", d.repo ? "◆" : "▸"), h("span.grow", d.name), d.repo ? h("span.pill.green", "git") : null));
      if (r.error) browse.append(h("div.li.muted", r.error));
    } catch (e) { browse.textContent = e.message; }
  }
  async function addPath(p) {
    const r = await post("repo/add", { path: p });
    if (r.confirm_init) {
      if (!(await confirmDialog("Not a git repository", `${r.confirm_init} isn't a git repository yet. Make it one (git init)?`, "git init"))) return;
      const r2 = await post("repo/add", { path: p, init: true });
      done(r2.repo);
      return;
    }
    done(r.repo);
  }
  let d;
  function done(id) {
    d.close();
    G.repo = id; localStorage.setItem("grove.repo", id);
    go({ kind: "overview" });
    refresh();
  }
  function draw() {
    seg.textContent = "";
    seg.append(h("button" + (mode === "here" ? ".on" : ""), { onclick: () => { mode = "here"; draw(); } }, "On this computer"), h("button" + (mode === "clone" ? ".on" : ""), { onclick: () => { mode = "clone"; draw(); } }, "Clone one"));
    pane.textContent = "";
    if (mode === "here") { pane.append(path, browse); if (!browse.firstChild) list(""); }
    else pane.append(url, h("p", "grove clones it into your home folder on the computer it runs on (with GitHub's CLI when it's signed in, so private repositories work)."));
    d?.setButtons([{ label: "Cancel" }, mode === "here"
      ? { label: "Add", cls: "primary", fn: async () => { await addPath(path.value); return true; } }
      : { label: "Clone", cls: "primary", fn: async () => { const r = await act("repo/clone", { url: url.value }, true); await refresh(); go({ kind: "term", term: r.term }); } }]);
  }
  d = dialog({ title: "Add a repository", sub: `On ${G.st.host.name || "this computer"}`, body: [seg, pane], wide: true });
  draw();
}

function removeRepoDialog() {
  const r = R();
  dialog({ title: `Remove ${r.name} from grove?`, body: h("p", "Only from grove's list: its folder, features and branches stay as they are. Adding it again brings it all back."),
    buttons: [{ label: "Cancel" }, { label: "Remove from grove", cls: "danger solid", fn: async () => { await act("repo/remove", { repo: G.repo }, true); G.repo = ""; localStorage.removeItem("grove.repo"); go({ kind: "overview" }); } }] });
}

async function deployDialog(wt) {
  const r = R();
  if (!r) return;
  const d = dialog({ title: "Deploy to Alf", mark: alfLogo(), sub: "Loading…", body: h("p", "Looking at alf.toml and whether alf is signed in…"), buttons: [] });
  let info;
  try { info = await get("deploy", { repo: G.repo, wt: wt || "" }); } catch (e) { d.err(e.message); return; }
  const from = wt && feature(wt) && !feature(wt).main ? `the feature ${feature(wt).name}` : `${r.name} (main checkout)`;
  d.dlg.querySelector("header .sub").textContent = "from " + from;
  const term = (body) => openTerm({ repo: G.repo, wt: wt || "", ...body });
  if (info.state === "install") {
    d.setBody(h("p", "Deploying uses Alf's command-line tool, which isn't on this computer yet. Install alf runs Alf's installer from runalf.com (no sudo needed), then signs you in: it shows a link and a code to approve in any browser where you're signed in to Alf."));
    d.setButtons([{ label: "Cancel" }, { label: "Install alf", cls: "primary", fn: () => openTerm({ kind: "alf-install" }) }]);
    return;
  }
  if (info.state === "login") {
    d.setBody(h("p", "alf isn't signed in on this computer. Sign in shows a link and a code: approve it in any browser where you're signed in to Alf."));
    d.setButtons([{ label: "Cancel" }, { label: "Sign in", cls: "primary", fn: () => openTerm({ kind: "alf-login" }) }]);
    return;
  }
  if (info.state === "launch") {
    d.setBody([h("p", `There's no alf.toml in ${from} yet. Launching puts it on Alf: a project, its databases, an alf.toml beside the code, and its first deploy. alf asks what it needs.`),
      alfTarget([["Organization", info.account?.org || "the one alf uses", "the new project goes here (alf use <org> picks another)"], ["Signed in as", info.account?.email]])]);
    d.setButtons([{ label: "Cancel" }, { label: "Launch on Alf", cls: "primary", fn: () => term({ kind: "launch" }) }]);
    return;
  }
  let cfg = 0, mode = info.main ? "live" : "preview";
  const message = h("input", { placeholder: "the last commit's subject" });
  const pname = h("input", { value: info.preview_name });
  const body = h("div", { style: { display: "flex", flexDirection: "column", gap: "12px" } });
  function draw() {
    body.textContent = "";
    const c = info.configs[cfg];
    if (info.configs.length > 1) body.append(h("label.field", h("span", "Which app"), h("select", { onchange: (e) => { cfg = +e.target.value; draw(); } }, info.configs.map((x, i) => h("option", { value: i, selected: i === cfg }, `${x.org ? x.org + " / " : ""}${x.project} · ${x.where}`)))));
    body.append(alfTarget([["Project", c.project], ["Organization", c.org || "the one alf uses", c.org_from_toml ? "from alf.toml" : "the one alf uses: alf.toml names none"],
      ["alf.toml", c.where], ["Signed in as", info.account?.email]]));
    if (c.missing) {
      body.append(h("div.warn", `${c.org || "Your organization"} has no project ${c.project}: it was deleted, or alf.toml names another organization. Create it again sets it up from what alf.toml describes (alf launch), and deploys it.`));
      d.setButtons([{ left: h("a", { href: c.dashboard, target: "_blank" }, "Dashboard ↗") }, { label: "Cancel" }, { label: "Create it again", cls: "primary", fn: () => term({ kind: "launch", config_folder: "" }) }]);
      return;
    }
    const radios = h("div.radios");
    for (const m of info.modes) radios.append(h("label.radio" + (m.key === mode ? ".on" : ""), h("input", { type: "radio", name: "mode", checked: m.key === mode, onchange: () => { mode = m.key; draw(); } }), h("div", h("b", m.title), h("small", m.help))));
    body.append(h("label.field", h("span", "How")), radios, h("div.grid2", h("label.field", h("span", "Message (optional)"), message), mode === "preview" ? h("label.field", h("span", "Preview name"), pname) : h("div")));
    d.setButtons([{ left: h("a", { href: c.dashboard, target: "_blank" }, "Dashboard ↗") }, { label: "Cancel" },
      { label: mode === "plan" ? "Show plan" : "Deploy", cls: "primary", fn: () => term({ kind: "deploy", config: cfg, mode, message: message.value, preview: pname.value }) }]);
  }
  d.setBody(body);
  draw();
}

/** Where a deploy goes: rows of [what, value, a note], each value in bold; rows without a value are left out. */
function alfTarget(rows) {
  return h("div.note.alf-target", rows.filter((r) => r[1]).map(([k, v, note]) =>
    h("div", h("span", k), h("b", v), h("small.faint", note || ""))));  // three cells a row: the grid stays in step
}

async function toolsDialog() {
  const d = dialog({ title: "Tools", sub: "What grove runs: install or sign in, here.", body: h("p", "Looking…"), buttons: [{ label: "Close" }], wide: true });
  try {
    const r = await get("tools", { repo: G.repo });
    const list = h("div.list");
    for (const t of r.tools) {
      const status = !t.installed ? h("span.pill" + (t.needed ? ".amber" : ""), t.needed ? "needed" : "not installed")
        : t.signed_in === false ? h("span.pill.amber", "not signed in") : h("span.pill.green", "✓ ready");
      list.append(h("div.li", h("div.grow", h("b", t.label), h("small", t.why + (t.install && !t.installed ? ` · ${t.install}` : ""))), status,
        !t.installed ? h("button.small" + (t.needed ? ".primary" : ""), { onclick: () => { d.close(); openTerm({ kind: "tool", tool: t.key, action: "install" }); } }, "Install")
          : t.signed_in === false && t.can_login ? h("button.small.primary", { onclick: () => { d.close(); openTerm({ kind: "tool", tool: t.key, action: "login" }); } }, "Sign in") : null,
        h("a.faint", { href: t.docs, target: "_blank", title: "Docs" }, "↗")));
    }
    d.setBody([list, h("p", "Installing runs the tool's own installer in a terminal here, then its sign-in when it has one.")]);
  } catch (e) { d.err(e.message); }
}

function restartDialog() {
  dialog({ title: "Restart grove", body: [h("p", "A newer grove was installed while this one runs (grove update, uv or the installer): this page and grove's server are still the version they started as. Restarting starts the installed one in this one's place, and this page reloads."),
    h("p", "Queues keep going. Terminals open in grove (shells, deploys) close.")],
    buttons: [{ label: "Later" }, { label: "Restart", cls: "primary", fn: () => act("grove/restart") }] });
}

async function updateDialog() {
  const d = dialog({ title: "Update grove", body: h("p", "Looking on GitHub…"), buttons: [{ label: "Later" }] });
  try {
    const r = await get("update");
    const items = r.changes.length ? h("div.list", r.changes.map((c) => h("div.li", h("span.grow", c.title), h("span.faint", c.date ? new Date(c.date).toLocaleDateString() : "")))) : h("p", r.known ? "grove is up to date." : "Can't tell whether there's a newer version.");
    d.setBody([h("p", `Installed: ${r.installed}`), items, r.from_source ? h("p", "This grove runs from a source checkout: update it with git pull.") : null,
      h("div.note", r.command)]);
    d.setButtons([{ label: "Copy command", fn: () => { copy(r.command); toast("Copied"); return true; } }, { label: "Later" },
      r.can_install && r.changes.length ? { label: "Update now", cls: "primary", fn: () => openTerm({ kind: "update" }) } : null].filter(Boolean));
  } catch (e) { d.err(e.message); }
}

async function computerDialog() {
  const d = dialog({ title: "grove, always on", mark: alfLogo(), sub: "On an Alf computer: a Linux machine of your own, kept until you delete it.", body: h("p", "Looking…"), buttons: [{ label: "Close" }], wide: true });
  try {
    const r = await get("computer", { repo: G.repo });
    if (r.state === "install") { d.setBody(h("p", "Alf's command-line tool isn't on this computer yet. Installing it signs you in too.")); d.setButtons([{ label: "Cancel" }, { label: "Install alf", cls: "primary", fn: () => openTerm({ kind: "alf-install" }) }]); return; }
    if (r.state === "login") { d.setBody(h("p", "alf isn't signed in on this computer.")); d.setButtons([{ label: "Cancel" }, { label: "Sign in", cls: "primary", fn: () => openTerm({ kind: "alf-login" }) }]); return; }
    const name = h("input", { placeholder: "e.g. grove", value: r.computers.length ? "" : "grove", autofocus: true });
    const size = h("select", r.sizes.map((s) => h("option", { value: s, selected: s === "m" }, s)));
    const list = h("div.list");
    for (const c of r.computers) list.append(h("div.li", h("div.grow", h("b", c.name), h("small", [c.state, c.size].filter(Boolean).join(" · "))),
      h("button.small", { onclick: () => { d.close(); openTerm({ kind: "computer", repo: G.repo, name: c.name, size: c.size || "m", create: false }); } }, "Set up grove on it")));
    d.setBody([
      r.computers.length ? [h("label.field", h("span", "Your computers")), list] : null,
      h("label.field", h("span", "A new one")), h("div.grid2", h("label.field", h("span", "Name"), name), h("label.field", h("span", "Size"), size)),
      h("p", `grove installs itself there, clones ${r.url || "this repository"}, and runs in tmux, so it keeps going after you close the tab. Its link comes up at the end. A new computer is billed by Alf for as long as it exists.`),
    ]);
    d.setButtons([{ left: h("a", { href: r.docs, target: "_blank" }, "About Alf computers ↗") }, { label: "Cancel" },
      { label: "Create and set up", cls: "primary", fn: () => { if (!name.value.trim()) throw new Error("Give it a name."); return openTerm({ kind: "computer", repo: G.repo, name: name.value.trim(), size: size.value, create: true }); } }]);
  } catch (e) { d.err(e.message); }
}

function asksList(a, d, picks) {
  const box = h("div", { style: { display: "flex", flexDirection: "column", gap: "10px" } });
  if (a.lines.length && a.source === "pending") box.append(h("p", `From ${a.lines.join(" and ")}. Nothing changes until you apply them.`));
  if (a.running) box.append(h("div.row", spinner(), h("span", "Your agent is looking at the repository (read-only)…")), h("div.lines", a.lines.join("\n") || "…"));
  if (a.error) box.append(h("div.warn", a.error));
  if (!a.running && !a.error && !a.suggestions.length) box.append(h("p", "Nothing to suggest: grove is set up well for this repository."));
  if (a.suggestions.length) {
    const list = h("div.list");
    a.suggestions.forEach((s, i) => list.append(h("label.li.check", h("input", { type: "checkbox", checked: picks.has(i), onchange: (e) => { if (e.target.checked) picks.add(i); else picks.delete(i); } }),
      h("div.grow", h("b", s.title), h("small.mono", s.detail), s.why ? h("small", s.why) : null))));
    box.append(list);
  }
  if (a.skipped.length) box.append(h("p.faint", "Left out: " + a.skipped.join("; ")));
  return box;
}

function asksDialog(title, source) {
  const picks = new Set();
  let sig = "", started = false;
  const d = dialog({ title, sub: "Default tasks and settings, for this repository", body: h("p", "…"), wide: true, buttons: [{ label: "Close" }],
    onclose: () => { const a = R()?.asking; if (a && a.running) post("recommend/cancel", { repo: G.repo }).catch(() => {}); } });
  d.update = () => {
    const a = R()?.asking;
    if (!a) return;
    const s = JSON.stringify(a);
    if (s === sig) return;
    sig = s;
    if (!started) { a.suggestions.forEach((_, i) => picks.add(i)); if (!a.running) started = true; }
    d.setBody(asksList(a, d, picks));
    d.setButtons(a.running ? [{ label: "Stop", fn: () => post("recommend/cancel", { repo: G.repo }) }]
      : [{ label: "Close" }, a.suggestions.length ? { label: "Apply", cls: "primary", fn: () => act("recommend/apply", { repo: G.repo, picks: [...picks] }, true) } : null].filter(Boolean));
  };
  G.dialogUpdate = d.update;
  return d;
}

async function recommendDialog() {
  asksDialog("✨ Recommend", "recommend");
  await act("recommend/start", { repo: G.repo });
}

async function suggestionsDialog() {
  try { await get("suggestions", { repo: G.repo }); } catch (e) { toast(e.message, "error"); return; }
  asksDialog("✨ Suggestions", "pending");
  refresh();
}

function agentModels(f) {
  return G.st.agents.find((a) => a.key === f.agent)?.models || [];
}

function setModel(f, m) {
  if ((f.model || "") === m) return;
  return act("feature/model", { repo: G.repo, wt: f.key, model: m }).then(() =>
    toast(`${f.name}: the next prompt runs on ${m || f.agent_label + "'s default model"}.`));
}

function cycleModel(f) {
  const all = ["", ...agentModels(f)];
  if (all.length > 1) setModel(f, all[(all.indexOf(f.model || "") + 1) % all.length]);
}

function helpDialog() {
  const k = (keys, what) => h("div.li", h("span.grow", what), h("span", keys.map((x) => h("kbd", x))));
  dialog({ title: "How grove works", wide: true, body: [
    h("p", "A feature is a branch with a folder of its own (a git worktree). Each has a queue: prompts for the agent (✦) and shell commands ($), run one after the other. Default tasks go around them: after each prompt (tests, say) and when the queue is done (commit, push, CI)."),
    h("p", "When an agent needs your OK or asks something, it lands in the inbox in the bottom right corner: every feature's, one after the other. Output shows what it says and does; Changes what it changed (per task); Preview your dev server; Files what it showed you. Open the agent or a shell for a real terminal."),
    h("div.list", k(["n"], "New feature"), k(["c"], "New chat"), k(["a"], "Add a task (the box below the queue)"), k(["i"], "Show or tuck away the inbox (what's waiting for you)"), k(["r"], "Run the queue"), k(["p"], "Pause after the current task"), k(["x"], "Stop now"),
      k(["o"], "Open the agent here"), k(["m"], "Next model for this feature (default, opus, sonnet…)"), k(["t"], "A shell here"), k(["1", "–", "4"], "Output, Changes, Preview, Files"), k(["[", "]"], "Previous / next feature"), k(["Delete"], "Remove this feature…"), k(["v"], "Overview"), k(["s"], "Settings"),
      k(["f"], "Full screen: no top bar, the sidebar stays (b hides it; Esc leaves)"), k([MOD, "Shift", "F"], "Full screen, also from a terminal"), k(["b"], "Show or hide the sidebar"),
      k(["Shift", "Enter"], "In a terminal: a new line (Claude Code, Codex)"), k([MOD, "+ / −"], "In a terminal: bigger / smaller text")),
  ], buttons: [appCard.installed() ? null : { left: h("button.small.ghost", { onclick: () => { appCard.again(); appCard.install(); }, title: "Its own window and icon, apart from the browser's tabs" }, "Install grove as an app") },
    { label: "Got it", cls: "primary" }].filter(Boolean) });
}

function agentPicker() {
  const list = h("div.list");
  const d = dialog({ title: "Welcome to grove", sub: "Which coding agent should work on your features?", body: list, buttons: [{ label: "Not now" }], onclose: () => sessionStorage.setItem("grove.picked", "1") });
  for (const a of G.st.agents) list.append(h("div.li", h("div.grow", h("b", a.label), h("small", a.installed ? "installed" : "not installed yet: Tools installs it")),
    h("button.small" + (a.installed ? ".primary" : ""), { onclick: async () => { await act("settings/set", { name: "default_agent", value: a.key }); d.close(); if (!a.installed) toolsDialog(); } }, "Use " + a.label)));
}

// ================================================================ the inbox: what's waiting for you, in the corner

/** Every feature's questions and permission prompts, one queue in the bottom right: one at a time, ‹ › to the others. */
const INBOX = { open: true, pick: null, at: "", drafts: new Map() }; // drafts: ask id -> where you are in its questions
function inboxItems() {
  const r = R();
  if (!r) return [];
  const here = G.view.kind === "feature" ? G.view.wt : "";
  const fs = [...r.features].sort((a, b) => (b.key === here) - (a.key === here)); // this feature's first
  return fs.flatMap((f) => f.asks.map((a) => ({ f, a, key: `${f.key}/${a.id}` })));
}
function openInbox(wt) {
  INBOX.open = true;
  const item = wt && inboxItems().find((x) => x.f.key === wt);
  if (item) INBOX.pick = item.key;
  renderInbox();
}
function toggleInbox() { INBOX.open = !INBOX.open; renderInbox(); }
function renderInbox() {
  const box = $("#inbox");
  const items = inboxItems();
  const here = G.view.kind === "feature" ? G.view.wt : "";
  if (here !== INBOX.at) { // you went to a feature: its question comes to the front
    INBOX.at = here;
    const mine = items.find((x) => x.f.key === here);
    if (mine) INBOX.pick = mine.key;
  }
  if (!items.find((x) => x.key === INBOX.pick)) INBOX.pick = items[0]?.key || null;
  const cur = items.find((x) => x.key === INBOX.pick);
  for (const id of INBOX.drafts.keys()) if (!items.some((x) => x.a.id === id)) INBOX.drafts.delete(id);
  // drawn again only when what's in it changes, so a half-typed answer survives
  const sig = JSON.stringify([items.map((x) => [x.key, x.f.name, x.f.agent_label]), INBOX.open, INBOX.pick]);
  if (box.dataset.sig === sig) return;
  box.dataset.sig = sig;
  box.textContent = "";
  box.hidden = !items.length;
  if (!items.length) return;
  box.classList.toggle("min", !INBOX.open);
  const count = h("span.n", String(items.length));
  if (!INBOX.open) {
    box.append(h("button.ib-pill", { onclick: toggleInbox, title: "Show what's waiting for you (i)" }, h("span.q", "?"), "Waiting for you", count));
    return;
  }
  const at = items.indexOf(cur);
  const turn = (d) => () => { INBOX.pick = items[(at + d + items.length) % items.length].key; renderInbox(); };
  const f = cur.f;
  const where = G.view.kind === "feature" && G.view.wt === f.key;
  box.append(h("div.ib-head", h("span.q", "?"),
    h("span.grow", "Waiting for you"),
    items.length > 1 ? h("span.pager", h("button.ghost.small.icon", { onclick: turn(-1), title: "The one before" }, "‹"), h("span", `${at + 1} / ${items.length}`), h("button.ghost.small.icon", { onclick: turn(1), title: "The next one" }, "›")) : null,
    h("button.ghost.small.icon", { onclick: toggleInbox, title: "Tuck it away (i): it stays in the status bar" }, "–")));
  box.append(h("div.ib-body",
    h("div.ib-from", h("span.faint", `${f.agent_label} in `), h("b", f.name),
      where ? null : h("button.link", { onclick: () => go({ kind: "feature", wt: f.key }), title: "Open the feature: its output says what led here" }, "Open →")),
    askCard(f, cur.a)));
}

// ================================================================ toasts, notices, notifications

function toast(text, level = "info", actions = [], timeout = 7000) {
  const box = $("#toasts");
  const gone = () => { if (t.classList.contains("out")) return; t.classList.add("out"); setTimeout(() => t.remove(), CALM.matches ? 0 : 200); };
  const life = timeout ? (actions.length ? timeout * 2 : timeout) : 0;
  const t = h("div.toast." + level + (life ? "" : ".sticky"),
    h("div.grow", h("div.msg", text), actions.length ? h("div.acts", actions.map((a) => h("button.small" + (a.primary === false ? "" : ".primary"), { onclick: () => { gone(); a.fn(); } }, a.label))) : null),
    h("button.ghost.small.icon", { onclick: gone }, "✕"));
  t.style.setProperty("--life", `${life}ms`); // the line along its foot runs out as it goes
  box.append(t);
  if (life) setTimeout(gone, life);
  while (box.children.length > 5) box.firstChild.remove();
}

function notices() {
  for (const n of G.st.notices) {
    if (G.seen.has(n.id)) continue;
    G.seen.add(n.id);
    if (n.time < G.started - 2) continue;
    const actions = [];
    if (n.action?.call) actions.push({ label: n.action.label, fn: async () => { const r = await act(n.action.call, n.action.args || {}); if (r.term) { await refresh(); go({ kind: "term", term: r.term }); } } });
    if (n.action?.select) actions.push({ label: n.action.label, fn: () => { G.repo = n.action.select; localStorage.setItem("grove.repo", G.repo); go({ kind: "overview" }); refresh(); } });
    toast(n.text, n.level, actions);
  }
}

function watchTransitions() {
  const r = R();
  if (!r) return;
  const notify = G.st.settings.notify;
  for (const f of r.features) {
    const was = G.prevFeatures[f.key];
    const now = { asks: f.asks.length, failed: f.failed, waiting: f.waiting, running: f.running, done: f.total > 0 && f.done === f.total && !f.alive };
    G.prevFeatures[f.key] = now;
    if (!was) continue;
    let msg = "";
    if (now.asks > was.asks) { msg = `${f.agent_label} needs you: ${f.activity.replace(/^\? /, "")}`; INBOX.open = true; }
    else if (now.failed && !was.failed) msg = f.activity.replace(/^✗ /, "") || "A task failed";
    else if (now.waiting && !was.waiting) msg = "Tasks done. Done adding runs the end tasks.";
    else if (now.done && !was.done && was.running) msg = "Queue done.";
    if (!msg) continue;
    const here = G.view.kind === "feature" && G.view.wt === f.key && !document.hidden;
    if (!here && !(now.asks > was.asks)) toast(`${f.name}: ${msg}`, now.failed ? "error" : now.asks ? "warn" : "ok", [{ label: "Show", fn: () => go({ kind: "feature", wt: f.key }) }]);
    if (notify && document.hidden && "Notification" in window && Notification.permission === "granted") {
      const n = new Notification(`grove · ${f.name}`, { body: msg, tag: f.key });
      n.onclick = () => { window.focus(); go({ kind: "feature", wt: f.key }); };
    }
  }
}

// ================================================================ the status bar (the TUI's footer)

const isZen = () => document.body.classList.contains("zen");
function renderStatus() {
  const bar = $("#status");
  const r = R(), st = G.st;
  const fs = r?.features || [];
  const running = fs.filter((f) => f.running), asking = fs.filter((f) => f.asks.length), failed = fs.filter((f) => f.failed || f.interrupted);
  const here = G.view.kind === "feature" ? feature(G.view.wt) : null;
  const sig = JSON.stringify([G.live, r?.name, here?.branch, running.map((f) => f.key), asking.map((f) => f.key), failed.map((f) => f.key), isZen(), st?.terms.filter((t) => t.alive).length]);
  if (bar.dataset.sig === sig) return;
  bar.dataset.sig = sig;
  bar.textContent = "";
  const seg = (cls, attrs, ...kids) => h("div.seg-s" + cls, attrs, ...kids);
  const goTo = (list) => () => { if (list.length) go({ kind: "feature", wt: (list.find((f) => f.key !== G.view.wt) || list[0]).key }); };
  bar.append(seg("", { title: G.live ? "Connected to grove: what you see is live" : "Not connected to grove: trying again" },
    G.live ? h("span.dot.live") : h("span.dot.fail"), h("span" + (G.live ? "" : ".red"), G.live ? "live" : "offline")));
  if (r) bar.append(seg("", { title: r.path || "" }, h("span.faint", "~/"), r.name, here ? h("span.faint", " ⎇ " + (here.branch || "detached")) : null));
  if (running.length) bar.append(seg(".click.amber", { onclick: goTo(running), title: running.map((f) => f.name).join(", ") }, spinner(), `${running.length} running`));
  if (asking.length) bar.append(seg(".click.amber", { onclick: () => openInbox(), title: asking.map((f) => f.name).join(", ") }, "?", `${plural(asking.length, "feature")} waiting for you`));
  if (failed.length) bar.append(seg(".click.red", { onclick: goTo(failed), title: failed.map((f) => f.name).join(", ") }, "✗", `${failed.length} failed`));
  const terms = st?.terms.filter((t) => t.alive).length || 0;
  if (terms) bar.append(seg("", { title: "Terminals running" }, h("span.faint", "$"), plural(terms, "terminal")));
  bar.append(h("div.fill"));
  bar.append(seg(".keys", {}, ...[["n", "new"], ["c", "chat"], ["b", "sidebar"], ["f", "full screen"], ["?", "help"]].flatMap(([k, w]) => [h("b", k), ` ${w}   `])));
  bar.append(seg(".click", { onclick: () => setZen(), title: isZen() ? "Leave full screen (f, Esc)" : `Full screen: no top bar, the sidebar stays (f, or ${MOD}+Shift+F)` }, isZen() ? "⤡ exit full screen" : "⤢ full screen"));
  bar.append(seg("", { title: "grove's time" }, h("span.clock.faint", clock())));
}
const clock = () => new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
setInterval(() => { const c = $("#status .clock"); if (c) c.textContent = clock(); }, 10000);

// ================================================================ grove as an app

/** "Install grove as an app": its own window and icon, out of the browser's tabs. Chrome and Edge
 * install it with a button here (their beforeinstallprompt); the others from their own menus,
 * which the card names. Gone once grove runs as an app, or when hidden (in this browser). */
const appCard = (() => {
  let prompt = null;
  const standalone = () => ["standalone", "window-controls-overlay", "minimal-ui"].some((m) => matchMedia(`(display-mode: ${m})`).matches) || navigator.standalone === true;
  const hidden = () => localStorage.getItem("grove.app.hide") === "1";
  const redraw = () => { $("#side .scroll") && ($("#side .scroll").dataset.sig = ""); if (G.st) renderSide(); };
  addEventListener("beforeinstallprompt", (e) => { e.preventDefault(); prompt = e; redraw(); });
  addEventListener("appinstalled", () => { prompt = null; toast("grove is installed as an app: open it from your apps, Dock or taskbar."); redraw(); });
  matchMedia("(display-mode: standalone)").addEventListener?.("change", redraw);

  /** Where this browser installs a site as an app, when it has no button for the page to press. */
  function how() {
    const ua = navigator.userAgent;
    const ios = /iPhone|iPad|iPod/.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1);
    const firefox = /Firefox\//.test(ua), edge = /Edg\//.test(ua), chromium = /Chrome\//.test(ua) || edge;
    if (!isSecureContext && !ios) return "Browsers install apps only from an https link or localhost: open grove with one of those.";
    if (ios) return "In Safari: the Share button, then Add to Home Screen.";
    if (firefox) return /Android/.test(ua) ? "In Firefox's ⋮ menu: Add app to Home screen."
      : /Windows/.test(ua) ? "Firefox: the web apps button in the address bar (on Windows)."
      : "Firefox installs web apps only on Windows so far: Chrome, Edge or Safari can, on this computer.";
    if (edge) return "In Edge: ⋯ → Apps → Install this site as an app.";
    if (chromium) return "In Chrome: the install icon at the right of the address bar, or ⋮ → Cast, save and share → Install page as app.";
    if (/Safari\//.test(ua) && /Macintosh/.test(ua)) return "In Safari: File → Add to Dock.";
    return "Your browser's menu installs it, if it can (often “Install app” or “Add to Home Screen”).";
  }
  async function install() {
    if (!prompt) return;
    const p = prompt;
    prompt = null;
    await p.prompt();
    const choice = await p.userChoice.catch(() => null);
    if (choice?.outcome !== "accepted") redraw();
  }
  return {
    show: () => !standalone() && !hidden(),
    sig: () => [!!prompt, standalone(), hidden()].join(),
    how,
    el: () => h("div.ad",
      h("h4", { html: `<svg class="mark" width="14" height="14"><use href="#logo"/></svg> grove as an app` }),
      h("p", "Its own window and icon in your Dock or taskbar, apart from your browser's tabs." + (prompt ? "" : " " + how())),
      h("div.row", prompt ? h("button.small.primary", { onclick: install }, "Install") : null,
        h("button.small.ghost", { onclick: () => { localStorage.setItem("grove.app.hide", "1"); redraw(); toast("Hidden in this browser. Help (?) has it again."); } }, "Hide"))),
    again() { localStorage.removeItem("grove.app.hide"); redraw(); },
    installed: standalone,
    install: () => (prompt ? install() : toast(how())),
    can: () => !!prompt,
  };
})();

// ================================================================ full screen, the sidebar

/** Full screen: the page fills the screen without the top bar. The sidebar stays, with the features (b hides it). */
function setZen(on = !isZen()) {
  document.body.classList.toggle("zen", on);
  try {
    if (on && !document.fullscreenElement) document.documentElement.requestFullscreen?.()?.catch?.(() => {});
    if (!on && document.fullscreenElement) document.exitFullscreen?.()?.catch?.(() => {});
  } catch { /* the page's own full screen, then */ }
  if (on) peekExit(2200);
  $("#status").dataset.sig = "";
  if (G.st) renderStatus();
}
document.addEventListener("fullscreenchange", () => { if (!document.fullscreenElement && isZen()) setZen(false); });
let peekTimer = null;
function peekExit(ms) {
  const b = $("#zen-exit");
  b.classList.add("show");
  clearTimeout(peekTimer);
  peekTimer = setTimeout(() => b.classList.remove("show"), ms);
}
document.addEventListener("pointermove", (e) => { if (isZen() && e.clientY < 48) peekExit(1500); }, { passive: true });
$("#zen-exit").addEventListener("click", () => setZen(false));

/** A handle on a column's right edge: drag it to make the column wider or narrower (double-click: back
 * to its usual width). The width is a CSS variable (--<key>-w) on the page, kept in this browser, so
 * columns that are drawn again keep it. max(box) is the widest it may be, from its row's size. */
function grip(col, key, min, max) {
  const g = h("div.grip", { title: "Drag to resize · double-click: the usual width" });
  const prop = `--${key}-w`;
  g.addEventListener("pointerdown", (e) => {
    if (e.button !== 0) return;
    e.preventDefault();
    g.setPointerCapture(e.pointerId);
    const left = col.getBoundingClientRect().left, row = (g.parentElement || col).getBoundingClientRect();
    document.body.classList.add("resizing");
    const move = (ev) => {
      const w = Math.round(Math.max(min, Math.min(max(row), ev.clientX - left)));
      document.documentElement.style.setProperty(prop, w + "px");
    };
    const up = () => {
      g.removeEventListener("pointermove", move);
      document.body.classList.remove("resizing");
      const w = document.documentElement.style.getPropertyValue(prop);
      if (w) localStorage.setItem("grove.w." + key, w);
    };
    g.addEventListener("pointermove", move);
    g.addEventListener("pointerup", up, { once: true });
    g.addEventListener("pointercancel", up, { once: true });
  });
  g.addEventListener("dblclick", () => { document.documentElement.style.removeProperty(prop); localStorage.removeItem("grove.w." + key); });
  return g;
}
for (const key of ["side", "queue", "ftree"]) {
  const w = localStorage.getItem("grove.w." + key);
  if (w) document.documentElement.style.setProperty(`--${key}-w`, w);
}
$("#side").after(grip($("#side"), "side", 200, () => innerWidth * 0.45));

function setSide(show = document.body.classList.contains("noside")) {
  document.body.classList.toggle("noside", !show);
  localStorage.setItem("grove.side", show ? "1" : "0");
}
if (localStorage.getItem("grove.side") === "0") document.body.classList.add("noside");
$("#side-toggle").addEventListener("click", () => setSide());

// ================================================================ the splash: the mark grows, as in the TUI

function splash() {
  if (sessionStorage.getItem("grove.splash") || CALM.matches) return false;
  sessionStorage.setItem("grove.splash", "1");
  const GROW = 900, HOLD = 450;
  const mark = logoMark("", GROW);
  const el = h("div", { id: "splash", title: "Any key or a click skips it" },
    h("div.inner", mark, h("div.word", "grove"), h("div.tag", spinner(), "worktrees · agents · queues")));
  document.body.append(el);
  requestAnimationFrame(() => mark.grow());
  let done = false;
  function finish() {
    if (done) return;
    done = true;
    document.removeEventListener("keydown", skip, true);
    el.classList.add("out");
    setTimeout(() => el.remove(), 500);
    setTimeout(() => BRAND.grow(), 120);
  }
  function skip(e) { e.preventDefault(); e.stopPropagation(); finish(); }
  document.addEventListener("keydown", skip, true);
  el.addEventListener("click", finish);
  setTimeout(finish, GROW + HOLD);
  return true;
}

// the mark in the top bar grows again when you point at it
const BRAND = logoMark("mark", 650);
$("#brand .mark").replaceWith(BRAND);
$("#brand").addEventListener("mouseenter", () => BRAND.grow());

// ================================================================ keys

// full screen from anywhere, a terminal too
document.addEventListener("keydown", (e) => {
  if ((IS_MAC ? e.metaKey : e.ctrlKey) && e.shiftKey && e.code === "KeyF") { e.preventDefault(); e.stopPropagation(); setZen(); }
}, true);

document.addEventListener("keydown", (e) => {
  const t = e.target;
  if (t.closest?.(".xterm") || ["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName) || t.isContentEditable) return;
  if ($("#modal-root").children.length || e.metaKey || e.ctrlKey || e.altKey) return;
  if (e.key === "Escape" && isZen()) { e.preventDefault(); setZen(false); return; }
  const tv = [...TERMS.values()].find((x) => x.host.isConnected && x.host.offsetParent !== null);
  if (tv) { // a terminal is on screen: what you type is for it (as in a terminal), not grove's shortcuts
    const keys = { Enter: "\r", Backspace: "\x7f", Tab: "\t", ArrowUp: "\x1b[A", ArrowDown: "\x1b[B", ArrowRight: "\x1b[C", ArrowLeft: "\x1b[D" };
    const data = e.key.length === 1 ? e.key : keys[e.key];
    if (data) { e.preventDefault(); tv.term.focus(); tv.send("0" + data); }
    return;
  }
  const r = R();
  const f = G.view.kind === "feature" ? feature(G.view.wt) : null;
  const body = f ? { repo: G.repo, wt: f.key } : null;
  const keys = {
    n: newFeatureDialog, c: () => chatDialog(), v: () => go({ kind: "overview" }), s: () => go({ kind: "settings" }), "?": helpDialog,
    a: () => current?.focusComposer?.(), i: () => toggleInbox(),
    r: () => body && act("queue/run", body), p: () => body && act("queue/pause", body), x: () => body && act("queue/stop", body),
    o: () => f && openAgent(f), m: () => f && cycleModel(f), t: () => body && openTerm({ kind: "shell", ...body }, f.key), P: () => body && act("feature/pin", body),
    1: () => current?.showTab?.("output"), 2: () => current?.showTab?.("changes"), 3: () => current?.showTab?.("preview"), 4: () => current?.showTab?.("files"),
    "[": () => step(-1), "]": () => step(1),
    Delete: () => f && !f.main && removeFeatureDialog(f), Backspace: () => f && !f.main && removeFeatureDialog(f),
  };
  const anywhere = { f: () => setZen(), b: () => setSide() }; // with or without a repository
  if (anywhere[e.key]) { e.preventDefault(); anywhere[e.key](); return; }
  const fn = keys[e.key];
  if (fn && r) { e.preventDefault(); fn(); }
});

function step(d) {
  const list = R()?.features || [];
  if (!list.length) return;
  const i = list.findIndex((f) => f.key === G.view.wt);
  const next = list[(i + d + list.length) % list.length];
  go({ kind: "feature", wt: next.key });
}

$("#brand").addEventListener("click", (e) => { e.preventDefault(); go({ kind: "overview" }); });

// ================================================================ start

fromHash();
if (!splash()) requestAnimationFrame(() => BRAND.grow());
refresh().then(() => {
  if (G.st?.needs_agent_choice && G.st.agents.length && !sessionStorage.getItem("grove.picked")) agentPicker();
  if (!location.hash) go({ kind: G.view.kind }, false);
});
listen();
setInterval(() => { if (!document.hidden) watchShown(); }, 3000);
setInterval(refresh, 30000); // in case an event was missed
