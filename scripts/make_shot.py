"""Draw the website's product shot: grove's page, in a browser window.

    python scripts/make_shot.py

It writes site/shots/feature.svg: a feature with its queue running and the Output tab, another
feature's question waiting in the inbox, and the status line, drawn with the colours and sizes of
src/grove/web/static/app.css (monospace, square boxes, the chosen thing in reverse video). It's a
drawing, not a screenshot, so it looks the same everywhere; change it here when the page changes.
"""

from __future__ import annotations

from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "site" / "shots" / "feature.svg"

W, H = 1280, 749  # the same shape as the <img> on the site (1880 × 1100)

# app.css
BG, SURFACE, PANEL, RAISED = "#0B0D11", "#0F1217", "#161A21", "#1C212A"
BORDER, BORDER_HI, LINE, LINE_HI, SEL = "#2A303B", "#3B4351", "#1C2129", "#272D37", "#1D2940"
FG, MUTED, FAINT = "#D4D9E2", "#8790A3", "#535B6C"
PRIMARY, PRIMARY_BG, VIOLET = "#7AA2F7", "#151E33", "#BB9AF7"
AMBER, AMBER_BG, GREEN, GREEN_BG, RED = "#E0AF68", "#1F1A12", "#5BD69A", "#102019", "#F7768E"
OUT_TEXT, CODE = "#B9C0D0", "#C8B6F2"
MONO = "'JetBrains Mono', 'SF Mono', ui-monospace, Menlo, Consolas, 'DejaVu Sans Mono', 'Liberation Mono', monospace"
CW = 0.6  # a monospace character's width, in font sizes

LOGO = (
    "M8 0h4v1h-4zM6 1h8v1h-8zM6 2h8v1h-8zM5 3h10v1h-10zM5 4h10v1h-10zM5 5h10v1h-10zM5 6h10v1h-10zM16 6h2v1h-2z"
    "M2 7h3v1h-3zM6 7h8v1h-8zM15 7h4v1h-4zM1 8h4v1h-4zM6 8h8v1h-8zM15 8h5v1h-5zM0 9h6v1h-6zM8 9h4v1h-4zM14 9h6v1h-6z"
    "M0 10h8v1h-8zM12 10h8v1h-8zM0 11h8v1h-8zM12 11h8v1h-8zM0 12h8v1h-8zM9 12h2v1h-2zM13 12h6v1h-6zM1 13h6v1h-6z"
    "M9 13h2v1h-2zM14 13h4v1h-4zM2 14h4v1h-4zM9 14h2v1h-2zM9 15h2v1h-2zM15 15h2v1h-2zM3 16h2v1h-2zM9 16h2v1h-2z"
    "M15 16h2v1h-2zM3 17h2v1h-2zM9 17h2v1h-2zM15 17h2v1h-2zM3 18h2v1h-2zM9 18h2v1h-2zM15 18h2v1h-2zM3 19h2v1h-2z"
    "M9 19h2v1h-2zM15 19h2v1h-2z"
)

out: list[str] = []


def rect(x, y, w, h, fill="none", stroke=None, extra=""):
    s = f' stroke="{stroke}"' if stroke else ""
    out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{fill}"{s}{extra}/>')


def box(x, y, w, h, stroke, fill="none", extra=""):
    """A 1px border on whole pixels."""
    rect(x + 0.5, y + 0.5, w - 1, h - 1, fill, stroke, extra)


def hline(x1, x2, y, color=BORDER):
    out.append(f'<path d="M{x1} {y + 0.5}H{x2}" stroke="{color}"/>')


def vline(x, y1, y2, color=BORDER):
    out.append(f'<path d="M{x + 0.5} {y1}V{y2}" stroke="{color}"/>')


def width(s, size=12):
    return len(s) * size * CW


def text(x, y, s, size=12, color=FG, weight=400, anchor="start", extra=""):
    out.append(
        f'<text x="{x}" y="{y}" font-family="{MONO}" font-size="{size}" font-weight="{weight}" fill="{color}"'
        f' text-anchor="{anchor}" xml:space="preserve"{extra}>{escape(s)}</text>'
    )


