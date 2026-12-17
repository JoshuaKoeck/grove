"""Draw the website's product shot: grove's page, in a browser window.

    python scripts/make_shot.py

It writes site/shots/feature.svg: a feature with its queue running and the Output tab, drawn with
the colours and sizes of src/grove/web/static/app.css. It's a drawing, not a screenshot, so it
looks the same everywhere; change the text here when the page changes.
"""

from __future__ import annotations

from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "site" / "shots" / "feature.svg"

W, H = 1280, 749  # the same shape as the <img> on the site (1880 × 1100)

# app.css
BG, SURFACE, PANEL, RAISED = "#0D1017", "#131722", "#1A1F2B", "#212736"
BORDER, BORDER_HI = "#272D3B", "#343C4F"
FG, MUTED, FAINT = "#D6DAE4", "#8189A0", "#4E566A"
PRIMARY, PRIMARY_BG, VIOLET = "#7AA2FF", "#1A2238", "#B49CFF"
AMBER, AMBER_BG, GREEN, GREEN_BG, RED, RED_BG = "#F2B950", "#2A2518", "#5BD69A", "#14271E", "#FF6B7A", "#2D1A20"
STAR, NEUTRAL_BG, OUT_TEXT = "#F2C94C", "#1E2330", "#B9C0D0"
SANS = "-apple-system, BlinkMacSystemFont, Inter, 'Segoe UI', system-ui, sans-serif"
MONO = "'JetBrains Mono', 'SF Mono', ui-monospace, Menlo, Consolas, 'Liberation Mono', monospace"

LOGO = (
    "M8 0h4v1h-4zM6 1h8v1h-8zM6 2h8v1h-8zM5 3h10v1h-10zM5 4h10v1h-10zM5 5h10v1h-10zM5 6h10v1h-10zM16 6h2v1h-2z"
    "M2 7h3v1h-3zM6 7h8v1h-8zM15 7h4v1h-4zM1 8h4v1h-4zM6 8h8v1h-8zM15 8h5v1h-5zM0 9h6v1h-6zM8 9h4v1h-4zM14 9h6v1h-6z"
    "M0 10h8v1h-8zM12 10h8v1h-8zM0 11h8v1h-8zM12 11h8v1h-8zM0 12h8v1h-8zM9 12h2v1h-2zM13 12h6v1h-6zM1 13h6v1h-6z"
    "M9 13h2v1h-2zM14 13h4v1h-4zM2 14h4v1h-4zM9 14h2v1h-2zM9 15h2v1h-2zM15 15h2v1h-2zM3 16h2v1h-2zM9 16h2v1h-2z"
    "M15 16h2v1h-2zM3 17h2v1h-2zM9 17h2v1h-2zM15 17h2v1h-2zM3 18h2v1h-2zM9 18h2v1h-2zM15 18h2v1h-2zM3 19h2v1h-2z"
    "M9 19h2v1h-2zM15 19h2v1h-2z"
)

out: list[str] = []


def rect(x, y, w, h, fill="none", stroke=None, r=0, extra=""):
    s = f' stroke="{stroke}"' if stroke else ""
    out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{fill}"{s}{extra}/>')


def hline(x1, x2, y, color=BORDER):
    out.append(f'<path d="M{x1} {y + 0.5}H{x2}" stroke="{color}"/>')


def vline(x, y1, y2, color=BORDER):
    out.append(f'<path d="M{x + 0.5} {y1}V{y2}" stroke="{color}"/>')


def text(x, y, s, size=13, color=FG, weight=400, mono=False, anchor="start", extra=""):
    fam = MONO if mono else SANS
    out.append(
        f'<text x="{x}" y="{y}" font-family="{fam}" font-size="{size}" font-weight="{weight}" fill="{color}"'
        f' text-anchor="{anchor}"{extra}>{s if s.startswith("<tspan") else escape(s)}</text>'
    )


def spans(x, y, parts, size=13, mono=False, weight=400):
    """One line of text in several colours: parts are (text, colour[, weight[, mono]])."""
    inner = ""
    for p in parts:
        t, c = p[0], p[1]
        w = p[2] if len(p) > 2 else weight
        m = p[3] if len(p) > 3 else mono
        fam = MONO if m else SANS
        inner += f'<tspan fill="{c}" font-weight="{w}" font-family="{fam}">{escape(t)}</tspan>'
    fam = MONO if mono else SANS
    out.append(f'<text x="{x}" y="{y}" font-family="{fam}" font-size="{size}" xml:space="preserve">{inner}</text>')


