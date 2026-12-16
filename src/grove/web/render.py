"""A task's output as HTML for the page: the agent's text as Markdown (code highlighted), everything
else as terminal text with its colours."""

from __future__ import annotations

import html
import os
import re
import time
from functools import lru_cache
from pathlib import Path

from ..formatters import MD

FIRST = 400_000  # a long log: the page starts with its end

# ---------------------------------------------------------------- terminal colours

SGR = re.compile(r"\x1b\[([0-9;:]*)m")
OTHER = re.compile(r"\x1b(\[[0-9;?<>=]*[ -/]*[@-ln-~]|\][^\x07\x1b]*(\x07|\x1b\\)|[()][0-9A-Za-z]|[@-Z\\-_=>])")
BASIC = ["#1A1F2B", "#F7768E", "#5BD69A", "#E0AF68", "#7AA2FF", "#BB9AF7", "#7DCFFF", "#D6DAE4"]
BRIGHT = ["#4E566A", "#FF8FA3", "#73E6AC", "#F2C485", "#94B4FF", "#CDB2FA", "#A3DEFF", "#FFFFFF"]


def _xterm256(n: int) -> str:
    if n < 8:
        return BASIC[n]
    if n < 16:
        return BRIGHT[n - 8]
    if n < 232:
        n -= 16
        steps = [0, 95, 135, 175, 215, 255]
        return f"#{steps[n // 36]:02x}{steps[(n // 6) % 6]:02x}{steps[n % 6]:02x}"
    v = 8 + (n - 232) * 10
    return f"#{v:02x}{v:02x}{v:02x}"


def _colour(params: list[int], i: int) -> tuple[str, int]:
    """A 38/48 colour from params[i:] (5;n or 2;r;g;b): the colour and how many params it took."""
    if i < len(params) and params[i] == 5 and i + 1 < len(params):
        return _xterm256(params[i + 1] % 256), 2
    if i < len(params) and params[i] == 2 and i + 3 < len(params):
        r, g, b = (max(0, min(255, x)) for x in params[i + 1:i + 4])
        return f"#{r:02x}{g:02x}{b:02x}", 4
    return "", 1


def ansi_html(line: str) -> str:
    """One line of terminal output, its SGR colours as spans; other escape codes dropped."""
    if "\r" in line.rstrip("\r"):  # a progress bar redrawn in place: what's left is the last
        line = line.rstrip("\r").rsplit("\r", 1)[-1]
    line = OTHER.sub("", line)
    out: list[str] = []
    fg = bg = ""
    bold = dim = italic = under = strike = False
    pos = 0
    for m in list(SGR.finditer(line)) + [None]:
        end = m.start() if m else len(line)
        if end > pos:
            text = html.escape(line[pos:end])
            style = []
            if fg:
                style.append(f"color:{fg}")
            if bg:
                style.append(f"background:{bg}")
            if bold:
                style.append("font-weight:600")
            if dim:
                style.append("opacity:.65")
            if italic:
                style.append("font-style:italic")
            deco = " ".join(d for d, on in (("underline", under), ("line-through", strike)) if on)
            if deco:
                style.append(f"text-decoration:{deco}")
            out.append(f'<span style="{";".join(style)}">{text}</span>' if style else text)
        if m is None:
            break
        pos = m.end()
        raw = m.group(1).replace(":", ";")
        params = [int(x) if x.isdigit() else 0 for x in raw.split(";")] if raw else [0]
        i = 0
        while i < len(params):
            p = params[i]
            if p == 0:
                fg = bg = ""
                bold = dim = italic = under = strike = False
            elif p == 1:
                bold = True
            elif p == 2:
                dim = True
            elif p == 3:
                italic = True
            elif p == 4:
                under = True
            elif p == 9:
                strike = True
            elif p == 22:
                bold = dim = False
            elif p == 23:
                italic = False
            elif p == 24:
                under = False
            elif p == 29:
                strike = False
            elif 30 <= p <= 37:
                fg = BASIC[p - 30]
            elif 90 <= p <= 97:
                fg = BRIGHT[p - 90]
            elif 40 <= p <= 47:
                bg = BASIC[p - 40]
            elif 100 <= p <= 107:
                bg = BRIGHT[p - 100]
            elif p == 39:
                fg = ""
            elif p == 49:
                bg = ""
            elif p in (38, 48):
                c, used = _colour(params, i + 1)
                if p == 38:
                    fg = c
                else:
                    bg = c
                i += used
            i += 1
    return "".join(out)


