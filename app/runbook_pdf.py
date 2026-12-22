"""The runbook as a PDF (2.1.22), from the runbook's own Markdown, so it says exactly what the .md file says.

No new package: matplotlib (already needed for the report charts) writes the PDF with its own DejaVu fonts embedded
as TrueType, so the text is real text that can be selected and copied, works offline and shows any character.

Layout: A4 portrait. Headings, paragraphs (bold and `code` inline), bullets, notes, command boxes and tables. A long
command is split the way a shell reads it: at a space outside quotes, with " \\" at the end of the line, so the lines
copied from the PDF still run as one command. A line that can't be split safely (inside quotes) is set smaller to fit.
Tables never split a row; on a new page their header row comes again. A step's title stays with what follows it.
"""
from __future__ import annotations

import io
import math
from typing import Any

import matplotlib

matplotlib.use("Agg")
from matplotlib import font_manager as fm  # noqa: E402
from matplotlib.backends.backend_agg import RendererAgg  # noqa: E402
from matplotlib.backends.backend_pdf import PdfPages  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402
from matplotlib.patches import Rectangle  # noqa: E402

from . import runbook as rbm  # noqa: E402

PAGE_W, PAGE_H = 595.0, 842.0          # A4 in points
MARGIN = 42.0
TOP, BOTTOM = MARGIN, PAGE_H - MARGIN - 14   # room for the footer
WIDTH = PAGE_W - 2 * MARGIN

SANS = fm.FontProperties(family="DejaVu Sans")
BOLD = fm.FontProperties(family="DejaVu Sans", weight="bold")
MONO = fm.FontProperties(family="DejaVu Sans Mono")

NAVY, TEAL, MUTED, CODE_BG, LINE, HEAD_BG = "#10162D", "#1A9FC0", "#5B677A", "#F2F4F7", "#C9D6E3", "#DCE6F0"
CODE_PT, BODY_PT, CELL_PT = 7.5, 9.0, 7.6
TABLE_W = (2.2, 2.4, 7.0)

_R = RendererAgg(10, 10, 72)       # measures text in points (72 dpi)


def text_w(s: str, prop: fm.FontProperties, size: float) -> float:
    if not s:
        return 0.0
    p = prop.copy()
    p.set_size(size)
    w, _, _ = _R.get_text_width_height_descent(s, p, ismath=False)
    return float(w)


# ---------------------------------------------------------------- wrapping

def wrap_words(text: str, prop, size: float, width: float) -> list[str]:
    """Greedy word wrap of plain text."""
    out: list[str] = []
    for para in str(text).split("\n"):
        line = ""
        for word in para.split(" "):
            trial = word if not line else line + " " + word
            if text_w(trial, prop, size) <= width or not line:
                line = trial
                while text_w(line, prop, size) > width and len(line) > 1:     # one word wider than the column
                    cut = max(1, int(len(line) * width / max(1.0, text_w(line, prop, size))) - 1)
                    out.append(line[:cut])
                    line = line[cut:]
            else:
                out.append(line)
                line = word
        out.append(line)
    return out


def wrap_runs(spans: list[tuple[str, str]], size: float, width: float) -> list[list[tuple[str, str]]]:
    """Wrap inline runs (text, kind) into lines of runs, splitting at spaces."""
    words: list[tuple[str, str]] = []
    for t, k in spans:
        parts = t.split(" ")
        for i, p in enumerate(parts):
            words.append((p + (" " if i < len(parts) - 1 else ""), k))
    lines: list[list[tuple[str, str]]] = [[]]
    x = 0.0
    for w, k in words:
        if not w:
            continue
        ww = text_w(w, _prop(k), size)
        if x + text_w(w.rstrip(" "), _prop(k), size) > width and lines[-1]:
            lines.append([])
            x = 0.0
            w = w.lstrip(" ")
            ww = text_w(w, _prop(k), size)
        lines[-1].append((w, k))
        x += ww
    return lines


def _prop(kind: str):
    return BOLD if kind == "b" else MONO if kind == "code" else SANS