def width(s, size=12.5, mono=False):
    return len(s) * size * (0.6 if mono else 0.56)


def button(x, y, label, kind="", h=28, size=12.5, w=None, right=False):
    """A button like app.css's; x is its left edge (or its right edge with right=True). Returns its width."""
    w = w or round(width(label, size) + 20)
    if right:
        x -= w
    fill, stroke, color = PANEL, BORDER, FG
    if kind == "primary":
        fill, stroke, color = PRIMARY, PRIMARY, "#0B1020"
    elif kind == "ghost":
        fill, stroke, color = "none", None, MUTED
    elif kind == "sug":
        fill, stroke, color = "#1E1A33", "#3A3260", VIOLET
    elif kind == "disabled":
        fill, stroke, color = PANEL, BORDER, FAINT
    rect(x + 0.5, y + 0.5, w - 1, h - 1, fill, stroke, 6)
    text(x + w / 2, y + h / 2 + size * 0.36, label, size, color, 500, anchor="middle")
    return w


def pill(x, y, label, fg=MUTED, bg=NEUTRAL_BG):
    w = round(width(label, 11.5, True) + 14)
    rect(x, y, w, 19, bg, r=9.5)
    text(x + 7, y + 13.5, label, 11.5, fg, 500, mono=True)
    return w


def select(x, y, label, w):
    rect(x + 0.5, y + 0.5, w - 1, 25, PANEL, BORDER, 6)
    text(x + 9, y + 17, label, 12)
    out.append(f'<path d="M{x + w - 17} {y + 11}l4 4 4-4" stroke="{MUTED}" stroke-width="1.5" fill="none"/>')


def dot(cx, cy, color, ring=False):
    if ring:
        out.append(f'<circle cx="{cx}" cy="{cy}" r="7" fill="{color}" opacity=".2"/>')
    out.append(f'<circle cx="{cx}" cy="{cy}" r="4" fill="{color}"/>')


def spinner(cx, cy):
    out.append(
        f'<circle cx="{cx}" cy="{cy}" r="5" fill="none" stroke="{AMBER}" stroke-width="2" stroke-dasharray="23.6 7.8"'
        f' transform="rotate(-40 {cx} {cy})"/>'
    )


def logo(x, y, size, color=GREEN):
    out.append(f'<g transform="translate({x} {y}) scale({size / 20})" fill="{color}" shape-rendering="crispEdges"><path d="{LOGO}"/></g>')


# ------------------------------------------------------------------ the browser window
CH = 40  # the browser's own bar
rect(0, 0, W, H, BG, r=12)
rect(0.5, 0.5, W - 1, H - 1, "none", "#2A3040", 12)
out.append(f'<path d="M0 12a12 12 0 0 1 12-12h{W - 24}a12 12 0 0 1 12 12v{CH - 12}H0z" fill="#0A0C12"/>')
hline(0, W, CH, "#1F2430")
for i, c in enumerate(("#FF5F57", "#FEBC2E", "#28C840")):
    out.append(f'<circle cx="{20 + i * 18}" cy="20" r="6" fill="{c}" opacity=".85"/>')
rect(W / 2 - 210, 9, 420, 22, "#161A24", r=11)
out.append(f'<path d="M{W / 2 - 194} 18.5v-2.2a3 3 0 0 1 6 0v2.2" stroke="{FAINT}" stroke-width="1.4" fill="none"/>')
rect(W / 2 - 196, 18, 10, 7.5, FAINT, r=1.5)
spans(W / 2 - 178, 24.5, [("localhost", MUTED), (":7300", FAINT)], size=12)

