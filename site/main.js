// grove site: reveals, the tilted screenshot, install tabs, and the queue that plays as you scroll.
(() => {
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

  // ── headline: words rise one after another; the second half in mint
  const h1 = $("[data-split]");
  if (h1) {
    const words = h1.textContent.trim().split(/\s+/);
    h1.setAttribute("aria-label", words.join(" "));
    h1.innerHTML = words
      .map((w, i) => {
        const cls = i >= 3 ? "w accent" : "w";
        return `<span class="${cls}" aria-hidden="true"><span style="--d:${(0.18 + i * 0.07).toFixed(2)}s">${w}</span></span>`;
      })
      .join(" ");
  }

  // ── nav gets a backdrop once you scroll
  const nav = $("#nav");
  const onScrollNav = () => nav.classList.toggle("scrolled", window.scrollY > 12);
  onScrollNav();
  window.addEventListener("scroll", onScrollNav, { passive: true });

  // ── reveal on scroll
  const io = new IntersectionObserver(
    (entries) => {
      for (const e of entries) {
        if (e.isIntersecting) {
          e.target.classList.add("in");
          io.unobserve(e.target);
        }
      }
    },
    { rootMargin: "0px 0px -8% 0px", threshold: 0.12 }
  );
  $$("[data-reveal]").forEach((el) => io.observe(el));

  // ── the product shot lies back and straightens up as it scrolls into view
  const shot = $("[data-tilt]");
  if (shot && !reduced) {
    let ticking = false;
    const tilt = () => {
      ticking = false;
      const r = shot.getBoundingClientRect();
      const vh = window.innerHeight;
      const p = Math.min(1, Math.max(0, (vh - r.top) / (vh * 0.75)));
      const e = 1 - Math.pow(1 - p, 3);
      shot.style.setProperty("--tilt", `${(1 - e) * 20}deg`);
      shot.style.setProperty("--scale", (0.9 + 0.1 * e).toFixed(4));
      shot.style.setProperty("--lift", `${(1 - e) * 40}px`);
      shot.style.setProperty("--shot-o", (0.35 + 0.65 * e).toFixed(3));
    };
    const req = () => {
      if (!ticking) {
        ticking = true;
        requestAnimationFrame(tilt);
      }
    };
    tilt();
    window.addEventListener("scroll", req, { passive: true });
    window.addEventListener("resize", req);
  } else if (shot) {
    shot.style.setProperty("--tilt", "0deg");
    shot.style.setProperty("--scale", "1");
    shot.style.setProperty("--lift", "0px");
    shot.style.setProperty("--shot-o", "1");
  }

  // ── install command: one choice of system for every box on the page
  const COMMANDS = {
    unix: "curl -LsSf https://raw.githubusercontent.com/JoshuaKoeck/grove/main/install.sh | sh",
    win: 'powershell -ExecutionPolicy ByPass -c "irm https://raw.githubusercontent.com/JoshuaKoeck/grove/main/install.ps1 | iex"',
  };
  let os = /Win/i.test(navigator.platform || navigator.userAgent) ? "win" : "unix";
  const setOS = (next) => {
    os = next;
    for (const box of $$("[data-install]")) {
      $("[data-cmd]", box).textContent = COMMANDS[os];
      for (const b of $$("[data-os]", box)) b.setAttribute("aria-selected", String(b.dataset.os === os));
    }
  };
  for (const box of $$("[data-install]")) {
    for (const b of $$("[data-os]", box)) b.addEventListener("click", () => setOS(b.dataset.os));
    const copy = $("[data-copy]", box);
    copy.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(COMMANDS[os]);
      } catch {
        const range = document.createRange();
        range.selectNodeContents($("[data-cmd]", box));
        const sel = getSelection();
        sel.removeAllRanges();
        sel.addRange(range);
        document.execCommand("copy");
        sel.removeAllRanges();
      }
      copy.classList.add("done");
      $("span", copy).textContent = "Copied";
      setTimeout(() => {
        copy.classList.remove("done");
        $("span", copy).textContent = "Copy";
      }, 1600);
    });
  }
  setOS(os);

  // ── the pixel forest across the first screen
  $$("[data-forest]").forEach(plantForest);

  // ── the queue that plays as you scroll through "How it runs"
  const rowsEl = $("[data-rows]");
  if (!rowsEl) return;
  const pill = $("[data-pill]");
  const count = $("[data-count]");
  const activity = $("[data-activity]");

  const TAG = { after: "after", end: "end", fix: "fix" };
  const T = {
    login: { title: "Add a login page with email + password", kind: "prompt" },
    tests: { title: "Write tests for the login form", kind: "prompt" },
    c1: { title: "Commit", kind: "shell", group: "after" },
    c2: { title: "Commit", kind: "shell", group: "after" },
    push: { title: "Push", kind: "shell", group: "end" },
    ci: { title: "Watch CI", kind: "shell", group: "end" },
    fix: { title: "Fix: Watch CI", kind: "prompt", group: "fix" },
    c3: { title: "Commit", kind: "shell", group: "after" },
    push2: { title: "Push", kind: "shell", group: "end" },
    ci2: { title: "Watch CI", kind: "shell", group: "end" },
  };
  const row = (id, status, note) => ({ id, ...T[id], status, note });

  // Each step is a short script of frames: [ms to wait first, rows, pill, activity]
  const STEPS = [
    [[0, [row("login", "pending"), row("tests", "pending")], ["2 queued", ""], "<b>↵</b> adds a task  ·  <b>Done adding</b> when that's all"]],
    [
      [0, [row("login", "running"), row("c1", "pending"), row("tests", "pending"), row("c2", "pending")], ["running", "running"], "⏺ <b>Read</b> src/auth/session.ts"],
      [1300, null, null, "⏺ <b>Write</b> src/pages/login.tsx"],
      [1300, null, null, "⏺ <b>Bash</b> npm test -- login"],
    ],
    [
      [0, [row("login", "done"), row("c1", "done"), row("tests", "done"), row("c2", "done"), row("push", "done"), row("ci", "running")], ["running", "running"], "<b>$ grove ci-wait</b>  waiting for CI on 3fa9c1e…"],
      [1600, null, null, "test: <b>in_progress</b>  ·  lint: <b>success</b>"],
    ],
    [
      [0, [row("login", "done"), row("c1", "done"), row("tests", "done"), row("c2", "done"), row("push", "done"), row("ci", "failed", "1 check failed: test (cart.test.ts)")], ["fixing", "failed"], "✗ <b>test</b>  expected 30.01 to be 30.00"],
      [1100, [row("login", "done"), row("c1", "done"), row("tests", "done"), row("c2", "done"), row("push", "done"), row("ci", "failed", "1 check failed: test (cart.test.ts)"), row("fix", "running")], ["fixing", "running"], "⏺ <b>Edit</b> src/cart.ts  round once, at the end"],
      [1500, [row("login", "done"), row("c1", "done"), row("tests", "done"), row("c2", "done"), row("push", "done"), row("ci", "failed", "1 check failed: test (cart.test.ts)"), row("fix", "done"), row("c3", "done"), row("push2", "done"), row("ci2", "running")], ["running", "running"], "<b>$ grove ci-wait</b>  waiting for CI on 8be02d4…"],
      [1500, [row("login", "done"), row("c1", "done"), row("tests", "done"), row("c2", "done"), row("push", "done"), row("ci", "failed", "1 check failed: test (cart.test.ts)"), row("fix", "done"), row("c3", "done"), row("push2", "done"), row("ci2", "done")], ["all green", "done"], "✓ <b>All checks passed</b>  ·  4m 12s"],
    ],
  ];

  const els = new Map();
  let shown = [];
  const render = (rows) => {
    shown = rows;
    const keep = new Set(rows.map((r) => r.id));
    for (const [id, li] of els) {
      if (!keep.has(id)) {
        li.remove();
        els.delete(id);
      }
    }
    let prev = null;
    for (const r of rows) {
      let li = els.get(r.id);
      if (!li) {
        li = document.createElement("li");
        els.set(r.id, li);
        if (prev) prev.after(li);
        else rowsEl.prepend(li);
      }
      li.className = `row ${r.status}${r.group ? " auto" : ""}`;
      li.innerHTML =
        `<span class="st ${r.status}"></span>` +
        `<span class="title">${r.kind === "shell" ? '<span class="sh">$</span>' : ""}${r.title}</span>` +
        `<span class="tag">${TAG[r.group] || ""}</span>` +
        (r.note ? `<span class="note">${r.note}</span>` : "");
      prev = li;
    }
    const done = rows.filter((r) => r.status === "done").length;
    count.textContent = `${done}/${rows.length}`;
  };
  const setPill = ([text, cls]) => {
    pill.textContent = text;
    pill.className = `pill ${cls}`;
  };

  let timers = [];
  let current = -1;
  const play = (i) => {
    if (i === current) return;
    current = i;
    timers.forEach(clearTimeout);
    timers = [];
    $$(".step").forEach((s) => s.classList.toggle("active", Number(s.dataset.step) === i));
    const frames = STEPS[i];
    const apply = ([, rows, p, act]) => {
      if (rows) render(rows);
      if (p) setPill(p);
      if (act != null) activity.innerHTML = act;
    };
    if (reduced) {
      // show where the step ends up, without the in-between frames
      let last = { rows: null, p: null, act: null };
      for (const [, rows, p, act] of frames) {
        last = { rows: rows || last.rows, p: p || last.p, act: act ?? last.act };
      }
      apply([0, last.rows, last.p, last.act]);
      return;
    }
    let at = 0;
    for (const f of frames) {
      at += f[0];
      if (at === 0) apply(f);
      else timers.push(setTimeout(() => apply(f), at));
    }
  };

  const stepObserver = new IntersectionObserver(
    (entries) => {
      for (const e of entries) {
        if (e.isIntersecting) play(Number(e.target.dataset.step));
      }
    },
    // on small screens the panel is pinned at the top, so steps change below it
    { rootMargin: window.matchMedia("(max-width: 900px)").matches ? "-62% 0px -22% 0px" : "-45% 0px -45% 0px" }
  );
  $$(".step").forEach((s) => stepObserver.observe(s));
  play(0);

  // ─────────────────────────────────────────────── the forest
  // Drawn at one canvas pixel per art pixel, then scaled up without smoothing. Back to front: stars,
  // three layers of trees (hazy, green, greener), fireflies, and dark trees framing the edges.
  // k is how much of the page's scroll a layer follows, which is what gives it depth.
  // data-seed: which forest; data-clearing: how much of the middle stays low (0..1); data-tall;
  // data-grow="view": grow when it scrolls into view, rather than on load.
  function plantForest(root) {
    const host = root.parentElement;
    const seed = Number(root.dataset.seed || 1216);
    const clearing = Number(root.dataset.clearing ?? 0.3);
    const onView = root.dataset.grow === "view";
    const tall = Number(root.dataset.tall || 1); // tree heights are fractions of the band's height, times this
    const isHero = !onView;
    const LAYERS = [
      { name: "sky", k: 0.5 },
      { name: "far", k: 0.34, crown: "#111d1a", lit: "#152621", trunk: "#0e1815" },
      { name: "mid", k: 0.22, crown: "#0f2c21", lit: "#153a2c", trunk: "#0c1f17" },
      { name: "near", k: 0.12, crown: "#133f2f", lit: "#1b5440", trunk: "#0d271d" },
      { name: "fx", k: 0.1 },
      { name: "front", k: 0.03, crown: "#0a0f0d", lit: "#0c1311", trunk: "#0a0f0d" },
    ];
    const MINT = "#5bd69a", GLOW = "#1c5940", EMBER = "#2c8560";
    const STAR = ["#1a202c", "#2a3243", "#48536b"];
    const canvases = LAYERS.map((l) => {
      const c = document.createElement("canvas");
      c.dataset.layer = l.name;
      root.appendChild(c);
      return c;
    });
    const ctx = Object.fromEntries(LAYERS.map((l, i) => [l.name, canvases[i].getContext("2d")]));
    let W = 0, H = 0, P = 4, trees = {}, stars = [], flies = [];
    let t0 = onView ? null : performance.now(), grown = reduced, lastTick = 0, visible = !onView, sized = { w: 0, h: 0 };

    const rng = (seed) => () => {
      seed = (seed + 0x6d2b79f5) | 0;
      let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
    const clamp = (v) => Math.max(0, Math.min(1, v));
    const smooth = (e) => e * e * (3 - 2 * e);

    function layout() {
      const w = host.clientWidth, h = host.clientHeight;
      sized = { w, h };
      P = w < 640 ? 4 : w < 1800 ? 6 : 7;
      W = Math.ceil(w / P);
      H = Math.ceil(h / P);
      for (const c of canvases) {
        c.width = W;
        c.height = H;
        c.style.width = `${W * P}px`;
        c.style.height = `${H * P}px`;
      }
      plan();
      drawTrees(grown ? Infinity : t0 === null ? -1 : (performance.now() - t0) / 1000);
      drawSky(0);
      drawFlies(0);
    }

    function plan() {
      const r = rng(seed);
      const edge = (x) => smooth(clamp((Math.abs(x / W - 0.5) * 2 - clearing) / (1 - clearing)));
      const ground = H;
      trees = { far: [], mid: [], near: [], front: [] };
      const add = (layer, x, height, kind, lag) => {
        const narrow = W * P < 640 ? 0.55 : 1; // on a phone the text is long: keep the trees under it
        height = Math.max(4, Math.round(Math.min(height * tall * narrow, H * 0.92)));
        const rad = Math.max(2, Math.round(height * (kind === "pine" ? 0.22 : 0.3)));
        trees[layer].push({
          x: Math.round(x), ground, height, rad, kind,
          tw: rad >= 10 ? 3 : rad >= 4 ? 2 : 1,
          // grows from the middle of the page outwards
          start: 0.25 + lag + Math.abs(x / W - 0.5) * 1.0 + r() * 0.18,
        });
      };
      for (let x = -6; x < W + 6; x += 3 + r() * 4)
        add("far", x, H * (0.12 + 0.07 * r()) * (0.8 + 0.6 * edge(x)), r() < 0.5 ? "pine" : "round", 0);
      for (let x = -8; x < W + 8; x += 5 + r() * 7)
        add("mid", x, H * (0.06 + 0.04 * r() + 0.2 * edge(x)), r() < 0.3 ? "pine" : "round", 0.08);
      for (let x = -10; x < W + 10; x += 8 + r() * 10) {
        const e = edge(x);
        if (clearing > 0 && e === 0 && r() < 0.45) continue; // a clearing in the middle
        add("near", x, H * (0.035 + 0.035 * r() + 0.3 * e), r() < 0.2 ? "pine" : "round", 0.16);
      }
      // tall dark pines framing the edges, partly off the page
      for (const side of [0, 1]) {
        for (let i = 0; i < (W > 180 ? 2 : 1); i++) {
          const x = side ? W - 2 - i * 9 - r() * 4 : 2 + i * 9 + r() * 4;
          add("front", x, H * (0.4 - i * 0.1 + 0.06 * r()), "pine", 0.24);
        }
      }
      for (const list of Object.values(trees)) list.sort((a, b) => b.height - a.height); // tall ones behind

      stars = [];
      const count = Math.round((W * H * 0.6) / 650);
      for (let i = 0; i < count; i++) {
        stars.push({ x: Math.floor(r() * W), y: Math.floor(r() * H * 0.62), level: r() < 0.12 ? 2 : r() < 0.5 ? 1 : 0, ph: r() * 100, sp: 0.6 + r() });
      }
      flies = [];
      for (let i = 0; i < Math.max(8, Math.round(W / 15)); i++) {
        flies.push({ x: r() * W, y: H * (0.6 + 0.36 * r()), ph: r() * 100, sp: 0.7 + r() * 0.8 });
      }
    }

    // a pixel circle, an even number of pixels across, centred on the grid point (cx, cy)
    function disc(c, cx, cy, rad, lit) {
      const top = Math.ceil(rad);
      for (let j = -top; j < top; j++) {
        const d = rad * rad - (j + 0.5) * (j + 0.5);
        if (d < 0) continue;
        const n = Math.round(Math.sqrt(d));
        if (n <= 0) continue;
        c.fillRect(cx - n, cy + j, 2 * n, 1);
        if (lit && rad >= 3) {
          // moonlight from the upper left: a crescent where a copy of the disc, nudged down and
          // to the right, doesn't cover it
          const o = Math.max(1, Math.round(rad * 0.22));
          const jj = j - o, d2 = rad * rad - (jj + 0.5) * (jj + 0.5);
          const m = d2 < 0 ? 0 : Math.round(Math.sqrt(d2));
          const end = m > 0 ? Math.min(cx + n, cx + o - m) : cx + n;
          if (end > cx - n) {
            const keep = c.fillStyle;
            c.fillStyle = lit;
            c.fillRect(cx - n, cy + j, end - (cx - n), 1);
            c.fillStyle = keep;
          }
        }
      }
    }
    function pine(c, cx, base, height, half, lit) {
      const tiers = height > 14 ? 3 : 2, tierH = height / tiers;
      for (let y = 0; y < height; y++) {
        const tier = Math.floor(y / tierH), local = (y - tier * tierH) / tierH;
        const hw = Math.max(1, Math.round(half * ((tier + 1) / tiers) * (0.45 + 0.55 * local)));
        c.fillRect(cx - hw, base - height + y, 2 * hw, 1);
        if (lit && hw > 1) {
          const keep = c.fillStyle;
          c.fillStyle = lit;
          c.fillRect(cx - hw, base - height + y, Math.max(1, Math.floor(hw * 0.35)), 1);
          c.fillStyle = keep;
        }
      }
    }

    function drawTree(c, L, t, now) {
      const g = now - t.start;
      if (g <= 0) return;
      const trunkGrow = clamp(g / 0.22), crownGrow = clamp((g - 0.12) / 0.32);
      const ease = 1 - Math.pow(1 - crownGrow, 3);
      if (t.kind === "pine") {
        const foliage = Math.round(t.height * 0.82), trunk = t.height - foliage + 2;
        const th = Math.round(trunk * trunkGrow);
        c.globalCompositeOperation = "destination-out";
        c.fillRect(t.x - 2, t.ground - th - 1, 4, th + 1);
        c.globalCompositeOperation = "source-over";
        c.fillStyle = L.trunk;
        c.fillRect(t.x - 1, t.ground - th, 2, th);
        if (crownGrow > 0) {
          const fh = Math.max(2, Math.round(foliage * ease)), half = t.rad * ease;
          const base = t.ground - trunk + 2;
          c.globalCompositeOperation = "destination-out";
          pine(c, t.x, base + 1, fh + 2, half + 1, null);
          c.globalCompositeOperation = "source-over";
          c.fillStyle = L.crown;
          pine(c, t.x, base, fh, half, L.lit);
        }
        return;
      }
      const cy = t.ground - t.height + t.rad;
      const th = Math.round((t.ground - cy) * trunkGrow);
      const tl = t.x - Math.floor(t.tw / 2);
      c.globalCompositeOperation = "destination-out";
      c.fillRect(tl - 1, t.ground - th - 1, t.tw + 2, th + 1);
      c.globalCompositeOperation = "source-over";
      c.fillStyle = L.trunk;
      c.fillRect(tl, t.ground - th, t.tw, th);
      if (crownGrow > 0) {
        const rad = Math.max(1, t.rad * ease);
        c.globalCompositeOperation = "destination-out";
        disc(c, t.x, cy, rad + 1, null); // the one-pixel gap, as in the logo
        c.globalCompositeOperation = "source-over";
        c.fillStyle = L.crown;
        disc(c, t.x, cy, rad, L.lit);
      }
    }

    function drawTrees(now) {
      let busy = false;
      for (const L of LAYERS) {
        if (!L.crown) continue;
        const c = ctx[L.name];
        c.clearRect(0, 0, W, H);
        for (const t of trees[L.name]) {
          drawTree(c, L, t, now);
          if (now - t.start < 0.5) busy = true;
        }
        if (L.name === "front") {
          c.fillStyle = L.crown;
          c.fillRect(0, H - 2, W, 2); // the ground
        }
      }
      return busy;
    }

    function drawSky(now) {
      const c = ctx.sky;
      c.clearRect(0, 0, W, H);
      for (const s of stars) {
        const twinkle = !reduced && Math.sin(now * s.sp + s.ph) > 0.93;
        const level = Math.min(2, s.level + (twinkle ? 1 : 0));
        c.fillStyle = STAR[level];
        c.fillRect(s.x, s.y, 1, 1);
        if (level === 2 && s.level === 2) {
          c.fillStyle = STAR[0];
          c.fillRect(s.x - 1, s.y, 1, 1);
          c.fillRect(s.x + 1, s.y, 1, 1);
          c.fillRect(s.x, s.y - 1, 1, 1);
          c.fillRect(s.x, s.y + 1, 1, 1);
        }
      }
    }

    function drawFlies(now) {
      const c = ctx.fx;
      c.clearRect(0, 0, W, H);
      for (const f of flies) {
        const x = Math.round(f.x + Math.sin(now * 0.35 * f.sp + f.ph) * 7);
        const y = Math.round(f.y + Math.sin(now * 0.23 * f.sp + f.ph * 1.7) * 4);
        const glow = reduced ? 0.7 : Math.sin(now * 0.9 * f.sp + f.ph * 3);
        if (glow > 0.55) {
          c.fillStyle = GLOW;
          c.fillRect(x - 1, y, 3, 1);
          c.fillRect(x, y - 1, 1, 3);
          c.fillStyle = MINT;
          c.fillRect(x, y, 1, 1);
        } else if (glow > 0.2) {
          c.fillStyle = EMBER;
          c.fillRect(x, y, 1, 1);
        }
      }
    }

    function parallax() {
      if (reduced || !isHero) return;
      const y = Math.min(window.scrollY, sized.h);
      canvases.forEach((c, i) => (c.style.transform = `translate3d(0, ${(y * LAYERS[i].k).toFixed(1)}px, 0)`));
    }

    function frame(ms) {
      if (!visible) return;
      if (t0 === null) t0 = ms;
      const now = (ms - t0) / 1000;
      if (!grown) grown = !drawTrees(now) && now > 1;
      if (!reduced && ms - lastTick > 1000 / 12) {
        // stars and fireflies move at 12 frames a second, like a sprite would
        lastTick = ms;
        drawSky(now);
        drawFlies(now);
      }
      requestAnimationFrame(frame);
    }

    layout();
    parallax();
    window.addEventListener("scroll", () => requestAnimationFrame(parallax), { passive: true });
    new ResizeObserver(() => {
      const w = host.clientWidth, h = host.clientHeight;
      if (Math.abs(w - sized.w) >= P || Math.abs(h - sized.h) > 80) layout();
    }).observe(host);
    new IntersectionObserver(([e]) => {
      const was = visible;
      visible = e.isIntersecting;
      if (visible && !was) requestAnimationFrame(frame);
    }).observe(host);
    if (visible) requestAnimationFrame(frame);
  }
})();