def _breaks(s: str) -> list[int]:
    """Positions of spaces where a shell line may be split: outside quotes and outside $( ... ) / $(( ... ))."""
    out, q, depth = [], "", 0
    for i, ch in enumerate(s):
        if q:
            if ch == q:
                q = ""
            continue
        if ch in ("'", '"'):
            q = ch
        elif ch == "(" and (depth or (i and s[i - 1] == "$")):
            depth += 1
        elif ch == ")" and depth:
            depth -= 1
        elif ch == " " and not depth and i > 0 and s[i - 1] != "\\":
            out.append(i)
    return out


def _plain_prefix(s: str) -> bool:
    """True when s ends outside quotes and outside $( ... ): a word may be split there."""
    q, depth = "", 0
    for i, ch in enumerate(s):
        if q:
            if ch == q:
                q = ""
            continue
        if ch in ("'", '"'):
            q = ch
        elif ch == "(" and (depth or (i and s[i - 1] == "$")):
            depth += 1
        elif ch == ")" and depth:
            depth -= 1
    return not q and not depth and not s.endswith("$")


def shell_lines(line: str, maxc: int) -> list[str]:
    """Split one shell line into lines of at most maxc characters that still run as one command when pasted: at a
    space outside quotes and $( ) (" \\" at the end, the next line indented), or inside a long plain word ("\\" at the
    end, the next line not indented, so the word stays whole). A quoted word longer than a line stays whole on its own
    line (the PDF sets it smaller)."""
    if len(line) <= maxc:
        return [line]
    out: list[str] = []
    rest, indent = line, ""
    while len(indent) + len(rest) > maxc:
        room = maxc - len(indent) - 2               # leave room for " \\"
        bs = _breaks(rest)
        fit = [i for i in bs if i <= room]
        if fit:
            cut = fit[-1]
        else:
            m = maxc - len(indent) - 1
            if m > 1 and _plain_prefix(rest[:m]) and rest[m - 1] != "\\" and not rest[:m].endswith(" "):
                out.append(indent + rest[:m] + "\\")
                rest, indent = rest[m:], ""
                continue
            if not bs:
                break
            cut = bs[0]                             # a word that can't be split: keep it whole, go on after it
        out.append(indent + rest[:cut] + " \\")
        rest, indent = rest[cut + 1:].lstrip(" "), "  "
    out.append(indent + rest)
    return out


def code_lines(lines: list[str], width: float) -> list[tuple[str, float]]:
    """(text, font size) for each printed line of a command box."""
    maxc = int(width / text_w("M", MONO, CODE_PT))
    out: list[tuple[str, float]] = []
    heredoc = ""
    for ln in lines:
        if heredoc:
            out.append((ln, _fit(ln, width)))
            if ln.strip() == heredoc:
                heredoc = ""
            continue
        if "<<'" in ln:
            heredoc = ln.split("<<'", 1)[1].split("'", 1)[0]
        parts = shell_lines(ln, maxc) if not heredoc else [ln]
        out += [(p, _fit(p, width)) for p in parts]
    return out


def _fit(s: str, width: float) -> float:
    w = text_w(s, MONO, CODE_PT)
    return CODE_PT if w <= width else max(4.5, CODE_PT * width / w)


# ---------------------------------------------------------------- pages