# ---------------------------------------------------------------- markdown


@lru_cache(maxsize=1)
def _md():
    from markdown_it import MarkdownIt

    def fence(code: str, lang: str, _attrs: str) -> str:
        from pygments import highlight
        from pygments.formatters import HtmlFormatter
        from pygments.lexers import get_lexer_by_name
        from pygments.util import ClassNotFound

        try:
            lexer = get_lexer_by_name(lang.split()[0]) if lang.strip() else None
        except ClassNotFound:
            lexer = None
        if lexer is None:
            return ""  # as it is (escaped)
        return highlight(code, lexer, HtmlFormatter(style="github-dark", noclasses=True, nowrap=True))

    md = MarkdownIt("commonmark", {"html": False, "highlight": fence, "linkify": False})
    md.enable("table").enable("strikethrough")
    return md


SAFE_LINK = re.compile(r'<a href="(?!https?:|mailto:|#|/)[^"]*"', re.I)


def markdown_html(text: str) -> str:
    out = _md().render(text)
    out = SAFE_LINK.sub("<a", out)  # no javascript: (or other) links
    return out.replace("<a href=", '<a target="_blank" rel="noopener" href=')


# ---------------------------------------------------------------- a log, a piece at a time


def log_chunk(path: Path, offset: int, finished: bool) -> dict:
    """What's new in a task's log since offset: {"items": [{"md": html} | {"text": [html lines]}],
    "offset": where the next call starts, "size": the file's, "reset": the page should start over}.
    The agent's Markdown is sent once a block is whole: the next line isn't part of it, or nothing
    more has come for a while (or the task ended), so a list or code block isn't cut in two."""
    try:
        st = path.stat()
    except OSError:
        return {"items": [], "offset": 0, "size": 0, "reset": offset > 0}
    size = st.st_size
    reset = False
    if size < offset:  # the log was replaced: from the start
        offset, reset = 0, True
    start = offset
    if start == 0 and size > FIRST:
        start = size - FIRST
    if size == start:
        return {"items": [], "offset": size, "size": size, "reset": reset}
    with open(path, "rb") as f:
        f.seek(start)
        data = f.read(size - start)
    if start != offset:  # began mid-file: from the next whole line
        nl = data.find(b"\n")
        data, start = (data[nl + 1:], start + nl + 1) if nl >= 0 else (b"", size)
    quiet = finished or time.time() - st.st_mtime > 1.5
    text = data.decode("utf-8", errors="replace")
    lines = text.split("\n")
    rest = lines.pop()  # not ended with a newline yet
    if quiet and rest:
        lines.append(rest)
        rest = ""
    items: list[dict] = []
    md: list[str] = []
    md_start = -1  # where the Markdown block being read began (bytes into data)
    used = 0  # bytes of data the items cover
    pos = 0
    for line in lines:
        nbytes = len(line.encode("utf-8", errors="replace")) + 1
        if line.endswith("\r"):
            line = line[:-1]
        if line.startswith(MD):
            if not md:
                md_start = pos
            md.append(line[1:])
        else:
            if md:
                items.append({"md": markdown_html("\n".join(md))})
                md = []
            plain = ansi_html(line)
            if items and "text" in items[-1]:
                items[-1]["text"].append(plain)
            else:
                items.append({"text": [plain]})
            used = pos + nbytes
        pos += nbytes
        if not md:
            used = pos
    if md:
        if quiet:
            items.append({"md": markdown_html("\n".join(md))})
            used = pos
        else:
            used = md_start  # not whole yet: again next time
    return {"items": items, "offset": start + min(used, len(data)), "size": size, "reset": reset}


def last_line(path: Path) -> str:
    """The last thing a log says (for a feature's card)."""
    from ..formatters import plain

    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - 4096))
            data = f.read().decode(errors="replace")
    except OSError:
        return ""
    for line in reversed(data.splitlines()):
        line = plain(line).strip().lstrip(MD)
        if line and not line.startswith("──"):
            return line[:200]
    return ""
