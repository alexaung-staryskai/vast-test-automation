"""The runbook in the Word and PowerPoint reports (2.1.21).

Both take the exported runbook's own Markdown (runbook.render) and lay out its blocks, so a report never says
something the exported runbook does not. Word gets it whole as the last chapter; PowerPoint gets one slide per goal
(more when a goal does not fit), with long commands and tables split across slides rather than shrunk.
"""
from __future__ import annotations

import math
from typing import Any

from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor
from pptx.util import Inches, Pt as PPt

from . import runbook as rbm

TABLE_W = (2.2, 2.4, 7.0)          # Parameter | Value | What it does (relative widths)


# ---------------------------------------------------------------- Word

def _runs(para, text: str, size: float | None = None) -> None:
    for t, kind in rbm.spans(text):
        r = para.add_run(t)
        if kind == "b":
            r.bold = True
        elif kind == "code":
            r.font.name = "Courier New"
            r._element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), "Courier New")
        if size:
            r.font.size = Pt(size)


def to_docx(w: Any, md: str) -> None:
    """w: word_report.Writer. The runbook as a chapter: its title as Heading 1, each goal Heading 2, steps Heading 3."""
    for b in rbm.blocks(md):
        kind = b[0]
        if kind in ("h1", "h2", "h3"):
            p = w.h(rbm.plain(b[1]), {"h1": 1, "h2": 2, "h3": 3}[kind])
            p.paragraph_format.keep_with_next = True
        elif kind == "p":
            para = w.d.add_paragraph()
            _runs(para, b[1], 10)
            if b[1].endswith(":"):          # a line that introduces the box under it stays with it
                para.paragraph_format.keep_with_next = True
        elif kind == "quote":
            para = w.d.add_paragraph()
            _runs(para, b[1], 9.5)
            para.paragraph_format.left_indent = Pt(14)
            for r in para.runs:
                r.italic = True
        elif kind == "bullets":
            for item in b[1]:
                style = w.st("List Bullet", "List Paragraph")
                para = w.d.add_paragraph(style=style) if style else w.d.add_paragraph()
                if not style or style == "List Paragraph":
                    para.add_run("• ")
                _runs(para, item, 10)
        elif kind == "code":
            w.code(b[1])
            _keep_box(w.d.tables[-1])
        elif kind == "table":
            head, rows = b[1], b[2]
            widths = list(TABLE_W) if len(head) == 3 else None
            t = w.table(head, rows, widths=widths, num_from=len(head), size=8)
            _fix_table(t, w, widths)


def _keep_box(t: Any) -> None:
    """A command box never splits across two pages."""
    from docx.oxml import OxmlElement
    for row in t.rows:
        cs = OxmlElement("w:cantSplit"); cs.set(qn("w:val"), "true"); row._tr.get_or_add_trPr().append(cs)


def _fix_table(t: Any, w: Any, widths: list | None) -> None:
    """Fixed column widths (some viewers ignore cell widths alone), the header row repeated on each page, and short
    tables kept on one page with the line above them."""
    from docx.oxml import OxmlElement
    from docx.shared import Emu
    if widths:
        t.autofit = False
        tot = sum(widths)
        for i, x in enumerate(widths):
            t.columns[i].width = Emu(int(w.width * x / tot))
    hdr = t.rows[0]._tr.get_or_add_trPr()
    el = OxmlElement("w:tblHeader"); el.set(qn("w:val"), "true"); hdr.append(el)
    n = len(t.rows)
    for k, row in enumerate(t.rows):
        tr = row._tr.get_or_add_trPr()
        cs = OxmlElement("w:cantSplit"); cs.set(qn("w:val"), "true"); tr.append(cs)
        if n <= 14 and k < n - 1:
            for c in row.cells:
                for para in c.paragraphs:
                    para.paragraph_format.keep_with_next = True


# ---------------------------------------------------------------- PowerPoint

CODE_CHARS = 120        # characters per line of a 9 pt code box across the slide
CODE_LINE = 0.165       # inches per code line
TEXT_CHARS = 150        # characters per line of 11 pt text across the slide
TEXT_LINE = 0.21
CELL_LINE = 0.165       # inches per text line in a 9 pt table cell


def _code_h(lines: list[str]) -> float:
    return 0.2 + CODE_LINE * sum(max(1, math.ceil(len(x) / CODE_CHARS)) for x in lines)


def _text_h(text: str, chars: int = TEXT_CHARS, line: float = TEXT_LINE) -> float:
    return line * max(1, math.ceil(len(rbm.plain(text)) / chars)) + 0.06


def _row_h(row: list[str], width_in: float, widths: tuple) -> float:
    tot = sum(widths)
    lines = 1
    for v, wd in zip(row, widths):
        cap = max(8, int(width_in * wd / tot / 0.068))       # about 0.068 in per character at 9 pt
        lines = max(lines, sum(max(1, math.ceil(len(part) / cap)) for part in str(v).split("\n")))
    return 0.1 + CELL_LINE * lines