# ------------------------------------------------------------------ top bar
Y = CH
rect(0, Y, W, 44, SURFACE)
hline(0, W, Y + 43)
logo(14, Y + 12, 20)
text(42, Y + 27, "grove", 15, FG, 600)
text(96, Y + 27.5, "/", 16, FAINT)
select(110, Y + 9, "acme-web", 170)
x = W - 12
x -= button(x, Y + 8, "?", "ghost", w=28, right=True) + 6
x -= button(x, Y + 8, "⚙", "ghost", w=28, right=True) + 6
x -= button(x, Y + 8, "Tools", "ghost", right=True) + 6
x -= button(x, Y + 8, "     Deploy", right=True) + 6
# Alf's glyph in the Deploy button
out.append(f'<path d="M{x + 12} {Y + 27}l5-11 5 11" stroke="{FG}" stroke-width="1.6" fill="none" stroke-linejoin="round"/>')
button(x, Y + 8, "✦ 2 suggestions", "sug", right=True)

# ------------------------------------------------------------------ sidebar
Y = CH + 44
SW = 248
rect(0, Y, SW, H - Y, SURFACE)
vline(SW - 1, Y, H)


def item(y, name, sub=None, glyph=None, dot_color=None, ring=False, meta=None, on=False, star=False, live=False):
    if on:
        rect(8, y, SW - 16, 40 if sub else 32, PRIMARY_BG, r=6)
        rect(0, y + 6, 2, (40 if sub else 32) - 12, PRIMARY, r=1)
    cy = y + (20 if sub else 16)
    if glyph:
        text(24, cy + 4.5, glyph, 13, MUTED, mono=True, anchor="middle")
    elif live:
        dot(24, cy, GREEN)
    elif dot_color:
        dot(24, cy, dot_color, ring)
    nx = 41
    if sub:
        spans(nx, y + 17, ([("★ ", STAR, 500)] if star else []) + [(name, FG, 500)], size=13)
        text(nx, y + 32, sub, 11, FAINT, mono=True)
    else:
        text(nx, cy + 4.5, name, 13, FG if not glyph or glyph == "▦" else MUTED, 500 if glyph == "▦" or not glyph else 400)
    if meta:
        text(SW - 18, cy + 4, meta, 11, MUTED, mono=True, anchor="end")


def head(y, label):
    text(16, y + 15, label, 10.5, FAINT, 600, extra=' letter-spacing=".84"')
    text(SW - 22, y + 16, "+", 15, MUTED, anchor="middle")


item(Y + 8, "Overview", glyph="▦")
head(Y + 54, "FEATURES")
fy = Y + 82
feats = [
    dict(name="main", sub="main checkout", dot_color=FAINT),
    dict(name="login-page", sub="⎇ grove/login-page", dot_color=AMBER, meta="4/7", on=True, star=True),
    dict(name="checkout", sub="⎇ grove/checkout", dot_color=AMBER, ring=True, meta="2/5"),
    dict(name="search", sub="⎇ grove/search", dot_color=RED, meta="3/6"),
    dict(name="api-docs", sub="⎇ grove/api-docs", dot_color=GREEN, meta="4/4"),
]
for f in feats:
    item(fy, **f)
    fy += 44
item(fy, "New feature", glyph="+")
fy += 50
head(fy, "CHATS")
fy += 28
item(fy, "Set up MCP", sub="Claude Code · 2h ago", live=True)
text(SW - 24, fy + 24, "⋯", 13, FAINT, anchor="middle")
fy += 44
item(fy, "API design notes", sub="Codex · yesterday", glyph="›")
text(SW - 24, fy + 24, "⋯", 13, FAINT, anchor="middle")

# the Alf card
ay = fy + 60
rect(8.5, ay + 0.5, SW - 17, 104, BG, BORDER, 8)
out.append(f'<path d="M{20} {ay + 25}l4.5-10 4.5 10" stroke="{FG}" stroke-width="1.5" fill="none" stroke-linejoin="round"/>')
text(35, ay + 24, "grove, always on", 12.5, FG, 600)
text(20, ay + 45, "Run grove on an Alf computer: it", 12, MUTED)
text(20, ay + 61, "stays up while your laptop sleeps.", 12, MUTED)
button(20, ay + 72, "Set it up", "primary", h=24, size=12)
button(96, ay + 72, "Hide", "ghost", h=24, size=12)

hline(0, SW - 1, H - 41)
button(8, H - 33, "+ Repository", "ghost", h=24, size=12)
button(SW - 9, H - 33, "⚙ Settings", "ghost", h=24, size=12, right=True)

