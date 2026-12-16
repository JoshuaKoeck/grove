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
    [[0, [row("login", "pending"), row("tests", "pending")], ["2 queued", ""], "<b>+</b> one task per line, then Enter"]],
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
})();