class Doc:
    def __init__(self, title: str, foot: str):
        self.buf = io.BytesIO()
        self.pdf = PdfPages(self.buf, metadata={"Title": title, "Creator": "VAST Test Bench"})
        self.foot = foot
        self.n = 0
        self.fig: Figure | None = None
        self.y = TOP
        self.new_page()

    def new_page(self) -> None:
        if self.fig is not None:
            self._finish()
        self.fig = Figure(figsize=(PAGE_W / 72, PAGE_H / 72), dpi=72)
        self.n += 1
        self.y = TOP

    def _finish(self) -> None:
        self.text(MARGIN, PAGE_H - MARGIN + 6, self.foot, SANS, 7.5, MUTED)
        self.text(PAGE_W - MARGIN, PAGE_H - MARGIN + 6, f"Page {self.n}", SANS, 7.5, MUTED, ha="right")
        self.pdf.savefig(self.fig)

    def close(self) -> bytes:
        self._finish()
        self.pdf.close()
        return self.buf.getvalue()

    # y grows downwards in our coordinates; matplotlib's grow upwards
    def text(self, x, y, s, prop, size, color=NAVY, ha="left"):
        # parse_math=False: "$" in commands is text, never math
        self.fig.text(x / PAGE_W, 1 - y / PAGE_H, s, fontproperties=prop, fontsize=size, color=color, ha=ha, va="baseline",
                      parse_math=False, usetex=False)

    def rect(self, x, y, w, h, face, edge=None, lw=0.5):
        self.fig.patches.append(Rectangle((x / PAGE_W, 1 - (y + h) / PAGE_H), w / PAGE_W, h / PAGE_H,
                                          transform=self.fig.transFigure, facecolor=face,
                                          edgecolor=edge or face, linewidth=lw))

    def room(self, h: float) -> bool:
        return self.y + h <= BOTTOM

    def need(self, h: float) -> None:
        if not self.room(h) and self.y > TOP:
            self.new_page()


def _runs_h(lines, size) -> float:
    return len(lines) * size * 1.35


def render(md: str, foot: str = "") -> bytes:
    # TrueType fonts in the file (not Type 3), so viewers copy the text exactly
    with matplotlib.rc_context({"pdf.fonttype": 42, "pdf.compression": 6}):
        return _render(md, foot)


def _render(md: str, foot: str = "") -> bytes:
    blocks = rbm.blocks(md)
    title = rbm.plain(next((b[1] for b in blocks if b[0] == "h1"), "Runbook"))
    d = Doc(title, foot or title)
    for i, b in enumerate(blocks):
        nxt = blocks[i + 1] if i + 1 < len(blocks) else None
        keep = _first_h(nxt) if nxt else 0.0
        if b[0] in ("h2", "h3") and nxt and nxt[0] == "p" and nxt[1].rstrip().endswith(":") and i + 2 < len(blocks):
            keep += _first_h(blocks[i + 2])      # a step's title, its "Run on ...:" line and the box under it
        kind = b[0]
        if kind in ("h1", "h2", "h3"):
            size = {"h1": 16, "h2": 12.5, "h3": 10.2}[kind]
            color = TEAL if kind == "h2" else NAVY
            lines = wrap_words(rbm.plain(b[1]), BOLD, size, WIDTH)
            h = len(lines) * size * 1.3 + (10 if kind != "h3" else 6)
            if kind == "h2" and d.y > TOP + 1:
                d.need(h + keep + 60)          # a goal starts with its title and first lines together
            else:
                d.need(h + keep)
            d.y += 6 if kind != "h1" else 0
            for ln in lines:
                d.y += size * 1.15
                d.text(MARGIN, d.y, ln, BOLD, size, color)
            d.y += size * 0.35 + 3
        elif kind in ("p", "quote"):
            size = BODY_PT if kind == "p" else BODY_PT - 0.6
            indent = 10.0 if kind == "quote" else 0.0
            lines = wrap_runs(rbm.spans(b[1]), size, WIDTH - indent)
            h = _runs_h(lines, size) + 5
            d.need(h + (keep if b[1].rstrip().endswith(":") else 0))
            top = d.y
            _draw_runs(d, lines, MARGIN + indent, size, MUTED if kind == "quote" else NAVY)
            if kind == "quote":
                d.rect(MARGIN, top + 2, 2.2, d.y - top, TEAL)
            d.y += 5
        elif kind == "bullets":
            for item in b[1]:
                lines = wrap_runs(rbm.spans(item), BODY_PT, WIDTH - 12)
                d.need(_runs_h(lines, BODY_PT) + 2)
                d.text(MARGIN + 2, d.y + BODY_PT * 1.1, "•", SANS, BODY_PT)
                _draw_runs(d, lines, MARGIN + 12, BODY_PT, NAVY)
                d.y += 2
            d.y += 3
        elif kind == "code":
            # a short box starts where its table's header and first row fit too
            h = len(code_lines(b[1], WIDTH - 12)) * CODE_PT * 1.42 + 12
            if h + keep <= BOTTOM - TOP:
                d.need(h + keep)
            _code(d, b[1])
        elif kind == "table":
            _table(d, b[1], b[2])
    return d.close()