# ------------------------------------------------------------------ the feature's header
MX = SW
Y = CH + 44
rect(MX, Y, W - MX, 52, BG)
hline(MX, W, Y + 51)
spinner_y = Y + 26
dot(MX + 20, spinner_y, AMBER)
text(MX + 32, Y + 32, "login-page", 16, FG, 600)
text(MX + 134, Y + 31, "★", 13, STAR)
px = MX + 158
pill(px, Y + 16, "⎇ grove/login-page")
x = W - 16
x -= button(x, Y + 12, "⋯", "ghost", w=28, right=True) + 6
x -= button(x, Y + 12, "$ Shell", "ghost", right=True) + 6
x -= button(x, Y + 12, "Open Claude Code", right=True) + 6
x -= button(x, Y + 12, "■ Stop", right=True) + 6
x -= button(x, Y + 12, "‖ Pause", right=True) + 6
x -= button(x, Y + 12, "▶ Run", "disabled", right=True) + 6
select(x - 64, Y + 13, "Auto", 64)
select(x - 64 - 6 - 116, Y + 13, "Claude Code", 116)

# ------------------------------------------------------------------ the queue
Y = CH + 44 + 52
QW = 392
rect(MX, Y, QW, H - Y, BG)
vline(MX + QW - 1, Y, H)
spans(MX + 14, Y + 22, [("QUEUE", FAINT, 600, False), ("  4/7", MUTED, 400, True)], size=10.5)
button(MX + QW - 12, Y + 8, "Clear done", "ghost", h=24, size=12, right=True)

tasks = [
    ("done", "prompt", "Add a login page with email and password", "1m 52s"),
    ("done", "shell", "Commit", None),
    ("done", "prompt", "Write tests for the login form", "48s"),
    ("done", "shell", "Commit", None),
    ("running", "prompt", "Show a message when the password is wrong", "running · 0:41"),
    ("pending", "shell", "Commit", None),
    ("pending", "prompt", "Add a “Forgot password?” link", None),
]
ty = Y + 36
for status, kind, title, info in tasks:
    auto = kind == "shell"
    h = 40 if info else 32
    if status == "running":
        rect(MX + 10.5, ty + 0.5, QW - 21, h - 1, SURFACE, BORDER, 6)
    sx = MX + 26
    if status == "done":
        text(sx, ty + 20, "✓", 12, GREEN, mono=True, anchor="middle")
    elif status == "running":
        spinner(sx, ty + 15)
    else:
        text(sx, ty + 20, "○", 12, FAINT, mono=True, anchor="middle")
    color = MUTED if status == "done" or auto else FG
    mark = ("✦ ", PRIMARY) if kind == "prompt" else ("$ ", VIOLET)
    spans(MX + 43, ty + 20, [(mark[0], mark[1], 400, True), (title, color)], size=13)
    if info:
        text(MX + 43, ty + 34, info, 11, AMBER if status == "running" else FAINT, mono=True)
    ty += h + 2

# waiting for "Done adding"
hy = ty + 8
rect(MX + 10.5, hy + 0.5, QW - 21, 38, SURFACE, BORDER, 6)
text(MX + 22, hy + 24, "When you're done adding: Push → Watch CI", 11.5, MUTED)
button(MX + QW - 18, hy + 7, "Done adding", h=24, size=12, right=True)

# the composer
cy0 = H - 152
rect(MX, cy0, QW - 1, 152, SURFACE)
hline(MX, MX + QW - 1, cy0)
rect(MX + 10.5, cy0 + 10.5, QW - 22, 108, BG, PRIMARY, 8)
text(MX + 22, cy0 + 32, "Remember the email on this computer", 13, FG)
seg_y = cy0 + 86
rect(MX + 18.5, seg_y + 0.5, 140, 25, "none", BORDER, 6)
rect(MX + 19, seg_y + 1, 70, 24, PRIMARY_BG, r=5)
vline(MX + 89, seg_y, seg_y + 26)
text(MX + 54, seg_y + 17, "✦ Prompt", 12, PRIMARY, 500, anchor="middle")
text(MX + 124, seg_y + 17, "$ Shell", 12, MUTED, 500, anchor="middle")
text(MX + 168, seg_y + 17, "Enter adds · ⇧Enter new line", 11, FAINT)
button(MX + QW - 18, seg_y, "Add", "primary", h=26, size=12, right=True)
text(MX + 12, cy0 + 138, "after each prompt: Commit  ·  when done: Push → Watch CI  (edit)", 11, FAINT, mono=True)