def spans(x, y, parts, size=12):
    """One line in several colours: parts are (text, colour[, weight])."""
    inner = "".join(
        f'<tspan fill="{p[1]}" font-weight="{p[2] if len(p) > 2 else 400}">{escape(p[0])}</tspan>' for p in parts
    )
    out.append(f'<text x="{x}" y="{y}" font-family="{MONO}" font-size="{size}" xml:space="preserve">{inner}</text>')


def button(x, y, label, kind="", h=26, size=12, w=None, right=False):
    """app.css's [ button ]; x is its left edge (its right edge with right=True). Returns its width."""
    w = w or round(width(label, size) + 18)
    if right:
        x -= w
    fill, stroke, color, weight = "none", BORDER, FG, 500
    if kind == "primary":
        fill, stroke, color, weight = PRIMARY, PRIMARY, BG, 700
    elif kind == "ghost":
        stroke, color = None, MUTED
    elif kind == "sug":
        stroke, color = "#5E5080", VIOLET
    elif kind == "success":
        stroke, color = "#2F6B4F", GREEN
    elif kind == "danger":
        color = RED
    elif kind == "disabled":
        stroke, color = LINE_HI, FAINT
    if stroke or fill != "none":
        box(x, y, w, h, stroke or fill, fill)
    text(x + w / 2, y + h / 2 + size * 0.36, label, size, color, weight, anchor="middle")
    return w


def pill(x, y, label, fg=MUTED, border=LINE_HI):
    w = round(width(label, 11.5) + 12)
    box(x, y, w, 19, border)
    text(x + 6, y + 13.5, label, 11.5, fg, 500)
    return w


def select(x, y, label, w, h=26):
    box(x, y, w, h, BORDER)
    text(x + 8, y + h / 2 + 4.3, label, 12)
    out.append(f'<path d="M{x + w - 16} {y + h / 2 - 2}h8l-4 5z" fill="{MUTED}"/>')


def seg(x, y, labels, on, on_fill=FG, h=26, label=None):
    """[ a │ b │ c ], the chosen one in reverse video. Returns its width."""
    parts = ([(label, None)] if label else []) + [(lab, lab == on) for lab in labels]
    ws = [round(width(t, 12 if c is not None else 11.5) + 14) for t, c in parts]
    total = sum(ws)
    box(x, y, total, h, BORDER)
    cx = x
    for (t, chosen), w in zip(parts, ws):
        if cx > x:
            vline(cx, y + 1, y + h - 1, LINE_HI)
        if chosen:
            rect(cx + 1, y + 1, w - 1, h - 2, on_fill)
        color = FAINT if chosen is None else BG if chosen else MUTED
        text(cx + w / 2, y + h / 2 + 4.3, t, 11.5 if chosen is None else 12, color, 700 if chosen else 500, anchor="middle")
        cx += w
    return total