def to_pptx(deck: Any, md: str, text_fn, table_fn) -> int:
    """deck: perf_report.Deck; text_fn / table_fn: perf_report._text / _table. Returns the number of slides added."""
    L, T, R, B = deck.LEFT, deck.TOP, deck.RIGHT, deck.BOTTOM
    W = R - L
    w_in = W / 914400
    bottom_in = B / 914400
    added = 0
    blocks = rbm.blocks(md)
    title = rbm.plain(next((b[1] for b in blocks if b[0] == "h1"), "Runbook"))

    state: dict[str, Any] = {"slide": None, "y": 0.0, "head": "", "sub": ""}

    def new_slide(head: str, sub: str, cont: bool = False) -> None:
        nonlocal added
        s = deck.content(head + (" (continued)" if cont else ""), sub)
        state.update(slide=s, y=T / 914400, head=head, sub=sub)
        added += 1

    def room(h: float) -> bool:
        return state["y"] + h <= bottom_in

    def ensure(h: float) -> None:
        if state["slide"] is None or not room(h):
            new_slide(state["head"] or title, state["sub"], cont=state["slide"] is not None)

    def put_text(text: str, size: int = 11, bold: bool = False, keep: float = 0.0) -> None:
        """keep: room to leave for what follows (a step's title or a line ending in ":" stays with its box)."""
        chars = int(TEXT_CHARS * 11 / size)
        h = _text_h(text, chars, TEXT_LINE * size / 11)
        ensure(h + keep)
        runs = [(t, {"bold": bold or k == "b", "size": size, **({"font": "Courier New"} if k == "code" else {})})
                for t, k in rbm.spans(text)]
        text_fn(state["slide"], L, Inches(state["y"]), W, Inches(h), [runs], size=size, name="Runbook text")
        state["y"] += h + 0.04

    def put_code(lines: list[str]) -> None:
        if state["slide"] is None:
            new_slide(state["head"] or title, state["sub"])
        chunk: list[str] = []
        for ln in lines:
            if chunk and not room(_code_h(chunk + [ln])):
                _code_now(chunk)
                chunk = []
                new_slide(state["head"], state["sub"], cont=True)
            elif not chunk and not room(_code_h([ln])):
                new_slide(state["head"], state["sub"], cont=True)
            chunk.append(ln)
        if chunk:
            _code_now(chunk)

    def _code_now(chunk: list[str]) -> None:
        h = _code_h(chunk)
        deck.code(state["slide"], chunk, L, Inches(state["y"]), W, Inches(h), size=9)
        state["y"] += h + 0.1

    def put_table(head: list[str], rows: list[list[str]]) -> None:
        widths = TABLE_W if len(head) == 3 else tuple([1.0] * len(head))
        hh = _row_h(head, w_in, widths)
        i = 0
        while i < len(rows):
            ensure(hh + _row_h(rows[i], w_in, widths))
            part, h = [], hh
            while i < len(rows) and room(h + _row_h(rows[i], w_in, widths)):
                h += _row_h(rows[i], w_in, widths)
                part.append(rows[i])
                i += 1
            if not part:               # one row taller than a slide: give it a slide of its own
                part, i = [rows[i]], i + 1
            tbl = table_fn(state["slide"], L, Inches(state["y"]), W, head, part, list(widths), num_from=len(head),
                           size=9, row_h=0.2, name="Runbook table")
            # row heights from the estimate, so the table on the slide is as tall as the space it was given
            tbl.rows[0].height = Inches(hh)
            for k, r in enumerate(part, start=1):
                tbl.rows[k].height = Inches(_row_h(r, w_in, widths))
            state["y"] += h + 0.12
            if i < len(rows):
                new_slide(state["head"], state["sub"], cont=True)

    for b in blocks:
        kind = b[0]
        if kind == "h1":
            continue
        if kind == "h2":
            new_slide(f"Runbook · {rbm.plain(b[1]).split(': ')[0]}", rbm.plain(b[1]).split(": ", 1)[-1])
            continue
        if state["slide"] is None:
            new_slide(title, "What to run to repeat the best figures by hand")
        if kind == "h3":
            put_text(rbm.plain(b[1]), size=12, bold=True, keep=0.7)
        elif kind == "p":
            put_text(b[1], size=11, keep=0.6 if b[1].rstrip().endswith(":") else 0.0)
        elif kind == "quote":
            put_text(b[1], size=10)
        elif kind == "bullets":
            for item in b[1]:
                put_text("• " + item, size=11)
        elif kind == "code":
            put_code(b[1])
        elif kind == "table":
            put_table(b[1], b[2])
    return added