# ------------------------------------------------------------------ the tabs, on Output
RX = MX + QW
rect(RX, Y, W - RX, 38, SURFACE)
hline(RX, W, Y + 37)
tx = RX + 10
for label, on, n in (("Output", True, None), ("Changes", False, "3"), ("Preview", False, "1"), ("Files", False, None)):
    w = round(width(label, 13) + 22 + (24 if n else 0))
    text(tx + 11, Y + 24, label, 13, FG if on else MUTED, 500)
    if n:
        lx = tx + 11 + width(label, 13) + 7
        rect(lx, Y + 12, 18, 15, PANEL, r=7.5)
        text(lx + 9, Y + 23.5, n, 10.5, MUTED, mono=True, anchor="middle")
    if on:
        rect(tx, Y + 35, w, 2, PRIMARY)
    tx += w + 2

# subbar
SY = Y + 38
hline(RX, W, SY + 40)
spans(RX + 14, SY + 25, [("✦ ", PRIMARY, 400, True), ("Show a message when the password is wrong", FG, 500)], size=13)
pill(W - 16 - 66, SY + 11, "running", AMBER, AMBER_BG)

# the output
oy = SY + 68
ox = RX + 20


def tool(y, name, arg, tail=""):
    spans(ox, y, [("● ", GREEN), (name, FG, 600), ("  " + arg, OUT_TEXT)] + ([("  " + tail, FAINT)] if tail else []), size=12.5, mono=True)


def md(y, parts):
    spans(ox, y, parts, size=13.5)


tool(oy, "Read", "src/pages/login.tsx")
tool(oy + 22, "Read", "src/api/session.ts")
md(oy + 56, [("The form posts to ", FG), ("/api/session", "#E2B8FF", 400, True), (", which answers ", FG), ("401", FG, 700), (" for a wrong", FG)])
md(oy + 78, [("password, but the page doesn't look at it. I'll show the error under the field.", FG)])
tool(oy + 112, "Edit", "src/pages/login.tsx", "+14 −2")
# a code block, as the Output tab draws one
by = oy + 128
rect(ox + 0.5, by + 0.5, 560, 86, SURFACE, BORDER, 6)
code = [
    [("if", VIOLET), (" (res.status === ", OUT_TEXT), ("401", AMBER), (") {", OUT_TEXT)],
    [("  setError(", OUT_TEXT), ("\"That password isn't right.\"", GREEN), (");", OUT_TEXT)],
    [("  setPassword(", OUT_TEXT), ("\"\"", GREEN), (");", OUT_TEXT)],
    [("}", OUT_TEXT)],
]
for i, row in enumerate(code):
    spans(ox + 14, by + 22 + i * 18, [(t, c, 400, True) for t, c in row], size=12.5, mono=True)
tool(by + 116, "Bash", "npm test -- login")
spans(ox + 22, by + 138, [("✓ ", GREEN), ("9 passed", GREEN), ("  (1.4s)", FAINT)], size=12.5, mono=True)
md(by + 174, [("Done", FG, 700)])
md(by + 198, [("•  ", MUTED), ("A wrong password shows ", FG), ("That password isn't right.", FG, 600), (" under the field", FG)])
md(by + 220, [("•  ", MUTED), ("The email stays, the password is cleared", FG)])
md(by + 242, [("•  ", MUTED), ("Two new tests in ", FG), ("login.test.tsx", "#E2B8FF", 400, True)])

svg = (
    f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img"'
    f' aria-label="grove in a browser: the login-page feature, its queue running, and what the agent did in the Output tab">'
    f'<clipPath id="c"><rect width="{W}" height="{H}" rx="12"/></clipPath><g clip-path="url(#c)">'
    + "".join(out)
    + "</g></svg>\n"
)
OUT.write_text(svg, encoding="utf-8")
print(f"wrote {OUT.relative_to(ROOT)}")