def _first_h(b) -> float:
    """Height to keep with a heading or an introducing line: the start of what follows."""
    if b is None:
        return 0.0
    if b[0] == "code":         # the box and the start of the table under it
        return min(170.0, 14 + len(code_lines(b[1], WIDTH - 12)) * CODE_PT * 1.42 + 48)
    if b[0] == "table":
        return 40.0
    return 24.0


def _draw_runs(d: Doc, lines, x0: float, size: float, color: str) -> None:
    for runs in lines:
        d.y += size * 1.35
        x = x0
        for t, k in runs:
            d.text(x, d.y - size * 0.25, t, _prop(k), size if k != "code" else size - 0.6, color)
            x += text_w(t, _prop(k), size if k != "code" else size - 0.6)


def _code(d: Doc, lines: list[str]) -> None:
    pad = 6.0
    printed = code_lines(lines, WIDTH - 2 * pad)
    lh = CODE_PT * 1.42
    i = 0
    while i < len(printed):
        avail = (BOTTOM - d.y - 2 * pad) // lh
        if avail < 2 and d.y > TOP:
            d.new_page()
            continue
        part = printed[i:i + int(max(1, avail))]
        # keep a short box whole on the next page rather than splitting it
        if len(part) < len(printed) - i and len(printed) - i <= (BOTTOM - TOP - 2 * pad) // lh and d.y > TOP:
            d.new_page()
            continue
        h = len(part) * lh + 2 * pad
        d.rect(MARGIN, d.y, WIDTH, h, CODE_BG, LINE)
        y = d.y + pad
        for s, size in part:
            y += lh
            d.text(MARGIN + pad, y - lh * 0.28, s, MONO, size, NAVY)
        d.y += h + 7
        i += len(part)
        if i < len(printed):
            d.new_page()


def _cell_lines(text: str, col: int, width: float) -> tuple[list[str], Any, float]:
    prop, size = (MONO, CELL_PT - 0.4) if col in (0, 1) else (SANS, CELL_PT)
    return wrap_words(text, prop, size, width), prop, size


def _table(d: Doc, head: list[str], rows: list[list[str]]) -> None:
    n = len(head)
    rel = TABLE_W if n == 3 else tuple([1.0] * n)
    tot = sum(rel)
    widths = [WIDTH * r / tot for r in rel]
    pad = 3.0

    def layout(row, header=False):
        cells = []
        for j, v in enumerate(row):
            if header:
                lines, prop, size = wrap_words(v, BOLD, CELL_PT, widths[j] - 2 * pad), BOLD, CELL_PT
            elif n == 3:
                lines, prop, size = _cell_lines(v, j, widths[j] - 2 * pad)
            else:
                lines, prop, size = wrap_words(v, SANS, CELL_PT, widths[j] - 2 * pad), SANS, CELL_PT
            cells.append((lines, prop, size))
        h = max(len(c[0]) for c in cells) * CELL_PT * 1.32 + 2 * pad
        return cells, h

    hcells, hh = layout(head, True)

    def draw(cells, h, fill):
        x = MARGIN
        for j, (lines, prop, size) in enumerate(cells):
            d.rect(x, d.y, widths[j], h, fill, LINE)
            y = d.y + pad
            for ln in lines:
                y += CELL_PT * 1.32
                d.text(x + pad, y - CELL_PT * 0.3, ln, prop, size, NAVY)
            x += widths[j]
        d.y += h

    body = [layout(r) for r in rows]
    first = body[0][1] if body else 0
    d.need(hh + first)
    draw(hcells, hh, HEAD_BG)
    for k, (cells, h) in enumerate(body):
        if not d.room(h):
            d.new_page()
            draw(hcells, hh, HEAD_BG)        # the header row again on the new page
        draw(cells, h, "white" if k % 2 == 0 else "#F7F9FB")
    d.y += 8
