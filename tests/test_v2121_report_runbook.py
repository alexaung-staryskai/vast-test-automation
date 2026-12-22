"""2.1.21: the runbook in the PowerPoint and Word reports, from the exported runbook's own text."""
from __future__ import annotations

import re

import docx

from app import perf_report as pr
from app import runbook as rbm
from app import runbook_report as rr
from app import word_report as wr
from tests.test_v2119_runbook import KEPT_R, KEPT_W, recorded_run


def sample(older: bool = False) -> str:
    run = recorded_run()
    if older:
        for g in run["results"]:
            for k in ("mounts", "setup", "dataset_command"):
                g.pop(k, None)
    return rbm.render("Runbook: demo", "demo-site", [(run, g, rbm.facts(run, g, [])) for g in run["results"]], [], "run")


def deck_text(deck) -> str:
    out = []
    for s in deck.prs.slides:
        for sh in s.shapes:
            if sh.has_text_frame:
                out.append(sh.text_frame.text)
            if getattr(sh, "has_table", False) and sh.has_table:
                out += [c.text for row in sh.table.rows for c in row.cells]
    return "\n".join(out)


def test_blocks_round_trip_every_command_and_row():
    md = sample()
    b = rbm.blocks(md)
    code = [ln for x in b if x[0] == "code" for ln in x[1]]
    assert KEPT_W in code and KEPT_R in code
    rows = [r for x in b if x[0] == "table" and x[1][0] == "Parameter" for r in x[2]]
    assert ["-t", "32", next(r[2] for r in rows if r[:2] == ["-t", "32"])] in rows
    assert all(len(r) == 3 for r in rows)


def test_powerpoint_has_every_command_and_nothing_below_the_slide():
    md = sample()
    deck = pr.Deck()
    n = rr.to_pptx(deck, md, pr._text, pr._table)
    assert n >= 4
    txt = deck_text(deck)
    for x in rbm.blocks(md):
        if x[0] == "code":
            for ln in x[1]:
                assert ln in txt, ln
    bottom = deck.BOTTOM
    for s in list(deck.prs.slides)[len(deck.tpl):]:
        for sh in s.shapes:
            if sh.name.startswith("Runbook") or sh.name == "Code":
                assert sh.top + sh.height <= bottom + 1, (sh.name, sh.top + sh.height, bottom)
    titles = [next((ph.text_frame.text for ph in s.placeholders if ph.placeholder_format.idx == 14), "")
              for s in list(deck.prs.slides)[len(deck.tpl):]]
    assert any("NFSv3 read throughput" in t for t in titles) and any("continued" in t for t in titles)


def test_word_has_the_runbook_as_a_chapter_with_its_tables():
    md = sample()
    d = wr.default_template()
    w = wr.Writer(d)
    rr.to_docx(w, md)
    heads = [p.text for p in d.paragraphs if p.style.name.startswith("Heading")]
    assert heads[0] == "Runbook: demo" and any(h.startswith("2. NFSv3 read throughput") for h in heads)
    cells = "\n".join(c.text for t in d.tables for row in t.rows for c in row.cells)
    assert KEPT_R in cells and "--hostsfile" in cells and "What it does" in cells
    # tables keep their header on every page and their rows whole
    t = next(t for t in d.tables if t.rows[0].cells[0].text == "Parameter")
    assert t.rows[0]._tr.trPr.find("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}tblHeader") is not None


def test_older_run_says_not_recorded_in_the_reports():
    md = sample(older=True)
    d = wr.default_template()
    w = wr.Writer(d)
    rr.to_docx(w, md)
    text = "\n".join(p.text for p in d.paragraphs)
    assert "not recorded" in text
    deck = pr.Deck()
    rr.to_pptx(deck, md, pr._text, pr._table)
    assert "not recorded" in deck_text(deck)


def test_spans_split_bold_and_code():
    assert rbm.spans("Run on **a** with `x|y` now") == [("Run on ", ""), ("a", "b"), (" with ", ""), ("x|y", "code"), (" now", "")]
    assert rbm.plain("`a\\|b` **c**") == "a|b c"
    assert not re.search(r"\\\|", rbm.plain("x\\|y"))
