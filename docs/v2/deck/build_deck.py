#!/usr/bin/env python3
"""Build the VAST Test Bench v2 tester deck from slides.<lang>.json.

Translators only edit JSON: copy slides.en.json to slides.<lang>.json (for example slides.zh-CN.json) and translate
the text values. This script then writes one deck per language:

    docs/v2/deck/VAST Test Bench v2 - Tester Manual (<lang>).pptx

Usage:
    python docs/v2/deck/build_deck.py                 # every slides.*.json in this folder
    python docs/v2/deck/build_deck.py --lang en th    # only these languages
    python docs/v2/deck/build_deck.py --fonts noto    # Noto fonts instead of the Office system fonts
    python docs/v2/deck/build_deck.py --version 2.0.0 # override the version (default: the VERSION file)
    python docs/v2/deck/build_deck.py --no-autofit    # for checking: no shrink-on-overflow backstop

Text that a translation leaves out falls back to English. Text boxes are sized from an estimate of the text width
(CJK, Thai and Latin are measured differently) and step the font down to a floor; a box that still does not fit is
reported. Needs python-pptx.
"""
from __future__ import annotations

import argparse
import copy
import json
import re
import sys
import unicodedata
from pathlib import Path

from lxml import etree
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.dml import MSO_LINE
from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Emu, Inches, Pt

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]

# ---------------------------------------------------------------- design tokens (v2 dark look)
BG = "0D1117"        # page
TILE = "151B24"      # cards
TILE2 = "1C2430"     # inner panels
LINE = "2A3442"      # borders
TEXT = "E6EDF3"      # main text
MUTED = "9AA4B2"     # secondary text
ORANGE = "FB923C"    # accent (numbers, primary buttons)
ORANGE_DARK = "1A0E04"
CYAN = "38BDF8"      # second accent
GREEN = "4ADE80"
AMBER = "FBBF24"
RED = "F87171"
TONES = {"ok": GREEN, "warn": AMBER, "bad": RED, "accent": ORANGE}

W, H = 13.333, 7.5   # 16:9, inches
MX = 0.6             # side margin

# ---------------------------------------------------------------- fonts per language
# latin = Latin letters (also Vietnamese and Bahasa Indonesia), ea = Chinese / Japanese / Korean, cs = Thai.
FONTS_OFFICE = {
    "en": {"latin": "Arial"},
    "id": {"latin": "Arial"},
    "vi": {"latin": "Arial"},
    "zh-CN": {"latin": "Arial", "ea": "Microsoft YaHei"},
    "zh-TW": {"latin": "Arial", "ea": "Microsoft JhengHei"},
    "ja": {"latin": "Arial", "ea": "Yu Gothic"},
    "ko": {"latin": "Arial", "ea": "Malgun Gothic"},
    "th": {"latin": "Arial", "cs": "Leelawadee UI"},
}
FONTS_NOTO = {
    "en": {"latin": "Noto Sans"},
    "id": {"latin": "Noto Sans"},
    "vi": {"latin": "Noto Sans"},
    "zh-CN": {"latin": "Noto Sans", "ea": "Noto Sans SC"},
    "zh-TW": {"latin": "Noto Sans", "ea": "Noto Sans TC"},
    "ja": {"latin": "Noto Sans", "ea": "Noto Sans JP"},
    "ko": {"latin": "Noto Sans", "ea": "Noto Sans KR"},
    "th": {"latin": "Noto Sans", "cs": "Noto Sans Thai"},
}
LANG_TAGS = {"en": "en-US", "id": "id-ID", "vi": "vi-VN", "zh-CN": "zh-CN", "zh-TW": "zh-TW", "ja": "ja-JP",
             "ko": "ko-KR", "th": "th-TH"}
MONO = "Courier New"


# ---------------------------------------------------------------- text width estimate
def _is_wide(ch: str) -> bool:
    o = ord(ch)
    return (0x1100 <= o <= 0x11FF or 0x2E80 <= o <= 0x9FFF or 0xAC00 <= o <= 0xD7AF or 0xF900 <= o <= 0xFAFF
            or 0xFF00 <= o <= 0xFF60 or 0x3000 <= o <= 0x30FF)


def char_em(ch: str, mono: bool = False) -> float:
    if mono:
        return 1.2 if _is_wide(ch) else 0.6
    if _is_wide(ch):
        return 1.0
    o = ord(ch)
    if 0x0E00 <= o <= 0x0E7F:  # Thai: marks above / below take no width
        return 0.0 if unicodedata.combining(ch) or o in (0x0E31, *range(0x0E34, 0x0E3B), *range(0x0E47, 0x0E4F)) else 0.6
    if unicodedata.combining(ch):
        return 0.0
    if ch == " ":
        return 0.28
    if ch in "il.,:;'|!()[]·":
        return 0.3
    if ch in "mwMW@%":
        return 0.85
    if ch.isupper():
        return 0.68
    if ch.isdigit():
        return 0.56
    return 0.53


def _tokens(text: str):
    """Words with their trailing space; wide and Thai characters break anywhere."""
    out, cur = [], ""
    for ch in text:
        if _is_wide(ch) or 0x0E00 <= ord(ch) <= 0x0E7F:
            if cur:
                out.append(cur)
                cur = ""
            out.append(ch)
        elif ch == " ":
            out.append(cur + " ")
            cur = ""
        else:
            cur += ch
    if cur:
        out.append(cur)
    return out