def dot(cx, cy, color, r=4):
    out.append(f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="{color}"/>')


def logo(x, y, size, color=GREEN):
    out.append(f'<g transform="translate({x} {y}) scale({size / 20})" fill="{color}" shape-rendering="crispEdges"><path d="{LOGO}"/></g>')


def caret(x, y, h=14):
    rect(x, y, round(h * 0.55), h, GREEN)


def head(x, y, label, x2, plus=True):
    """── LABEL ──────────── +"""
    text(x, y, "──", 11, FAINT, 600)
    text(x + 22, y, label, 11, FAINT, 600, extra=' letter-spacing=".66"')
    lx = x + 22 + width(label, 11) + len(label) * 0.66 + 8
    hline(lx, x2 - (22 if plus else 0), y - 4, LINE_HI)
    if plus:
        text(x2 - 10, y + 1, "+", 14, MUTED, anchor="middle")


# ------------------------------------------------------------------ the browser window
CH = 38  # the browser's own bar
rect(0, 0, W, H, BG)
rect(0, 0, W, CH, "#08090C")
hline(0, W, CH - 1, "#1F2430")
for i, c in enumerate(("#FF5F57", "#FEBC2E", "#28C840")):
    out.append(f'<circle cx="{18 + i * 18}" cy="19" r="5.5" fill="{c}" opacity=".85"/>')
rect(W / 2 - 200, 8, 400, 22, "#13161D")
spans(W / 2 - 184, 23.5, [("localhost", MUTED), (":7300", FAINT)], size=12)

# ------------------------------------------------------------------ top bar (40px)
Y = CH
TOP = 40
rect(0, Y, W, TOP, BG)
hline(0, W, Y + TOP - 1)
# the sidebar toggle
box(15, Y + 13, 14, 13, FAINT, extra=' stroke-width="1.2"')
vline(19, Y + 13, Y + 26, FAINT)
logo(44, Y + 11, 18)
text(68, Y + 25, "grove", 13.5, FG, 700)
caret(68 + width("grove", 13.5) + 3, Y + 13, 14)
text(130, Y + 25, "/", 14, FAINT)
select(146, Y + 7, "acme-web", 170)
x = W - 10
x -= button(x, Y + 7, "?", "ghost", w=26, right=True) + 4
x -= button(x, Y + 7, "⚙", "ghost", w=26, right=True) + 4
x -= button(x, Y + 7, "Tools", "ghost", right=True) + 4
x -= button(x, Y + 7, "   Deploy", right=True) + 4
out.append(f'<path d="M{x + 11} {Y + 25}l4.5-10 4.5 10" stroke="{FG}" stroke-width="1.5" fill="none" stroke-linejoin="miter"/>')
button(x, Y + 7, "*2 suggestions", "sug", right=True)

# ------------------------------------------------------------------ status line, at the very bottom (24px)
SB = 24
SY = H - SB
rect(0, SY, W, SB, PANEL)
hline(0, W, SY, BORDER)


def status_seg(x, parts, fill=None, sep=True):
    w = round(sum(width(p[0], 11.5) for p in parts) + 18)
    if fill:
        rect(x, SY + 1, w, SB - 1, fill)
    elif sep:
        vline(x, SY + 1, H, LINE_HI)
    spans(x + 9, SY + 16, parts, size=11.5)
    return w


sx = 0
sx += status_seg(sx, [("LIVE", BG, 700)], fill=GREEN)
sx += status_seg(sx, [("~/", FAINT), ("acme-web", MUTED), (" ⎇ grove/login-page", FAINT)], sep=False)
sx += status_seg(sx, [("⠼ ", AMBER, 700), ("1 running", AMBER)])
sx += status_seg(sx, [("? ", AMBER, 700), ("2 features waiting for you", AMBER)])
sx += status_seg(sx, [("✗ ", RED), ("1 failed", RED)])
right = [("n", "new"), ("c", "chat"), ("b", "sidebar"), ("f", "full screen"), ("?", "help")]
kx = W - 12 - width("09:41", 11.5) - 18 - width("⤢ full screen", 11.5) - 18
vline(kx, SY + 1, H, LINE_HI)
text(kx + 9, SY + 16, "⤢ full screen", 11.5, MUTED)
vline(W - width("09:41", 11.5) - 18, SY + 1, H, LINE_HI)
text(W - 9, SY + 16, "09:41", 11.5, FAINT, anchor="end")
kx -= 6
for k, word in reversed(right):
    kx -= width(word, 11.5) + 14
    text(kx, SY + 16, word, 11.5, FAINT)
    kx -= width(k, 11.5) + 8
    rect(kx, SY + 5, width(k, 11.5) + 6, 14, MUTED)
    text(kx + 3, SY + 16, k, 11.5, BG, 600)

# ------------------------------------------------------------------ sidebar (252px)
Y = CH + TOP
SW = 252
rect(0, Y, SW, SY - Y, BG)
vline(SW - 1, Y, SY)


def item(y, name, sub=None, glyph=None, dot_color=None, meta=None, on=False, star=False, spin=False):
    h = 40 if sub else 30
    if on:
        rect(0, y, SW - 1, h, SEL)
        text(0, y + h / 2 + 5, "▌", 14, PRIMARY)
    cy = y + h / 2
    if glyph:
        text(24, cy + 4.5, glyph, 13, MUTED, anchor="middle")
    elif spin:
        text(24, cy + 4.5, "⠼", 13, AMBER, 600, anchor="middle")
    elif dot_color:
        dot(24, cy, dot_color)
    nx = 40
    if sub:
        spans(nx, y + 17, ([("★ ", AMBER, 500)] if star else []) + [(name, FG, 500)], size=12.5)
        text(nx, y + 32, sub, 11, MUTED if on else FAINT)
    else:
        text(nx, cy + 4.5, name, 12.5, MUTED if glyph == "+" else FG, 500)
    if meta:
        text(SW - 14, cy + 4, meta, 11, MUTED, anchor="end")


item(Y + 6, "Overview", glyph="▦")
head(10, Y + 58, "FEATURES", SW - 6)
fy = Y + 68
feats = [
    dict(name="main", sub="main checkout", dot_color=FAINT),
    dict(name="login-page", sub="⎇ grove/login-page", spin=True, meta="4/7", on=True, star=True),
    dict(name="checkout", sub="⎇ grove/checkout", dot_color=AMBER, meta="2/5"),
    dict(name="search", sub="⎇ grove/search", dot_color=RED, meta="3/6"),
    dict(name="api-docs", sub="⎇ grove/api-docs", dot_color=AMBER, meta="1/4"),
    dict(name="dark-mode", sub="⎇ grove/dark-mode", dot_color=GREEN, meta="4/4"),
]
for f in feats:
    item(fy, **f)
    fy += 40
item(fy, "New feature", glyph="+")
fy += 44
head(10, fy + 8, "CHATS", SW - 6)
fy += 18
item(fy, "Set up MCP", sub="Claude Code · 2h ago", dot_color=GREEN)
text(SW - 18, fy + 24, "⋯", 13, FAINT, anchor="middle")
fy += 40
item(fy, "API design notes", sub="Codex · yesterday", glyph="›")
text(SW - 18, fy + 24, "⋯", 13, FAINT, anchor="middle")

# the Alf card, dashed
ay = fy + 52
box(8, ay, SW - 16, 96, BORDER_HI, BG, extra=' stroke-dasharray="3 3"')
out.append(f'<path d="M19 {ay + 23}l4.5-10 4.5 10" stroke="{FG}" stroke-width="1.5" fill="none"/>')
text(34, ay + 22, "grove, always on", 12, FG, 700)
text(18, ay + 42, "Run it on an Alf computer: it", 11.5, MUTED)
text(18, ay + 58, "stays up while you're away.", 11.5, MUTED)
button(18, ay + 66, "Set it up", "primary", h=22, size=11.5)
button(98, ay + 66, "Hide", "ghost", h=22, size=11.5)

hline(0, SW - 1, SY - 35)
button(8, SY - 29, "+ Repository", "ghost", h=22, size=11.5)
button(SW - 9, SY - 29, "⚙ Settings", "ghost", h=22, size=11.5, right=True)

# ------------------------------------------------------------------ the feature's header
MX = SW
Y = CH + TOP
HH = 44
rect(MX, Y, W - MX, HH, BG)
hline(MX, W, Y + HH - 1)
text(MX + 16, Y + 27, "⠼", 13, AMBER, 600, anchor="middle")
text(MX + 28, Y + 27, "login-page", 14, FG, 700)
text(MX + 28 + width("login-page", 14) + 8, Y + 27, "★", 13, AMBER)
pill(MX + 28 + width("login-page", 14) + 28, Y + 12, "⎇ grove/login-page")
x = W - 12
x -= button(x, Y + 9, "⋯", "ghost", w=26, right=True) + 4
x -= button(x, Y + 9, "■ Stop", right=True) + 4
x -= button(x, Y + 9, "‖ Pause", right=True) + 4
x -= button(x, Y + 9, "▶ Run", "disabled", right=True) + 8
x -= 70
select(x, Y + 9, "Auto", 66)
labels = ["default", "opus", "sonnet", "haiku"]
w = sum(round(width(t) + 14) for t in labels) + round(width("model", 11.5) + 14)
x -= w + 4
seg(x, Y + 9, labels, "opus", on_fill=VIOLET, label="model")
x -= 4 + 118
select(x, Y + 9, "Claude Code", 118)

# ------------------------------------------------------------------ the queue (400px)
Y = CH + TOP + HH
QW = 400
rect(MX, Y, QW, SY - Y, BG)
vline(MX + QW - 1, Y, SY)
spans(MX + 10, Y + 22, [("── ", FAINT, 600), ("QUEUE", FAINT, 600), ("  4/7", MUTED)], size=11)
button(MX + QW - 10, Y + 8, "Clear done", "ghost", h=22, size=11.5, right=True)

tasks = [
    ("done", "prompt", "Add a login page with email and password", "1m 52s"),
    ("done", "shell", "Commit", None),
    ("done", "prompt", "Write tests for the login form", "48s"),
    ("done", "shell", "Commit", None),
    ("running", "prompt", "Show a message when the password is wrong", "running · 0:41"),
    ("pending", "shell", "Commit", None),
    ("pending", "prompt", "Add a “Forgot password?” link", "📎 sketch.png"),
]
ty = Y + 34
for status, kind, title, info in tasks:
    auto = kind == "shell"
    h = 42 if info else 28
    if status == "running":
        rect(MX, ty, QW - 1, h, AMBER_BG)
        text(MX, ty + 19, "▌", 14, AMBER)
    sx_ = MX + 18
    if status == "done":
        text(sx_, ty + 19, "✓", 12, GREEN, 600, anchor="middle")
    elif status == "running":
        text(sx_, ty + 19, "⠼", 13, AMBER, 600, anchor="middle")
    else:
        text(sx_, ty + 19, "○", 12, FAINT, anchor="middle")
    color = MUTED if status == "done" or auto else FG
    mark = ("✦ ", PRIMARY) if kind == "prompt" else ("$ ", VIOLET)
    spans(MX + 34, ty + 19, [(mark[0], mark[1]), (title, color)], size=12.5)
    if info:
        text(MX + 34, ty + 34, info, 11, AMBER if status == "running" else FAINT)
    ty += h

# waiting for "Done adding"
hy = ty + 10
box(MX + 10, hy, QW - 20, 36, BORDER)
spans(MX + 20, hy + 22, [("When you're done: ", MUTED), ("Push → Watch CI", MUTED)], size=11.5)
button(MX + QW - 16, hy + 7, "Done adding", h=22, size=11.5, right=True)

# the composer
cy0 = SY - 150
rect(MX, cy0, QW - 1, 150, BG)
hline(MX, MX + QW - 1, cy0)
box(MX + 10, cy0 + 8, QW - 20, 112, PRIMARY)
text(MX + 20, cy0 + 30, "Remember the email on this computer", 12.5, FG)
caret(MX + 20 + width("Remember the email on this computer", 12.5) + 1, cy0 + 19, 14)
bar_y = cy0 + 86
seg(MX + 16, bar_y, ["prompt", "shell"], "prompt")
# 📎, drawn
px_ = MX + 16 + 120
out.append(
    f'<path d="M{px_ + 10} {bar_y + 8}v8.5a2.5 2.5 0 0 1-5 0v-9a1.6 1.6 0 0 1 3.2 0v8" stroke="{MUTED}" stroke-width="1.3" fill="none"/>'
)
kx = px_ + 26
for k, word in (("↵", " add"), ("⇧↵", " new line")):
    kw = width(k, 10.5) + 8
    box(kx, bar_y + 5, kw, 16, BORDER_HI, PANEL)
    text(kx + kw / 2, bar_y + 17, k, 10.5, FG, 500, anchor="middle")
    text(kx + kw, bar_y + 17, word, 11, FAINT)
    kx += kw + width(word, 11) + 8
button(MX + QW - 16, bar_y, "Add", "primary", h=26, size=12, right=True)
text(MX + 12, cy0 + 138, "after each prompt: Commit · when done: Push → Watch CI", 11, FAINT)

# ------------------------------------------------------------------ the tabs: 1:output*
RX = MX + QW
TH = 30
rect(RX, Y, W - RX, TH, BG)
hline(RX, W, Y + TH - 1)
tx = RX
for i, (label, on, n) in enumerate((("output", True, None), ("changes", False, "3"), ("preview", False, "1"), ("files", False, None)), 1):
    t = f"{i}:{label}" + ("*" if on else "") + (f" ({n})" if n else "")
    w = round(width(t) + 22)
    if on:
        rect(tx, Y, w, TH - 1, FG)
        text(tx + 11, Y + 19.5, t, 12, BG, 700)
    else:
        spans(tx + 11, Y + 19.5, [(f"{i}:", FAINT, 500), (label, MUTED, 500)] + ([(f" ({n})", MUTED)] if n else []), size=12)
    vline(tx + w, Y, Y + TH - 1, LINE)
    tx += w + 1

# the output
oy = Y + TH + 28
ox = RX + 18


def tool(y, name, arg, tail=""):
    spans(ox, y, [("● ", GREEN), (name, FG, 700), ("  " + arg, OUT_TEXT)] + ([("  " + tail, FAINT)] if tail else []), size=12)


def result(y, s, color=FAINT):
    spans(ox + 8, y, [("│ ", LINE_HI), (s, color)], size=12)


def md(y, parts):
    spans(ox, y, parts, size=12.5)


tool(oy, "Read", "src/pages/login.tsx")
result(oy + 18, "84 lines")
tool(oy + 40, "Grep", "\"401\" src/api")
result(oy + 58, "src/api/session.ts:31   return res.status(401).json(…)")
md(oy + 90, [("The form posts to ", FG), ("/api/session", CODE), (", which answers ", FG), ("401", FG, 700), (" for a", FG)])
md(oy + 110, [("wrong password, but the page never looks at it. I'll show the", FG)])
md(oy + 130, [("error under the field.", FG)])
tool(oy + 162, "Edit", "src/pages/login.tsx", "+14 −2")
by = oy + 176
box(ox + 8, by, 520, 78, LINE_HI, SURFACE)
code = [
    [("if", VIOLET), (" (res.status === ", OUT_TEXT), ("401", AMBER), (") {", OUT_TEXT)],
    [("  setError(", OUT_TEXT), ("\"That password isn't right.\"", GREEN), (");", OUT_TEXT)],
    [("  setPassword(", OUT_TEXT), ("\"\"", GREEN), (");", OUT_TEXT)],
    [("}", OUT_TEXT)],
]
for i, row in enumerate(code):
    spans(ox + 20, by + 20 + i * 16, row, size=12)
tool(by + 102, "Bash", "npm test")
result(by + 120, "✓ 9 passed (1.4s)", GREEN)
text(ox, by + 150, "⠼", 13, AMBER, 600)
text(ox + 16, by + 150, "working · 0:41", 12, AMBER)

# ------------------------------------------------------------------ the inbox, in the corner: what's waiting for you
IW, IH = 440, 262
ix, iy = W - 12 - IW, SY - 10 - IH
rect(ix + 6, iy + 6, IW, IH, "#000000", extra=' opacity=".45"')  # the app's hard shadow
rect(ix, iy, IW, IH, BG)
rect(ix, iy, IW, 30, AMBER_BG)
hline(ix, ix + IW, iy + 29, AMBER)
box(ix, iy, IW, IH, AMBER)
text(ix + 12, iy + 20, "?", 12.5, AMBER, 700)
text(ix + 28, iy + 20, "Waiting for you", 12.5, FG, 700)
text(ix + IW - 64, iy + 20, "‹ 1 / 2 ›", 11.5, MUTED, anchor="end")
text(ix + IW - 20, iy + 20, "–", 13, MUTED, anchor="middle")
spans(ix + 12, iy + 52, [("Claude Code in ", FAINT), ("checkout", FG, 700)], size=12)
text(ix + IW - 12, iy + 52, "Open →", 12, PRIMARY, anchor="end")
text(ix + 12, iy + 76, "Which payment provider should checkout use?", 12.5, FG, 700)
opts = [
    ("Stripe", "Cards, Apple Pay and Google Pay; we have a key"),
    ("Paddle", "Handles VAT and invoices for us"),
    ("Both, behind a flag", "Stripe first, Paddle for the EU"),
]
oy2 = iy + 88
for i, (label, desc) in enumerate(opts):
    box(ix + 12, oy2, IW - 24, 42, AMBER if i == 0 else BORDER, AMBER_BG if i == 0 else BG)
    text(ix + 24, oy2 + 18, "○", 12, AMBER if i == 0 else MUTED)
    text(ix + 44, oy2 + 18, label, 12, FG, 700)
    text(ix + 44, oy2 + 34, desc, 11.5, MUTED)
    oy2 += 46
text(ix + 12, oy2 + 18, "Something else…", 12, PRIMARY)
text(ix + IW - 12, oy2 + 18, "Skip", 12, PRIMARY, anchor="end")

svg = (
    f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img"'
    f' aria-label="grove in a browser: the login-page feature, its queue running, the Output tab, and a question'
    f' from another feature waiting in the corner">'
    + "".join(out)
    + "</svg>\n"
)
OUT.write_text(svg, encoding="utf-8")
print(f"wrote {OUT.relative_to(ROOT)}")