def lines_needed(text: str, width_in: float, size_pt: float, bold=False, mono=False) -> int:
    em = size_pt / 72.0 * (1.06 if bold else 1.0)
    maxw = width_in
    n = 0
    for para in str(text).split("\n"):
        n += 1
        x = 0.0
        for tok in _tokens(para):
            w = sum(char_em(c, mono) for c in tok) * em
            if x + w > maxw and x > 0:
                n += 1
                x = w if w <= maxw else w % maxw
                n += int(w // maxw) if w > maxw else 0
            else:
                x += w
    return n


def line_height(size_pt: float, lang: str) -> float:
    k = 1.42 if lang == "th" else 1.3 if lang in ("zh-CN", "zh-TW", "ja", "ko") else 1.2
    return size_pt / 72.0 * k


# ---------------------------------------------------------------- builder
class Deck:
    def __init__(self, lang: str, fonts: dict, autofit: bool):
        self.lang = lang
        self.fonts = fonts
        self.autofit = autofit
        self.prs = Presentation()
        self.prs.slide_width = Inches(W)
        self.prs.slide_height = Inches(H)
        self.blank = self.prs.slide_layouts[6]
        self.warnings: list[str] = []
        self.slide_no = 0
        self.cur_id = ""

    # ---------- low level
    @staticmethod
    def _rgb(hexs: str) -> RGBColor:
        return RGBColor.from_string(hexs)

    def _font(self, run, size, color, bold=False, mono=False, italic=False):
        f = run.font
        f.size = Pt(size)
        f.bold = bold
        f.italic = italic
        f.color.rgb = self._rgb(color)
        rpr = run._r.get_or_add_rPr()
        rpr.set("lang", LANG_TAGS.get(self.lang, self.lang))
        for tag in ("a:latin", "a:ea", "a:cs"):
            el = rpr.find(qn(tag))
            if el is not None:
                rpr.remove(el)
        latin = MONO if mono else self.fonts.get("latin", "Arial")
        # schema order inside rPr: ln, fill, effect, highlight, uLnTx, uLn, uFillTx, uFill, latin, ea, cs, sym, ...
        els = [("a:latin", latin)]
        if self.fonts.get("ea"):
            els.append(("a:ea", self.fonts["ea"]))
        if self.fonts.get("cs"):
            els.append(("a:cs", self.fonts["cs"]))
        anchor = None
        for t in ("a:sym", "a:hlinkClick", "a:hlinkMouseOver", "a:rtl", "a:extLst"):
            anchor = rpr.find(qn(t))
            if anchor is not None:
                break
        for tag, face in els:
            el = etree.SubElement(rpr, qn(tag))
            el.set("typeface", face)
            if anchor is not None:
                anchor.addprevious(el)

    @staticmethod
    def _nostyle(shape):
        st = shape._element.find(qn("p:style"))
        if st is not None:
            shape._element.remove(st)

    def rect(self, slide, x, y, w, h, fill=TILE, line=None, radius=0.08, name=None, shape=None, line_w=1.0):
        shp = slide.shapes.add_shape(shape or (MSO_SHAPE.ROUNDED_RECTANGLE if radius else MSO_SHAPE.RECTANGLE),
                                     Inches(x), Inches(y), Inches(w), Inches(h))
        self._nostyle(shp)
        if radius and (shape is None or shape == MSO_SHAPE.ROUNDED_RECTANGLE):
            shp.adjustments[0] = min(0.5, radius / max(0.01, min(w, h)))
        if fill:
            shp.fill.solid()
            shp.fill.fore_color.rgb = self._rgb(fill)
        else:
            shp.fill.background()
        if line:
            shp.line.color.rgb = self._rgb(line)
            shp.line.width = Pt(line_w)
        else:
            shp.line.fill.background()
        if name:
            shp.name = name
        return shp

    def circle(self, slide, cx, cy, d, fill, text="", color=ORANGE_DARK, size=14, name=None):
        shp = self.rect(slide, cx - d / 2, cy - d / 2, d, d, fill=fill, radius=0, shape=MSO_SHAPE.OVAL, name=name)
        if text:
            tf = shp.text_frame
            tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
            tf.vertical_anchor = MSO_ANCHOR.MIDDLE
            p = tf.paragraphs[0]
            p.alignment = PP_ALIGN.CENTER
            r = p.add_run()
            r.text = str(text)
            self._font(r, size, color, bold=True)
        return shp

    def text(self, slide, x, y, w, h, paras, size=16, color=TEXT, bold=False, min_size=None, align=PP_ALIGN.LEFT,
             anchor=MSO_ANCHOR.TOP, mono=False, space_after=0.0, bullet=None, name=None, italic=False):
        """paras: str | list of (str | list of (text, opts)). Steps the font down until the estimate fits."""
        if isinstance(paras, str):
            paras = [paras]
        min_size = min_size or max(10, size - 6)
        margin = 0.04
        inner_w = w - 2 * margin - (0.22 if bullet else 0)
        plain = ["".join(seg[0] for seg in p) if isinstance(p, list) else str(p) for p in paras]
        s = size
        while True:
            need = sum(lines_needed(t, inner_w, s, bold, mono) for t in plain) * line_height(s, self.lang)
            need += space_after / 72.0 * s * max(0, len(plain) - 1) + 2 * 0.03
            if need <= h or s <= min_size:
                break
            s -= 1
        if need > h + 0.02:
            self.warnings.append(f"slide {self.slide_no} ({self.cur_id}): text may overflow ({plain[0][:40]!r}…)")
        tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
        if name:
            tb.name = name
        tf = tb.text_frame
        tf.word_wrap = True
        tf.margin_left = tf.margin_right = Inches(margin)
        tf.margin_top = tf.margin_bottom = Inches(0.03)
        tf.vertical_anchor = anchor
        tf.auto_size = MSO_AUTO_SIZE.TEXT_TO_FIT_SHAPE if self.autofit else MSO_AUTO_SIZE.NONE
        for i, p_in in enumerate(paras):
            p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            p.alignment = align
            p.line_spacing = 1.08 if self.lang != "th" else 1.18
            if space_after and i < len(paras) - 1:
                p.space_after = Pt(space_after * s / 16)
            if bullet:
                self._bullet(p, bullet)
            segs = p_in if isinstance(p_in, list) else [(str(p_in), {})]
            for seg_text, opts in segs:
                r = p.add_run()
                r.text = seg_text
                self._font(r, s, opts.get("color", color), opts.get("bold", bold), opts.get("mono", mono), italic)
        return tb

    def fit(self, texts, w, h, size, min_size, bold=False, mono=False):
        """One font size for a group of boxes of the same size, so parallel items look the same."""
        inner_w = w - 0.08
        s_ = size
        while s_ > min_size:
            if all(lines_needed(t, inner_w, s_, bold, mono) * line_height(s_, self.lang) + 0.06 <= h for t in texts):
                break
            s_ -= 1
        return s_

    def _bullet(self, p, color):
        ppr = p._p.get_or_add_pPr()
        ppr.set("marL", str(int(Inches(0.22))))
        ppr.set("indent", str(-int(Inches(0.22))))
        for tag in ("a:buClr", "a:buFont", "a:buChar", "a:buNone"):
            el = ppr.find(qn(tag))
            if el is not None:
                ppr.remove(el)
        buclr = etree.SubElement(ppr, qn("a:buClr"))
        etree.SubElement(buclr, qn("a:srgbClr")).set("val", color)
        etree.SubElement(ppr, qn("a:buFont")).set("typeface", "Arial")
        etree.SubElement(ppr, qn("a:buChar")).set("char", "•")

    def new_slide(self, sd: dict, meta: dict):
        self.slide_no += 1
        self.cur_id = sd.get("id", "")
        s = self.prs.slides.add_slide(self.blank)
        s.background.fill.solid()
        s.background.fill.fore_color.rgb = self._rgb(BG)
        if sd.get("notes"):
            s.notes_slide.notes_text_frame.text = sd["notes"]
        return s

    def frame(self, slide, sd, meta, subtitle=True):
        """Section tag, title, optional subtitle, footer and page number. Returns the y where content starts."""
        if sd.get("section"):
            self.text(slide, MX, 0.38, 8, 0.32, sd["section"].upper(), size=12, color=ORANGE, bold=True, min_size=10,
                      name="Section")
        self.text(slide, MX, 0.68, W - 2 * MX, 0.72, sd.get("title", ""), size=32, bold=True, min_size=22,
                  name="Title", anchor=MSO_ANCHOR.MIDDLE)
        y = 1.5
        if subtitle and sd.get("subtitle"):
            self.text(slide, MX, 1.42, W - 2 * MX, 0.42, sd["subtitle"], size=17, color=MUTED, min_size=13,
                      name="Subtitle")
            y = 2.0
        self.text(slide, MX, 7.0, 7, 0.3, meta.get("footer", ""), size=10, color=MUTED, min_size=8, name="Footer")
        self.text(slide, W - MX - 1, 7.0, 1, 0.3, str(self.slide_no), size=10, color=MUTED, align=PP_ALIGN.RIGHT,
                  min_size=8, name="Page")
        return y

    def brand(self, slide, x, y, d):
        self.rect(slide, x, y, d, d, fill=ORANGE, radius=d * 0.27, name="Brand mark")
        k = d / 26.0
        pts = [(7, 17), (11, 9), (15, 15), (19, 11)]
        fb = slide.shapes.build_freeform(Inches(x + pts[0][0] * k), Inches(y + pts[0][1] * k))
        fb.add_line_segments([(Inches(x + px * k), Inches(y + py * k)) for px, py in pts[1:]], close=False)
        shp = fb.convert_to_shape()
        self._nostyle(shp)
        shp.fill.background()
        shp.line.color.rgb = self._rgb(ORANGE_DARK)
        shp.line.width = Pt(2.2 * k * 72 / 1.6)
        shp.name = "Brand line"

    def chip(self, slide, x, y, text, primary=False, h=0.4, size=12, max_w=4.2):
        w = min(max_w, sum(char_em(c) for c in text) * size / 72 * 1.08 + 0.36)
        shp = self.rect(slide, x, y, w, h, fill=ORANGE if primary else TILE2, line=None if primary else LINE,
                        radius=0.08, name="Button")
        self.text(slide, x + 0.08, y, w - 0.16, h, text, size=size, color=ORANGE_DARK if primary else TEXT,
                  bold=primary, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE, min_size=9)
        return w

    def chips(self, slide, x, y, w, buttons, size=12, h=0.4):
        cx, cy = x, y
        for b in buttons:
            bw = min(w, sum(char_em(c) for c in b["text"]) * size / 72 * 1.08 + 0.36)
            if cx + bw > x + w and cx > x:
                cx, cy = x, cy + h + 0.12
            self.chip(slide, cx, cy, b["text"], b.get("primary", False), h=h, size=size, max_w=w)
            cx += bw + 0.12
        return cy + h

    # ---------- layouts
    def l_title(self, s, sd, meta, version):
        self.brand(s, MX, 0.9, 0.9)
        self.text(s, MX, 2.15, 7.4, 1.2, sd["title"], size=50, bold=True, min_size=34, name="Title",
                  anchor=MSO_ANCHOR.BOTTOM)
        self.text(s, MX, 3.4, 7.4, 0.6, sd.get("subtitle", ""), size=28, color=ORANGE, bold=True, min_size=20,
                  name="Subtitle")
        self.text(s, MX, 4.15, 7.0, 0.9, sd.get("tagline", ""), size=18, color=MUTED, min_size=14, name="Tagline")
        label = meta.get("version_label", "Version {version}").replace("{version}", version)
        self.chip(s, MX, 5.35, label, primary=False, h=0.42, size=13)
        # stage preview on the right
        x0, y0, cw, ch = 8.55, 1.25, 4.15, 1.05
        for i, st in enumerate(sd.get("stages", [])):
            y = y0 + i * (ch + 0.22)
            self.rect(s, x0, y, cw, ch, fill=TILE, line=LINE, radius=0.12, name=f"Stage {i + 1}")
            self.circle(s, x0 + 0.62, y + ch / 2, 0.58, ORANGE, i + 1, size=18)
            self.text(s, x0 + 1.15, y + 0.1, cw - 1.3, ch - 0.2, st, size=20, bold=True, min_size=14,
                      anchor=MSO_ANCHOR.MIDDLE)
        self.text(s, MX, 7.0, 7, 0.3, meta.get("footer", ""), size=10, color=MUTED, min_size=8, name="Footer")

    def l_stages(self, s, sd, meta, version):
        y = self.frame(s, sd, meta) + 0.25
        cards = sd["cards"]
        gap = 0.42
        cw = (W - 2 * MX - gap * (len(cards) - 1)) / len(cards)
        ch = 6.65 - y
        body_h = ch - 1.7 - 1.45
        st_t = self.fit([c["title"] for c in cards], cw - 0.5, 0.55, 21, 14, bold=True)
        st_b = self.fit([c["text"] for c in cards], cw - 0.5, body_h, 16, 11)
        st_s = self.fit([c.get("screens", "") for c in cards], cw - 0.7, 0.85, 13, 9)
        for i, c in enumerate(cards):
            x = MX + i * (cw + gap)
            self.rect(s, x, y, cw, ch, fill=TILE, line=LINE, radius=0.12, name=f"Stage card {i + 1}")
            self.circle(s, x + 0.55, y + 0.6, 0.62, ORANGE, i + 1, size=20)
            self.text(s, x + 0.25, y + 1.1, cw - 0.5, 0.55, c["title"], size=st_t, bold=True, min_size=st_t)
            self.text(s, x + 0.25, y + 1.7, cw - 0.5, body_h, c["text"], size=st_b, min_size=st_b)
            self.rect(s, x + 0.25, y + ch - 1.2, cw - 0.5, 0.95, fill=TILE2, radius=0.08, name="Screens")
            self.text(s, x + 0.35, y + ch - 1.15, cw - 0.7, 0.85, c.get("screens", ""), size=st_s, color=CYAN,
                      min_size=st_s, anchor=MSO_ANCHOR.MIDDLE)
            if i < len(cards) - 1:
                a = s.shapes.add_shape(MSO_SHAPE.CHEVRON, Inches(x + cw + 0.12), Inches(y + 0.45), Inches(0.18),
                                       Inches(0.3))
                self._nostyle(a)
                a.fill.solid()
                a.fill.fore_color.rgb = self._rgb(MUTED)
                a.line.fill.background()

    def l_compare(self, s, sd, meta, version):
        y = self.frame(s, sd, meta) + 0.2
        cw = (W - 2 * MX - 0.9) / 2
        ch = 5.95 - y
        n_max = max(len(sd["left"]["items"]), len(sd["right"]["items"]), 1)
        fs = self.fit(sd["left"]["items"] + sd["right"]["items"], cw - 1.2, (ch - 1.0) / n_max - 0.05, 18, 12)
        for i, key in enumerate(("left", "right")):
            col = sd[key]
            x = MX + i * (cw + 0.9)
            new = i == 1
            self.rect(s, x, y, cw, ch, fill=TILE, line=ORANGE if new else LINE, radius=0.12, line_w=1.5 if new else 1)
            self.text(s, x + 0.35, y + 0.25, cw - 0.7, 0.55, col["title"], size=22, bold=True,
                      color=ORANGE if new else MUTED, min_size=15)
            n = len(col["items"])
            iy = y + 0.9
            ih = (ch - 1.0) / n_max
            for j, it in enumerate(col["items"]):
                self.circle(s, x + 0.55, iy + j * ih + 0.2, 0.26, CYAN if new else MUTED, "", name="Dot")
                self.text(s, x + 0.9, iy + j * ih, cw - 1.2, ih - 0.05, it, size=fs, min_size=fs,
                          color=TEXT if new else MUTED)
        a = s.shapes.add_shape(MSO_SHAPE.RIGHT_ARROW, Inches(MX + cw + 0.2), Inches(y + ch / 2 - 0.25), Inches(0.5),
                               Inches(0.5))
        self._nostyle(a)
        a.fill.solid()
        a.fill.fore_color.rgb = self._rgb(ORANGE)
        a.line.fill.background()
        if sd.get("footnote"):
            self.text(s, MX, 6.2, W - 2 * MX, 0.6, sd["footnote"], size=14, color=CYAN, min_size=11)

    def l_checklist(self, s, sd, meta, version):
        y = self.frame(s, sd, meta) + 0.25
        items = sd["items"]
        cols = 2
        rows = (len(items) + 1) // 2
        cw = (W - 2 * MX - 0.4) / cols
        rh = min(1.35, (6.7 - y - 0.25 * (rows - 1)) / rows)
        ft = self.fit([it["title"] for it in items], cw - 1.3, 0.48, 19, 12, bold=True)
        fb = self.fit([it.get("text", "") for it in items], cw - 1.3, rh - 0.68, 15, 10)
        for i, it in enumerate(items):
            r, c = divmod(i, cols)
            x = MX + c * (cw + 0.4)
            yy = y + r * (rh + 0.25)
            self.rect(s, x, yy, cw, rh, fill=TILE, line=LINE, radius=0.1, name="Checklist item")
            self.circle(s, x + 0.55, yy + rh / 2, 0.52, CYAN, "✓", color=BG, size=18)
            self.text(s, x + 1.05, yy + 0.12, cw - 1.3, 0.48, it["title"], size=ft, bold=True, min_size=ft)
            self.text(s, x + 1.05, yy + 0.6, cw - 1.3, rh - 0.68, it.get("text", ""), size=fb, color=MUTED,
                      min_size=fb)

    def screen_card(self, s, x, y, w, h, sc, good=None):
        self.rect(s, x, y, w, h, fill=TILE, line=LINE, radius=0.12, name="Screen")
        # window dots
        for k, col in enumerate((RED, AMBER, GREEN)):
            self.circle(s, x + 0.3 + k * 0.22, y + 0.28, 0.12, col, name="Window dot")
        self.text(s, x + 1.0, y + 0.12, w - 1.2, 0.32, sc.get("route", ""), size=11, color=MUTED, mono=True,
                  min_size=8)
        self.text(s, x + 0.3, y + 0.55, w - 0.6, 0.55, sc.get("title", ""), size=20, bold=True, min_size=13)
        cy = y + 1.1
        fields = sc.get("fields") or []
        if fields:
            vw = w - 2.85
            n_items = len(sc.get("items") or [])
            room = (y + h - (1.0 if good else 0.2)) - cy - n_items * 0.54 - (0.62 if sc.get("buttons") else 0)

            def heights(fs):
                out = []
                for lab, val in fields:
                    n = max(lines_needed(val, vw - 0.08, fs), lines_needed(lab, 1.87, fs - 1))
                    out.append(max(0.56, n * line_height(fs, self.lang) + 0.22))
                return out
            fs = 13
            while fs > 10 and sum(heights(fs)) > room:
                fs -= 1
            for (lab, val), fh in zip(fields, heights(fs)):
                self.rect(s, x + 0.3, cy, w - 0.6, fh - 0.08, fill=TILE2, radius=0.06, name="Field")
                self.text(s, x + 0.42, cy + 0.01, 1.95, fh - 0.1, lab, size=fs - 1, color=MUTED, min_size=8,
                          anchor=MSO_ANCHOR.MIDDLE)
                self.text(s, x + 2.4, cy + 0.01, vw, fh - 0.1, val, size=fs, min_size=8,
                          anchor=MSO_ANCHOR.MIDDLE)
                cy += fh
        for it in sc.get("items") or []:
            self.rect(s, x + 0.3, cy, w - 0.6, 0.46, fill=TILE2, radius=0.06, name="Row")
            self.text(s, x + 0.45, cy, w - 0.9, 0.46, it, size=13, min_size=9, anchor=MSO_ANCHOR.MIDDLE)
            cy += 0.54
        bottom = y + h - (1.0 if good else 0.2)
        btns = sc.get("buttons") or []
        if btns:
            rows = 1
            cx = 0
            for b in btns:
                bw = sum(char_em(c) for c in b["text"]) * 12 / 72 * 1.08 + 0.36 + 0.12
                if cx + bw > w - 0.6 and cx > 0:
                    rows += 1
                    cx = 0
                cx += bw
            by = bottom - rows * 0.52
            if cy + 0.1 > by:
                self.warnings.append(f"slide {self.slide_no} ({self.cur_id}): screen card is too full for its buttons")
            self.chips(s, x + 0.3, max(cy + 0.1, by), w - 0.6, btns, size=12)
        if good:
            gy = y + h - 0.9
            self.rect(s, x, gy, w, 0.9, fill=TILE2, radius=0.12, name="Good looks like")
            self.circle(s, x + 0.45, gy + 0.45, 0.42, GREEN, "✓", color=BG, size=15)
            self.text(s, x + 0.85, gy + 0.06, w - 1.05, 0.78, good, size=14, min_size=10, anchor=MSO_ANCHOR.MIDDLE)

    def l_steps(self, s, sd, meta, version):
        y = self.frame(s, sd, meta) + 0.15
        lw = 6.55
        steps = sd["steps"]
        bottom = 6.75
        callout_h = 1.0 if sd.get("callout") else 0
        sh = (bottom - y - callout_h - (0.2 if callout_h else 0)) / len(steps)
        fs = self.fit(steps, lw - 0.8, sh - 0.12, 19, 12)
        for i, st in enumerate(steps):
            yy = y + i * sh
            self.circle(s, MX + 0.3, yy + 0.32, 0.5, ORANGE, i + 1, size=16, name=f"Step {i + 1}")
            self.text(s, MX + 0.75, yy + 0.06, lw - 0.8, sh - 0.12, st, size=fs, min_size=fs)
        if callout_h:
            cy = bottom - callout_h
            self.rect(s, MX, cy, lw, callout_h, fill=TILE, line=CYAN, radius=0.1, name="Callout")
            self.text(s, MX + 0.2, cy + 0.08, lw - 0.4, callout_h - 0.16, sd["callout"], size=14, color=CYAN,
                      min_size=10, anchor=MSO_ANCHOR.MIDDLE)
        sx = MX + lw + 0.45
        self.screen_card(s, sx, y, W - MX - sx, bottom - y, sd.get("screen", {}), sd.get("good"))

    def table(self, s, x, y, w, h_max, header, rows, size=15, min_size=10, col_w=None):
        ncol = len(header)
        col_w = col_w or [w / ncol] * ncol
        pad = 0.12
        sz = size
        while True:
            lh = line_height(sz, self.lang)
            heights = []
            for r_i, row in enumerate([header] + rows):
                n = max(lines_needed(str(c), cw - 2 * pad, sz, bold=(r_i == 0 or j == 0)) for j, (c, cw)
                        in enumerate(zip(row, col_w)))
                heights.append(n * lh + 0.16)
            if sum(heights) <= h_max or sz <= min_size:
                break
            sz -= 1
        if sum(heights) > h_max + 0.02:
            self.warnings.append(f"slide {self.slide_no} ({self.cur_id}): table may overflow")
        gf = s.shapes.add_table(len(rows) + 1, ncol, Inches(x), Inches(y), Inches(w), Inches(sum(heights)))
        gf.name = "Table"
        tbl = gf.table
        tblpr = tbl._tbl.tblPr
        for attr in ("bandRow", "firstRow"):
            tblpr.set(attr, "0")
        sid = tblpr.find(qn("a:tableStyleId"))
        if sid is not None:
            sid.text = "{5940675A-B579-460E-94D1-54222C63F5DA}"  # "No Style, Table Grid"; fills set per cell
        for j, cw in enumerate(col_w):
            tbl.columns[j].width = Inches(cw)
        for i, row in enumerate([header] + rows):
            tbl.rows[i].height = Inches(heights[i])
            for j, val in enumerate(row):
                cell = tbl.cell(i, j)
                cell.fill.solid()
                cell.fill.fore_color.rgb = self._rgb(TILE2 if i == 0 else TILE if i % 2 else BG)
                cell.margin_left = cell.margin_right = Inches(pad)
                cell.margin_top = cell.margin_bottom = Inches(0.06)
                cell.vertical_anchor = MSO_ANCHOR.MIDDLE
                tf = cell.text_frame
                tf.word_wrap = True
                p = tf.paragraphs[0]
                p.text = ""
                r = p.add_run()
                r.text = str(val)
                head = i == 0
                self._font(r, sz, ORANGE if head else (TEXT if j == 0 else TEXT), bold=head or j == 0)
                # thin grid lines
                tcpr = cell._tc.get_or_add_tcPr()
                for edge in ("a:lnL", "a:lnR", "a:lnT", "a:lnB"):
                    ln = etree.SubElement(tcpr, qn(edge))
                    ln.set("w", str(int(Pt(0.75))))
                    sf = etree.SubElement(ln, qn("a:solidFill"))
                    etree.SubElement(sf, qn("a:srgbClr")).set("val", LINE)
                # lnX must come before the fill in tcPr
                fill = tcpr.find(qn("a:solidFill"))
                if fill is not None:
                    tcpr.remove(fill)
                    tcpr.append(fill)
        return sum(heights)

    def l_table(self, s, sd, meta, version):
        y = self.frame(s, sd, meta) + 0.15
        header, rows = sd["header"], sd["rows"]
        w = W - 2 * MX
        weights = sd.get("col_weights") or ([0.28, 0.4, 0.32] if len(header) == 3 else [0.42, 0.58])
        col_w = [w * k for k in weights]
        bottom = 6.75 - (0.75 if sd.get("good") else 0)
        th = self.table(s, MX, y, w, bottom - y, header, rows, size=17, col_w=col_w)
        if sd.get("good"):
            gy = max(y + th + 0.25, 6.0)
            self.rect(s, MX, gy, w, 0.7, fill=TILE, radius=0.1, name="Good looks like")
            self.circle(s, MX + 0.4, gy + 0.35, 0.4, GREEN, "✓", color=BG, size=15)
            self.text(s, MX + 0.8, gy + 0.05, w - 1, 0.6, sd["good"], size=15, min_size=11, anchor=MSO_ANCHOR.MIDDLE)

    def l_cards(self, s, sd, meta, version):
        y = self.frame(s, sd, meta) + 0.2
        cards = sd["cards"]
        gap = 0.3
        cw = (W - 2 * MX - gap * (len(cards) - 1)) / len(cards)
        ch = 2.35
        ft = self.fit([c["title"] for c in cards], cw - 0.5, 0.5, 19, 12, bold=True)
        fb = self.fit([c["text"] for c in cards], cw - 0.5, ch - 1.48, 15, 10)
        for i, c in enumerate(cards):
            x = MX + i * (cw + gap)
            self.rect(s, x, y, cw, ch, fill=TILE, line=LINE, radius=0.12, name="Card")
            self.circle(s, x + 0.45, y + 0.5, 0.48, ORANGE, i + 1, size=15)
            self.text(s, x + 0.25, y + 0.9, cw - 0.5, 0.5, c["title"], size=ft, bold=True, min_size=ft)
            self.text(s, x + 0.25, y + 1.38, cw - 0.5, ch - 1.48, c["text"], size=fb, color=MUTED, min_size=fb)
        if sd.get("strip"):
            sy = y + ch + 0.45
            self.text(s, MX, sy, W - 2 * MX, 0.4, sd.get("strip_title", ""), size=15, color=MUTED, bold=True,
                      min_size=11)
            sy += 0.5
            n = len(sd["strip"])
            sw = (W - 2 * MX - gap * (n - 1)) / n
            sh = 6.75 - sy
            for i, st in enumerate(sd["strip"]):
                x = MX + i * (sw + gap)
                self.rect(s, x, sy, sw, sh, fill=TILE2, radius=0.12, name="Stat")
                self.text(s, x + 0.3, sy + 0.12, sw - 0.6, sh * 0.58, st["value"], size=44, bold=True, color=CYAN,
                          min_size=26, anchor=MSO_ANCHOR.MIDDLE)
                self.text(s, x + 0.3, sy + sh * 0.62, sw - 0.6, sh * 0.34, st["label"], size=15, color=TEXT,
                          min_size=10)

    def l_levels(self, s, sd, meta, version):
        y = self.frame(s, sd, meta) + 0.2
        lv = sd["levels"]
        gap = 0.3
        cw = (W - 2 * MX - gap * (len(lv) - 1)) / len(lv)
        ch = 1.55
        fb = self.fit([l["text"] for l in lv], cw - 0.5, ch - 0.8, 15, 10)
        for i, l in enumerate(lv):
            x = MX + i * (cw + gap)
            col = TONES.get(l.get("tone"), CYAN)
            self.rect(s, x, y, cw, ch, fill=TILE, line=col, radius=0.12, line_w=1.5, name="Level")
            self.circle(s, x + 0.42, y + 0.42, 0.32, col, name="Level dot")
            self.text(s, x + 0.75, y + 0.18, cw - 0.95, 0.48, l["title"], size=19, bold=True, color=col, min_size=13)
            self.text(s, x + 0.25, y + 0.72, cw - 0.5, ch - 0.8, l["text"], size=fb, min_size=fb)
        ly = y + ch + 0.35
        self.text(s, MX, ly, W - 2 * MX, 0.4, sd.get("list_title", ""), size=15, bold=True, color=MUTED, min_size=11)
        ly += 0.5
        items = sd.get("list") or []
        rows = (len(items) + 1) // 2
        cw2 = (W - 2 * MX - 0.3) / 2
        rh = min(0.78, (6.75 - ly - 0.12 * (rows - 1)) / max(1, rows))
        for i, (prob, fix) in enumerate(items):
            r, c = divmod(i, 2)
            x = MX + c * (cw2 + 0.3)
            yy = ly + r * (rh + 0.12)
            self.rect(s, x, yy, cw2, rh, fill=TILE2, radius=0.08, name="Blocker")
            self.circle(s, x + 0.3, yy + rh / 2, 0.22, RED, name="Blocker dot")
            self.text(s, x + 0.55, yy + 0.04, 2.5, rh - 0.08, prob, size=13, bold=True, min_size=9,
                      anchor=MSO_ANCHOR.MIDDLE)
            self.text(s, x + 3.1, yy + 0.04, cw2 - 3.2, rh - 0.08, fix, size=13, color=CYAN, min_size=9,
                      anchor=MSO_ANCHOR.MIDDLE)

    def l_anatomy(self, s, sd, meta, version):
        y = self.frame(s, sd, meta) + 0.1
        m = sd["mock"]
        mx, mw = MX, 7.55
        btn_y = 6.3
        mh = btn_y - 0.2 - y
        self.rect(s, mx, y, mw, mh, fill=TILE, line=LINE, radius=0.12, name="Live run mock")
        pts = []  # call-out points (top-right corners), in the order of sd["callouts"]
        # 1 progress pills
        px, py = mx + 0.25, y + 0.22
        for st in m["steps"]:
            pw = sum(char_em(c) for c in st) * 12 / 72 + 0.4
            self.rect(s, px, py, pw, 0.36, fill=TILE2, line=LINE, radius=0.18, name="Step pill")
            self.text(s, px, py, pw, 0.36, st, size=11, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE, min_size=8)
            px += pw + 0.12
        pts.append((px + 0.12, py + 0.18))
        # 2-3 tiles
        ty = py + 0.58
        tw = (mw - 0.5 - 0.3) / 3
        for k, (lab, val) in enumerate(m["tiles"]):
            tx = mx + 0.25 + k * (tw + 0.15)
            self.rect(s, tx, ty, tw, 0.95, fill=TILE2, radius=0.08, name="Tile")
            self.text(s, tx + 0.12, ty + 0.06, tw - 0.55, 0.32, lab, size=11, color=MUTED, min_size=8)
            self.text(s, tx + 0.12, ty + 0.38, tw - 0.24, 0.5, val, size=20, bold=True,
                      color=CYAN if k == 1 else TEXT, min_size=12)
            if k < 2:
                pts.append((tx + tw - 0.22, ty + 0.22))
        # 4 chart: one bar per round, a dashed goal line
        cy0 = ty + 1.12
        rows_h = 0.8
        ch = (y + mh - 0.22 - rows_h - 0.15) - cy0
        self.rect(s, mx + 0.25, cy0, mw - 0.5, ch, fill=TILE2, radius=0.08, name="Chart")
        self.text(s, mx + 0.37, cy0 + 0.04, 3, 0.3, m["chart"], size=11, color=MUTED, min_size=8)
        vals = [0.55, 0.62, 0.78, 0.8, 0.76, 0.79, 0.8, 0.79]
        kept = [1, 0, 1, 0, 0, 1, 1, 1]
        bw = (mw - 1.4) / len(vals)
        base = cy0 + ch - 0.12
        top = cy0 + 0.42
        for k, v in enumerate(vals):
            bh = v * (base - top)
            self.rect(s, mx + 0.5 + k * bw, base - bh, bw * 0.62, bh, fill=CYAN if kept[k] else LINE, radius=0,
                      name="Round bar")
        gy = base - 0.74 * (base - top)
        gl = s.shapes.add_connector(1, Inches(mx + 0.4), Inches(gy), Inches(mx + mw - 0.4), Inches(gy))
        gl.line.color.rgb = self._rgb(ORANGE)
        gl.line.width = Pt(1.5)
        gl.line.dash_style = MSO_LINE.DASH
        gl.name = "Goal line"
        pts.append((mx + mw - 0.47, cy0 + 0.22))
        # 5 rounds table, 6 why
        ry = cy0 + ch + 0.15
        rw = (mw - 0.65) / 2
        rh = rows_h
        self.rect(s, mx + 0.25, ry, rw, rh, fill=TILE2, radius=0.08, name="Rounds")
        self.text(s, mx + 0.37, ry + 0.04, rw - 0.6, 0.3, m["rounds"], size=11, color=MUTED, min_size=8)
        for k in range(3):
            self.rect(s, mx + 0.37, ry + 0.38 + k * 0.13, rw - 0.25, 0.06, fill=LINE, radius=0, name="Row line")
        pts.append((mx + 0.25 + rw - 0.22, ry + 0.2))
        wx = mx + 0.4 + rw
        self.rect(s, wx, ry, rw, rh, fill=TILE2, radius=0.08, name="Why")
        self.text(s, wx + 0.12, ry + 0.34, rw - 0.6, rh - 0.38, m["why"], size=12, color=CYAN, min_size=8)
        pts.append((wx + rw - 0.22, ry + 0.2))
        for i, (px_, py_) in enumerate(pts):
            self.circle(s, px_, py_, 0.34, ORANGE, i + 1, size=12, name=f"Call-out {i + 1}")
        # legend
        lx = mx + mw + 0.4
        lw = W - MX - lx
        co = sd["callouts"]
        lh = (6.75 - y) / len(co)
        fb = self.fit([c["text"] for c in co], lw - 0.6, lh - 0.42, 14, 9)
        for i, c in enumerate(co):
            yy = y + i * lh
            self.circle(s, lx + 0.22, yy + 0.22, 0.4, ORANGE, i + 1, size=13)
            self.text(s, lx + 0.6, yy, lw - 0.6, 0.4, c["title"], size=16, bold=True, min_size=11)
            self.text(s, lx + 0.6, yy + 0.38, lw - 0.6, lh - 0.42, c["text"], size=fb, color=MUTED, min_size=fb)
        self.chips(s, MX, btn_y, mw, sd.get("buttons", []), size=13, h=0.44)

    def l_example(self, s, sd, meta, version):
        y = self.frame(s, sd, meta) + 0.2
        cw = 7.0
        lines = sd["lines"]
        ch = 6.75 - y
        self.rect(s, MX, y, cw, ch, fill=TILE2, line=LINE, radius=0.1, name="Log")
        self.text(s, MX + 0.25, y + 0.15, cw - 0.5, 0.35, meta.get("example_label", "Example"), size=11,
                  color=MUTED, min_size=8)
        lh = (ch - 0.7) / len(lines)
        fl = self.fit([ln["text"] for ln in lines], cw - 0.85, lh, 15, 9, mono=True)
        for i, ln in enumerate(lines):
            kind = ln.get("kind")
            col = GREEN if kind == "kept" else MUTED if kind == "dropped" else TEXT
            mark = "✓" if kind == "kept" else "×" if kind == "dropped" else "›"
            yy = y + 0.6 + i * lh
            self.text(s, MX + 0.25, yy, 0.35, lh, mark, size=16, color=col, bold=True, min_size=10)
            self.text(s, MX + 0.6, yy, cw - 0.85, lh, ln["text"], size=fl, color=col, mono=True, min_size=fl)
        x = MX + cw + 0.4
        iw = W - MX - x
        items = sd["items"]
        ih = ch / len(items)
        fb = self.fit([it["text"] for it in items], iw - 0.5, ih - 0.5, 15, 10)
        for i, it in enumerate(items):
            yy = y + i * ih
            self.circle(s, x + 0.2, yy + 0.24, 0.3, CYAN, name="Dot")
            self.text(s, x + 0.5, yy, iw - 0.5, 0.42, it["title"], size=17, bold=True, min_size=12)
            self.text(s, x + 0.5, yy + 0.42, iw - 0.5, ih - 0.5, it["text"], size=fb, color=MUTED, min_size=fb)

    def l_stats(self, s, sd, meta, version):
        y = self.frame(s, sd, meta) + 0.2
        tiles = sd["tiles"]
        gap = 0.3
        tw = (W - 2 * MX - gap * (len(tiles) - 1)) / len(tiles)
        th = 2.55
        fv = self.fit([t["value"] for t in tiles], tw - 0.5, 0.95, 40, 22, bold=True)
        fb = self.fit([t.get("text", "") for t in tiles], tw - 0.5, th - 1.75, 14, 9)
        for i, t in enumerate(tiles):
            x = MX + i * (tw + gap)
            col = TONES.get(t.get("tone"), TEXT)
            self.rect(s, x, y, tw, th, fill=TILE, line=ORANGE if t.get("tone") == "accent" else LINE, radius=0.12,
                      line_w=1.5 if t.get("tone") == "accent" else 1, name="Stat tile")
            self.text(s, x + 0.25, y + 0.2, tw - 0.5, 0.4, t["label"], size=14, color=MUTED, min_size=10)
            self.text(s, x + 0.25, y + 0.62, tw - 0.5, 0.95, t["value"], size=fv, bold=True, color=col, min_size=fv,
                      anchor=MSO_ANCHOR.MIDDLE)
            self.text(s, x + 0.25, y + 1.65, tw - 0.5, th - 1.75, t.get("text", ""), size=fb, color=MUTED,
                      min_size=fb)
        self.text(s, MX + 0.0, y - 0.02 + th + 0.08, 3, 0.3, meta.get("example_label", "Example"), size=10,
                  color=MUTED, italic=True, min_size=8)
        gy = y + th + 0.5
        self.text(s, MX, gy, W - 2 * MX, 0.4, sd.get("guide_title", ""), size=15, bold=True, color=MUTED, min_size=11)
        gy += 0.5
        g = sd.get("guide") or []
        gw = (W - 2 * MX - gap * (len(g) - 1)) / max(1, len(g))
        gh = 6.75 - gy
        for i, it in enumerate(g):
            x = MX + i * (gw + gap)
            col = TONES.get(it.get("tone"), CYAN)
            self.rect(s, x, gy, gw, gh, fill=TILE2, radius=0.1, name="Guide")
            self.circle(s, x + 0.38, gy + gh / 2, 0.3, col, name="Guide dot")
            self.text(s, x + 0.7, gy + 0.1, gw - 0.85, 0.45, it["title"], size=17, bold=True, color=col, min_size=12)
            self.text(s, x + 0.7, gy + 0.55, gw - 0.85, gh - 0.6, it["text"], size=14, min_size=10)

    def l_flow(self, s, sd, meta, version):
        y = self.frame(s, sd, meta) + 0.35
        st = sd["steps"]
        gap = 0.28
        cw = (W - 2 * MX - gap * (len(st) - 1)) / len(st)
        ch = 3.6
        ft = self.fit([it["title"] for it in st], cw - 0.3, 0.95, 17, 11, bold=True)
        fb = self.fit([it["text"] for it in st], cw - 0.3, ch - 2.25, 14, 9)
        for i, it in enumerate(st):
            x = MX + i * (cw + gap)
            self.rect(s, x, y, cw, ch, fill=TILE, line=LINE, radius=0.12, name="Flow step")
            self.circle(s, x + cw / 2, y + 0.6, 0.66, ORANGE, i + 1, size=20)
            self.text(s, x + 0.15, y + 1.1, cw - 0.3, 0.95, it["title"], size=ft, bold=True, align=PP_ALIGN.CENTER,
                      min_size=ft)
            self.text(s, x + 0.15, y + 2.15, cw - 0.3, ch - 2.25, it["text"], size=fb, color=MUTED,
                      align=PP_ALIGN.CENTER, min_size=fb)
            if i < len(st) - 1:
                a = s.shapes.add_shape(MSO_SHAPE.CHEVRON, Inches(x + cw + 0.06), Inches(y + 0.45), Inches(0.16),
                                       Inches(0.3))
                self._nostyle(a)
                a.fill.solid()
                a.fill.fore_color.rgb = self._rgb(MUTED)
                a.line.fill.background()
        if sd.get("footnote"):
            fy = y + ch + 0.45
            self.rect(s, MX, fy, W - 2 * MX, 0.9, fill=TILE, line=AMBER, radius=0.1, name="Warning")
            self.text(s, MX + 0.3, fy + 0.08, W - 2 * MX - 0.6, 0.74, sd["footnote"], size=16, color=AMBER,
                      min_size=11, anchor=MSO_ANCHOR.MIDDLE)

    def l_rules(self, s, sd, meta, version):
        y = self.frame(s, sd, meta) + 0.2
        rules = sd["rules"]
        cols = 4
        rows = (len(rules) + cols - 1) // cols
        gap = 0.28
        cw = (W - 2 * MX - gap * (cols - 1)) / cols
        bottom = 6.75 - (0.5 if sd.get("footnote") else 0)
        rh = (bottom - y - gap * (rows - 1)) / rows
        ft = self.fit([r["title"] for r in rules], cw - 1.05, 0.8, 18, 12, bold=True)
        fb = self.fit([r["text"] for r in rules], cw - 0.5, rh - 1.15, 15, 10)
        for i, r in enumerate(rules):
            rr, c = divmod(i, cols)
            x = MX + c * (cw + gap)
            yy = y + rr * (rh + gap)
            self.rect(s, x, yy, cw, rh, fill=TILE, line=LINE, radius=0.12, name="Rule")
            self.circle(s, x + 0.47, yy + 0.55, 0.52, ORANGE, i + 1, size=16)
            self.text(s, x + 0.85, yy + 0.15, cw - 1.05, 0.8, r["title"], size=ft, bold=True, min_size=ft,
                      anchor=MSO_ANCHOR.MIDDLE)
            self.text(s, x + 0.25, yy + 1.05, cw - 0.5, rh - 1.15, r["text"], size=fb, color=MUTED, min_size=fb)
        if sd.get("footnote"):
            self.text(s, MX, 6.38, W - 2 * MX, 0.38, sd["footnote"], size=12, color=CYAN, min_size=9)

    def l_glossary(self, s, sd, meta, version):
        y = self.frame(s, sd, meta) + 0.15
        terms = sd["terms"]
        gw = 8.6
        half = (len(terms) + 1) // 2
        colw = (gw - 0.3) / 2
        rh = (6.75 - y) / half
        fd = self.fit([d_ for _, d_ in terms], colw - 1.9, rh - 0.1, 14, 9)
        ftm = self.fit([t_ for t_, _ in terms], 1.6, rh - 0.1, 14, 9, bold=True)
        for i, (term, defn) in enumerate(terms):
            c, r = divmod(i, half)
            x = MX + c * (colw + 0.3)
            yy = y + r * rh
            self.rect(s, x, yy + 0.03, colw, rh - 0.08, fill=TILE if r % 2 == 0 else BG, radius=0.06, name="Term")
            self.text(s, x + 0.15, yy + 0.04, 1.6, rh - 0.1, term, size=ftm, bold=True, color=ORANGE, min_size=ftm,
                      anchor=MSO_ANCHOR.MIDDLE)
            self.text(s, x + 1.8, yy + 0.04, colw - 1.9, rh - 0.1, defn, size=fd, min_size=fd,
                      anchor=MSO_ANCHOR.MIDDLE)
        lx = MX + gw + 0.4
        lw = W - MX - lx
        self.rect(s, lx, y, lw, 6.75 - y, fill=TILE, line=LINE, radius=0.12, name="Links")
        self.text(s, lx + 0.3, y + 0.25, lw - 0.6, 0.5, sd.get("links_title", ""), size=19, bold=True, min_size=13)
        links = sd.get("links") or []
        lk_h = min(1.0, (6.75 - y - 1.2) / max(1, len(links)))
        fl = self.fit(links, lw - 0.6, lk_h - 0.1, 15, 9)
        for i, ln in enumerate(links):
            self.text(s, lx + 0.3, y + 0.95 + i * lk_h, lw - 0.6, lk_h - 0.1, ln, size=fl, color=CYAN, min_size=fl)

    def l_columns(self, s, sd, meta, version):
        y = self.frame(s, sd, meta) + 0.2
        cols = sd["columns"]
        gap = 0.35
        cw = (W - 2 * MX - gap * (len(cols) - 1)) / len(cols)
        bottom = 6.75 - (0.6 if sd.get("footnote") else 0)
        ch = bottom - y
        n_max = max(len(c["items"]) for c in cols)
        fi = self.fit([it for c in cols for it in c["items"]], cw - 0.9, (ch - 1.0) / n_max - 0.1, 17, 10)
        for i, c in enumerate(cols):
            x = MX + i * (cw + gap)
            self.rect(s, x, y, cw, ch, fill=TILE, line=LINE, radius=0.12, name="Column")
            self.text(s, x + 0.3, y + 0.25, cw - 0.6, 0.5, c["title"], size=20, bold=True, color=ORANGE, min_size=14)
            ih = (ch - 1.0) / max(1, n_max)
            for j, it in enumerate(c["items"]):
                yy = y + 0.95 + j * ih
                self.circle(s, x + 0.42, yy + 0.2, 0.16, AMBER, name="Dot")
                self.text(s, x + 0.65, yy, cw - 0.9, ih - 0.1, it, size=fi, min_size=fi)
        if sd.get("footnote"):
            self.text(s, MX, 6.3, W - 2 * MX, 0.45, sd["footnote"], size=13, color=CYAN, min_size=9)


# ---------------------------------------------------------------- JSON helpers
def merge(base, over):
    """Translation over English: missing keys, empty strings and short lists fall back to English."""
    if isinstance(base, dict) and isinstance(over, dict):
        out = dict(base)
        for k, v in over.items():
            out[k] = merge(base.get(k), v) if k in base else v
        return out
    if isinstance(base, list) and isinstance(over, list):
        return [merge(b, over[i]) if i < len(over) else b for i, b in enumerate(base)] if len(over) <= len(base) \
            else over
    if over in (None, ""):
        return base
    return over


def load(lang: str, en: dict) -> dict:
    if lang == "en":
        return en
    tr = json.loads((HERE / f"slides.{lang}.json").read_text(encoding="utf-8"))
    by_id = {s.get("id"): s for s in tr.get("slides", [])}
    out = copy.deepcopy(en)
    out["lang"] = lang
    out["meta"] = merge(en["meta"], tr.get("meta", {}))
    out["slides"] = [merge(s, by_id.get(s["id"], {})) for s in en["slides"]]
    return out


def build(lang: str, data: dict, fonts_set: dict, version: str, autofit: bool) -> tuple[Path, list[str]]:
    fonts = fonts_set.get(lang) or fonts_set["en"]
    d = Deck(lang, fonts, autofit)
    meta = data["meta"]
    d.prs.core_properties.title = meta.get("deck_title", "VAST Test Bench 2 - Tester Manual")
    d.prs.core_properties.language = LANG_TAGS.get(lang, lang)
    for sd in data["slides"]:
        s = d.new_slide(sd, meta)
        fn = getattr(d, "l_" + sd["layout"], None)
        if fn is None:
            raise SystemExit(f"unknown layout {sd['layout']!r} on slide {sd.get('id')}")
        fn(s, sd, meta, version)
    out = HERE / f"VAST Test Bench v2 - Tester Manual ({lang}).pptx"
    d.prs.save(out)
    return out, d.warnings


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--lang", nargs="*", help="languages to build (default: every slides.*.json)")
    ap.add_argument("--fonts", choices=("office", "noto"), default="office")
    ap.add_argument("--version", help="version on the title slide (default: the VERSION file)")
    ap.add_argument("--no-autofit", action="store_true", help="no shrink-on-overflow backstop (for checking)")
    a = ap.parse_args()
    version = a.version or (REPO / "VERSION").read_text().strip()
    en = json.loads((HERE / "slides.en.json").read_text(encoding="utf-8"))
    langs = a.lang or sorted(m.group(1) for p in HERE.glob("slides.*.json")
                             if (m := re.match(r"slides\.(.+)\.json$", p.name)))
    fonts_set = FONTS_NOTO if a.fonts == "noto" else FONTS_OFFICE
    rc = 0
    for lang in langs:
        out, warns = build(lang, load(lang, en), fonts_set, version, not a.no_autofit)
        print(f"{lang}: {out.name} ({len(en['slides'])} slides)")
        for w in warns:
            print("  warning:", w)
        rc |= bool(warns)
    return 0


if __name__ == "__main__":
    sys.exit(main())
