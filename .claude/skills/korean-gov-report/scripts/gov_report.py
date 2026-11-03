#!/usr/bin/env python3
"""정부·공공기관 보고서 서식(개조식) 마크업 → HWPX 변환기.

KDI 경제교육·정보센터 '정책자료'에 게시된 각 부처 보고서/보도자료의 공통 서식
(□ → ㅇ → - → · 기호 위계, * 주석, ※ 참고, Ⅰ. 대제목, 숫자박스 중제목, ◈ 요약박스,
표지·목차, 담당자 표 등)을 한글(HWPX) 문서로 자동 조판한다.

사용법:
    python3 gov_report.py input.txt -o output.hwpx
    python3 gov_report.py input.txt -o output.hwpx --fonts hamchorom   # 휴먼명조/HY 글꼴 없는 PC용
    python3 gov_report.py input.txt -o output.hwpx --no-page-number

마크업 문법은 ../references/markup.md 참고.
의존성: lxml (pip install lxml)
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

SKILL_DIR = Path(__file__).resolve().parent.parent
BASE_DIR = SKILL_DIR / "assets" / "base"

NS_HH = "http://www.hancom.co.kr/hwpml/2011/head"

# ---------------------------------------------------------------------------
# 서식 사양 (references/style-guide.md 의 '조판 수치'와 동일하게 유지)
# ---------------------------------------------------------------------------
PT = 100  # 1pt = 100 HWPUNIT
MM = 283.465

PAGE_W, PAGE_H = 59528, 84186
MARGIN = dict(left=round(20 * MM), right=round(20 * MM), top=round(20 * MM),
              bottom=round(15 * MM), header=round(10 * MM), footer=round(10 * MM))
BODY_W = PAGE_W - MARGIN["left"] - MARGIN["right"]

FONT_SETS = {
    # 정부 보고서 관행 글꼴
    "gov": {"myeongjo": "휴먼명조", "headline": "HY헤드라인M", "gothic": "HY중고딕"},
    # 글꼴 미설치 환경 대체(한글 기본 글꼴)
    "hamchorom": {"myeongjo": "함초롬바탕", "headline": "함초롬돋움", "gothic": "함초롬돋움"},
}

SIZE = {
    "cover_title": 26, "cover_sub": 18, "cover_date": 16, "cover_org": 20,
    "toc_title": 20, "toc": 16,
    "h1": 17, "h2": 15, "body": 15, "note": 13, "table": 12, "caption": 13,
    "unit": 11, "box": 15, "press_label": 30, "press_title": 22, "press_sub": 14,
    "press_body": 15, "contact": 11,
}

# 기호 위계: (기호 정규식, 수준, 왼쪽여백[글자수], 내어쓰기[HWPUNIT, body 15pt 기준])
BODY_FS = SIZE["body"] * PT
LEVELS = {
    1: dict(left=0, hang=round(BODY_FS * 1.5), prev=1000),        # □
    2: dict(left=round(BODY_FS * 1.0), hang=round(BODY_FS * 1.5), prev=400),   # ㅇ / ○
    3: dict(left=round(BODY_FS * 2.0), hang=round(BODY_FS * 1.0), prev=200),   # -
    4: dict(left=round(BODY_FS * 3.0), hang=round(BODY_FS * 1.0), prev=200),   # ·
}

LINE_SPACING = 160


# ---------------------------------------------------------------------------
# header.xml 스타일 팩토리
# ---------------------------------------------------------------------------
class Styles:
    def __init__(self, header_xml: str, fontset: dict[str, str]):
        self.header = header_xml
        self.fontset = fontset
        self.font_ids: dict[str, int] = {}
        self.char_cache: dict[tuple, int] = {}
        self.para_cache: dict[tuple, int] = {}
        self.bf_cache: dict[tuple, int] = {}
        self.new_chars: list[str] = []
        self.new_paras: list[str] = []
        self.new_bfs: list[str] = []
        self.next_char = self._count("charProperties")
        self.next_para = self._count("paraProperties")
        self.next_bf = self._count("borderFills") + 1  # borderFill id는 1부터
        self._register_fonts()

    def _count(self, tag: str) -> int:
        m = re.search(rf'<hh:{tag} itemCnt="(\d+)"', self.header)
        return int(m.group(1))

    def _register_fonts(self) -> None:
        # 각 언어 fontface 마지막에 새 글꼴을 추가한다.
        faces = []
        for f in self.fontset.values():
            if f not in faces:
                faces.append(f)
        existing = {"함초롬돋움": 0, "함초롬바탕": 1}
        new_faces = [f for f in faces if f not in existing]
        base_cnt = 2
        for i, f in enumerate(new_faces):
            existing[f] = base_cnt + i
        family = {"휴먼명조": "FCAT_MYUNGJO", "함초롬바탕": "FCAT_MYUNGJO"}

        def add(m: re.Match) -> str:
            head, body = m.group(1), m.group(2)
            cnt = int(re.search(r'fontCnt="(\d+)"', head).group(1))
            head = re.sub(r'fontCnt="\d+"', f'fontCnt="{cnt + len(new_faces)}"', head)
            extra = "".join(
                f'<hh:font id="{existing[f]}" face="{escape(f)}" type="TTF" isEmbedded="0">'
                f'<hh:typeInfo familyType="{family.get(f, "FCAT_GOTHIC")}" weight="6" proportion="4" '
                'contrast="0" strokeVariation="1" armStyle="1" letterform="1" midline="1" xHeight="1"/>'
                '</hh:font>'
                for f in new_faces
            )
            return head + body + extra + "</hh:fontface>"

        self.header = re.sub(r'(<hh:fontface [^>]*>)(.*?)</hh:fontface>', add, self.header, flags=re.S)
        self.font_ids = {k: existing[v] for k, v in self.fontset.items()}

    # -- charPr --------------------------------------------------------------
    def char(self, font: str = "myeongjo", size: float = 15, bold: bool = False,
             underline: bool = False, color: str = "#000000", spacing: int = -5,
             ratio: int = 100) -> int:
        key = (font, size, bold, underline, color, spacing, ratio)
        if key in self.char_cache:
            return self.char_cache[key]
        cid = self.next_char
        self.next_char += 1
        fid = self.font_ids[font]
        langs = ("hangul", "latin", "hanja", "japanese", "other", "symbol", "user")

        def attrs(v) -> str:
            return " ".join(f'{l}="{v}"' for l in langs)

        xml = (
            f'<hh:charPr id="{cid}" height="{round(size * PT)}" textColor="{color}" shadeColor="none" '
            'useFontSpace="0" useKerning="0" symMark="NONE" borderFillIDRef="2">'
            f'<hh:fontRef {attrs(fid)}/>'
            f'<hh:ratio {attrs(ratio)}/>'
            f'<hh:spacing {attrs(spacing)}/>'
            f'<hh:relSz {attrs(100)}/>'
            f'<hh:offset {attrs(0)}/>'
            + ("<hh:bold/>" if bold else "")
            + (f'<hh:underline type="BOTTOM" shape="SOLID" color="{color}"/>' if underline
               else '<hh:underline type="NONE" shape="SOLID" color="#000000"/>')
            + '<hh:strikeout shape="NONE" color="#000000"/>'
            '<hh:outline type="NONE"/>'
            '<hh:shadow type="NONE" color="#C0C0C0" offsetX="10" offsetY="10"/>'
            "</hh:charPr>"
        )
        self.new_chars.append(xml)
        self.char_cache[key] = cid
        return cid

    # -- paraPr --------------------------------------------------------------
    def para(self, align: str = "JUSTIFY", left: int = 0, hang: int = 0, prev: int = 0,
             next_: int = 0, line: int = LINE_SPACING, keep_next: bool = False,
             indent: int = 0, page_break_before: bool = False) -> int:
        key = (align, left, hang, prev, next_, line, keep_next, indent, page_break_before)
        if key in self.para_cache:
            return self.para_cache[key]
        pid = self.next_para
        self.next_para += 1
        # 내어쓰기: intent 음수 + 왼쪽 여백 = left + hang (둘째 줄부터 hang만큼 들어감)
        intent = -hang if hang else indent
        lmargin = left + hang if hang else left

        def margin(mult: int) -> str:
            return (
                "<hh:margin>"
                f'<hc:intent value="{intent * mult}" unit="HWPUNIT"/>'
                f'<hc:left value="{lmargin * mult}" unit="HWPUNIT"/>'
                '<hc:right value="0" unit="HWPUNIT"/>'
                f'<hc:prev value="{prev * mult}" unit="HWPUNIT"/>'
                f'<hc:next value="{next_ * mult}" unit="HWPUNIT"/>'
                "</hh:margin>"
                f'<hh:lineSpacing type="PERCENT" value="{line}" unit="HWPUNIT"/>'
            )

        xml = (
            f'<hh:paraPr id="{pid}" tabPrIDRef="0" condense="0" fontLineHeight="0" snapToGrid="1" '
            'suppressLineNumbers="0" checked="0" textDir="LTR">'
            f'<hh:align horizontal="{align}" vertical="BASELINE"/>'
            '<hh:heading type="NONE" idRef="0" level="0"/>'
            '<hh:breakSetting breakLatinWord="KEEP_WORD" breakNonLatinWord="BREAK_WORD" widowOrphan="0" '
            f'keepWithNext="{1 if keep_next else 0}" keepLines="0" '
            f'pageBreakBefore="{1 if page_break_before else 0}" lineWrap="BREAK"/>'
            '<hh:autoSpacing eAsianEng="0" eAsianNum="0"/>'
            '<hp:switch>'
            '<hp:case hp:required-namespace="http://www.hancom.co.kr/hwpml/2016/HwpUnitChar">'
            + margin(1) +
            "</hp:case><hp:default>" + margin(2) + "</hp:default></hp:switch>"
            '<hh:border borderFillIDRef="2" offsetLeft="0" offsetRight="0" offsetTop="0" '
            'offsetBottom="0" connect="0" ignoreMargin="0"/>'
            "</hh:paraPr>"
        )
        self.new_paras.append(xml)
        self.para_cache[key] = pid
        return pid

    # -- borderFill ----------------------------------------------------------
    def border(self, fill: str | None = None, left: str = "SOLID", right: str = "SOLID",
               top: str = "SOLID", bottom: str = "SOLID", width: str = "0.12 mm",
               top_width: str | None = None, bottom_width: str | None = None) -> int:
        key = (fill, left, right, top, bottom, width, top_width, bottom_width)
        if key in self.bf_cache:
            return self.bf_cache[key]
        bid = self.next_bf
        self.next_bf += 1
        brush = (
            f'<hc:fillBrush><hc:winBrush faceColor="{fill}" hatchColor="#999999" alpha="0"/></hc:fillBrush>'
            if fill else ""
        )
        xml = (
            f'<hh:borderFill id="{bid}" threeD="0" shadow="0" centerLine="NONE" breakCellSeparateLine="0">'
            '<hh:slash type="NONE" Crooked="0" isCounter="0"/>'
            '<hh:backSlash type="NONE" Crooked="0" isCounter="0"/>'
            f'<hh:leftBorder type="{left}" width="{width}" color="#000000"/>'
            f'<hh:rightBorder type="{right}" width="{width}" color="#000000"/>'
            f'<hh:topBorder type="{top}" width="{top_width or width}" color="#000000"/>'
            f'<hh:bottomBorder type="{bottom}" width="{bottom_width or width}" color="#000000"/>'
            '<hh:diagonal type="SOLID" width="0.1 mm" color="#000000"/>'
            + brush + "</hh:borderFill>"
        )
        self.new_bfs.append(xml)
        self.bf_cache[key] = bid
        return bid

    def render(self) -> str:
        h = self.header

        def inject(tag: str, items: list[str], total: int) -> None:
            nonlocal h
            h = re.sub(rf'<hh:{tag} itemCnt="\d+"', f'<hh:{tag} itemCnt="{total}"', h)
            h = h.replace(f"</hh:{tag}>", "".join(items) + f"</hh:{tag}>")

        inject("charProperties", self.new_chars, self.next_char)
        inject("paraProperties", self.new_paras, self.next_para)
        inject("borderFills", self.new_bfs, self.next_bf - 1)
        return h


# ---------------------------------------------------------------------------
# section0.xml 작성기
# ---------------------------------------------------------------------------
INLINE_RE = re.compile(r"(\*\*.+?\*\*|__.+?__|\^\{.+?\})")


@dataclass
class Writer:
    st: Styles
    page_number: bool = True
    parts: list[str] = field(default_factory=list)
    pid: int = 1000000001
    tid: int = 1900000001

    def _id(self) -> int:
        self.pid += 1
        return self.pid

    # 인라인 서식: **굵게**, __굵게+밑줄__, ^{위첨자(작은 글씨)}
    def runs(self, text: str, font: str, size: float, bold: bool = False,
             color: str = "#000000") -> str:
        out = []
        for tok in INLINE_RE.split(text):
            if not tok:
                continue
            b, u, sz, t = bold, False, size, tok
            if tok.startswith("**") and tok.endswith("**"):
                b, t = True, tok[2:-2]
            elif tok.startswith("__") and tok.endswith("__"):
                b, u, t = True, True, tok[2:-2]
            elif tok.startswith("^{") and tok.endswith("}"):
                sz, t = max(size * 0.65, 8), tok[2:-1]
            cid = self.st.char(font, sz, b, u, color)
            out.append(f'<hp:run charPrIDRef="{cid}"><hp:t>{escape(t)}</hp:t></hp:run>')
        if not out:
            cid = self.st.char(font, size, bold)
            out.append(f'<hp:run charPrIDRef="{cid}"><hp:t/></hp:run>')
        return "".join(out)

    def p(self, text: str, para: int, font: str = "myeongjo", size: float = 15,
          bold: bool = False, page_break: bool = False) -> None:
        self.parts.append(
            f'<hp:p id="{self._id()}" paraPrIDRef="{para}" styleIDRef="0" '
            f'pageBreak="{1 if page_break else 0}" columnBreak="0" merged="0">'
            + self.runs(text, font, size, bold) + "</hp:p>"
        )

    def blank(self, size: float = 10, page_break: bool = False) -> None:
        self.p("", self.st.para(line=100), size=size, page_break=page_break)

    # -- 표 ------------------------------------------------------------------
    def table(self, rows: list[list[dict]], col_widths: list[int], width: int = BODY_W,
              outer_para: int | None = None) -> None:
        """rows: [[{text|paras, bf, align, font, size, bold, span}]]"""
        n_rows = len(rows)
        n_cols = len(col_widths)
        tid = self.tid
        self.tid += 1
        tr_xml = []
        for r, row in enumerate(rows):
            c_xml = []
            col = 0
            for cell in row:
                span = cell.get("span", 1)
                w = sum(col_widths[col:col + span])
                paras = cell.get("paras") or [cell.get("text", "")]
                inner = []
                for ptext in paras:
                    if isinstance(ptext, tuple):  # (text, para_id, font, size, bold)
                        txt, ppr, f, s, b = ptext
                    else:
                        txt = ptext
                        ppr = self.st.para(align=cell.get("align", "CENTER"), line=130)
                        f, s, b = cell.get("font", "gothic"), cell.get("size", SIZE["table"]), cell.get("bold", False)
                    inner.append(
                        f'<hp:p id="{self._id()}" paraPrIDRef="{ppr}" styleIDRef="0" pageBreak="0" '
                        'columnBreak="0" merged="0">'
                        + self.runs(txt, f, s, b, cell.get("color", "#000000")) + "</hp:p>"
                    )
                m = cell.get("margin", 510)
                c_xml.append(
                    f'<hp:tc name="" header="{1 if r == 0 and cell.get("head") else 0}" hasMargin="1" '
                    f'protect="0" editable="0" dirty="1" borderFillIDRef="{cell["bf"]}">'
                    '<hp:subList id="" textDirection="HORIZONTAL" lineWrap="BREAK" '
                    f'vertAlign="{cell.get("valign", "CENTER")}" linkListIDRef="0" linkListNextIDRef="0" '
                    'textWidth="0" textHeight="0" hasTextRef="0" hasNumRef="0">'
                    + "".join(inner) + "</hp:subList>"
                    f'<hp:cellAddr colAddr="{col}" rowAddr="{r}"/>'
                    f'<hp:cellSpan colSpan="{span}" rowSpan="1"/>'
                    f'<hp:cellSz width="{w}" height="{cell.get("height", 2000)}"/>'
                    f'<hp:cellMargin left="{m}" right="{m}" top="{cell.get("vmargin", 280)}" '
                    f'bottom="{cell.get("vmargin", 280)}"/>'
                    "</hp:tc>"
                )
                col += span
            tr_xml.append("<hp:tr>" + "".join(c_xml) + "</hp:tr>")
        height = sum(max(c.get("height", 2000) for c in row) for row in rows)
        outer = outer_para if outer_para is not None else self.st.para(align="CENTER", prev=300, next_=300)
        self.parts.append(
            f'<hp:p id="{self._id()}" paraPrIDRef="{outer}" styleIDRef="0" pageBreak="0" columnBreak="0" merged="0">'
            f'<hp:run charPrIDRef="{self.st.char("gothic", 10)}">'
            f'<hp:tbl id="{tid}" zOrder="0" numberingType="TABLE" textWrap="TOP_AND_BOTTOM" '
            'textFlow="BOTH_SIDES" lock="0" dropcapstyle="None" pageBreak="CELL" repeatHeader="1" '
            f'rowCnt="{n_rows}" colCnt="{n_cols}" cellSpacing="0" borderFillIDRef="{self.st.border(None)}" noAdjust="0">'
            f'<hp:sz width="{width}" widthRelTo="ABSOLUTE" height="{height}" heightRelTo="ABSOLUTE" protect="0"/>'
            '<hp:pos treatAsChar="1" affectLSpacing="0" flowWithText="1" allowOverlap="0" holdAnchorAndSO="0" '
            'vertRelTo="PARA" horzRelTo="COLUMN" vertAlign="TOP" horzAlign="LEFT" vertOffset="0" horzOffset="0"/>'
            '<hp:outMargin left="0" right="0" top="0" bottom="0"/>'
            '<hp:inMargin left="510" right="510" top="141" bottom="141"/>'
            + "".join(tr_xml) + "</hp:tbl></hp:run><hp:run charPrIDRef=\""
            f'{self.st.char("gothic", 10)}"><hp:t/></hp:run></hp:p>'
        )

    def render(self) -> str:
        base = (BASE_DIR / "Contents" / "section0.xml").read_text(encoding="utf-8")
        head = base[: base.index("<hp:p ")]
        first = base[base.index("<hp:p "): base.rindex("</hs:sec>")]
        # 여백 적용
        first = re.sub(
            r'<hp:margin [^/]*/>',
            f'<hp:margin header="{MARGIN["header"]}" footer="{MARGIN["footer"]}" gutter="0" '
            f'left="{MARGIN["left"]}" right="{MARGIN["right"]}" top="{MARGIN["top"]}" bottom="{MARGIN["bottom"]}"/>',
            first,
        )
        first = re.sub(r"<hp:linesegarray>.*?</hp:linesegarray>", "", first, flags=re.S)
        if self.page_number:
            first = first.replace(
                "</hp:ctrl>",
                '</hp:ctrl><hp:ctrl><hp:pageNum pos="BOTTOM_CENTER" formatType="DIGIT" sideChar="-"/></hp:ctrl>',
                1,
            )
        return head + first + "".join(self.parts) + "</hs:sec>"


# ---------------------------------------------------------------------------
# 마크업 해석
# ---------------------------------------------------------------------------
ROMAN = "ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ"
CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩"
BULLET_RE = re.compile(r"^(□|■|ㅇ|○|◦|-|·|•|▪|▸|§)\s+(.*)$")
LEVEL_OF = {"□": 1, "■": 1, "ㅇ": 2, "○": 2, "◦": 2, "-": 3, "·": 4, "•": 4, "▪": 4, "▸": 4, "§": 3}
NOTE_RE = re.compile(r"^(\*{1,3}|※)\s*(.*)$")
H1_RE = re.compile(rf"^(?:#\s+)?([{ROMAN}])\.\s*(.+)$")
H2_RE = re.compile(r"^##\s+(\d+|[①-⑩])\s+(.+)$")
KEY_RE = re.compile(r"^(⇒|☞|→|⇨)\s*(.+)$")
CENTER_RE = re.compile(r"^[<\[]\s*.+\s*[>\]]$")


@dataclass
class Doc:
    kind: str = "report"  # report | press
    meta: dict = field(default_factory=dict)
    body: list[str] = field(default_factory=list)


def parse_meta(lines: list[str]) -> Doc:
    doc = Doc()
    contacts: list[str] = []
    subs: list[str] = []
    body: list[str] = []
    for raw in lines:
        line = raw.rstrip("\n")
        m = re.match(r"^@(\S+)\s*(.*)$", line.strip())
        if m and m.group(1) in {"유형", "제목", "부제", "날짜", "기관", "보도시점", "배포", "담당", "기관로고"}:
            k, v = m.group(1), m.group(2).strip()
            if k == "유형":
                doc.kind = "press" if "보도" in v else "report"
            elif k == "담당":
                contacts.append(v)
            elif k == "부제":
                subs.append(v)
            elif k == "제목":
                doc.meta.setdefault("제목", []).append(v)
            else:
                doc.meta[k] = v
            continue
        body.append(line)
    doc.meta["부제"] = subs
    doc.meta["담당"] = contacts
    doc.body = body
    return doc


def col_widths_for(rows: list[list[str]], total: int) -> list[int]:
    n = max(len(r) for r in rows)
    weights = []
    for c in range(n):
        longest = max((len(r[c]) if c < len(r) else 0) for r in rows)
        weights.append(min(max(longest, 3), 30))
    s = sum(weights)
    widths = [round(total * w / s) for w in weights]
    widths[-1] += total - sum(widths)
    return widths


def build_sections(doc: Doc, w: Writer) -> None:
    st = w.st
    body_size = SIZE["body"]

    # --- 보도자료 머리 ----------------------------------------------------
    if doc.kind == "press":
        org = doc.meta.get("기관", "○○부")
        bf_none = st.border(None, "NONE", "NONE", "NONE", "NONE")
        w.table(
            [[{"text": org, "bf": bf_none, "font": "headline", "size": 16, "align": "LEFT", "height": 2600},
              {"text": "보도자료", "bf": bf_none, "font": "headline", "size": SIZE["press_label"],
               "align": "RIGHT", "height": 2600}]],
            [round(BODY_W * 0.4), BODY_W - round(BODY_W * 0.4)],
            outer_para=st.para(align="CENTER", next_=200),
        )
        bf_line = st.border(None, "NONE", "NONE", "SOLID", "SOLID", top_width="0.4 mm")
        bf_head = st.border("#E7E6E6", "NONE", "NONE", "SOLID", "SOLID", top_width="0.4 mm")
        half = BODY_W // 4
        w.table(
            [[{"text": "보도시점", "bf": bf_head, "bold": True, "height": 2200},
              {"text": doc.meta.get("보도시점", ""), "bf": bf_line, "bold": True, "align": "LEFT", "height": 2200},
              {"text": "배포", "bf": bf_head, "bold": True, "height": 2200},
              {"text": doc.meta.get("배포", ""), "bf": bf_line, "bold": True, "align": "LEFT", "height": 2200}]],
            [round(half * 0.6), round(half * 1.4), round(half * 0.6), BODY_W - round(half * 0.6) * 2 - round(half * 1.4)],
            outer_para=st.para(align="CENTER", next_=600),
        )
        for t in doc.meta.get("제목", []):
            w.p(t, st.para(align="CENTER", line=140), "headline", SIZE["press_title"])
        if doc.meta.get("부제"):
            rows = [{"paras": [(f"- {s.lstrip('- ').strip()}", st.para(align="LEFT", hang=round(SIZE['press_sub'] * PT), line=150),
                                 "gothic", SIZE["press_sub"], False) for s in doc.meta["부제"]],
                     "bf": st.border(None), "valign": "CENTER", "height": 1200 * len(doc.meta["부제"]) + 800,
                     "margin": 1000}]
            w.table([rows], [BODY_W], outer_para=st.para(align="CENTER", prev=600, next_=800))

    # --- 보고서 표지 --------------------------------------------------------
    elif doc.meta.get("제목"):
        for _ in range(6):
            w.blank(16)
        bf_title = st.border(None, "NONE", "NONE", "SOLID", "SOLID", width="0.12 mm",
                             top_width="0.7 mm", bottom_width="0.7 mm")
        paras = [(t, st.para(align="CENTER", line=150), "headline", SIZE["cover_title"], False)
                 for t in doc.meta["제목"]]
        paras += [(s, st.para(align="CENTER", line=150, prev=300), "myeongjo", SIZE["cover_sub"], False)
                  for s in doc.meta.get("부제", [])]
        w.table([[{"paras": paras, "bf": bf_title, "height": 6000, "vmargin": 1400}]], [BODY_W],
                outer_para=st.para(align="CENTER"))
        for _ in range(8):
            w.blank(16)
        if doc.meta.get("날짜"):
            w.p(doc.meta["날짜"], st.para(align="CENTER"), "myeongjo", SIZE["cover_date"])
        for _ in range(4):
            w.blank(16)
        if doc.meta.get("기관"):
            w.p(doc.meta["기관"], st.para(align="CENTER"), "headline", SIZE["cover_org"])
        w.blank(10, page_break=False)
        doc.meta["_after_cover"] = True

    # --- 본문 ----------------------------------------------------------------
    lines = doc.body
    i = 0
    pending_break = bool(doc.meta.get("_after_cover"))
    cur_level = 0
    h1_list = [ln.strip() for ln in lines if H1_RE.match(ln.strip())]

    def page_break_flag() -> bool:
        nonlocal pending_break
        f = pending_break
        pending_break = False
        return f

    while i < len(lines):
        line = lines[i].strip()
        i += 1
        if not line:
            continue

        if line in ("@쪽나눔", "@pagebreak"):
            pending_break = True
            continue

        if line == "@목차":
            w.p("목    차", st.para(align="CENTER", next_=1200), "headline", SIZE["toc_title"],
                page_break=page_break_flag())
            for h in h1_list:
                m = H1_RE.match(h)
                w.p(f"{m.group(1)}. {m.group(2)}", st.para(align="LEFT", left=round(BODY_W * 0.15), prev=500),
                    "myeongjo", SIZE["toc"])
            pending_break = True
            continue

        # 박스: [박스] ... [/박스]  또는 연속된 ◈ 줄
        if line in ("[박스]", "[요약]") or line.startswith("◈"):
            box_lines = []
            if line.startswith("◈"):
                box_lines.append(line)
                while i < len(lines) and lines[i].strip().startswith("◈"):
                    box_lines.append(lines[i].strip())
                    i += 1
            else:
                while i < len(lines) and lines[i].strip() not in ("[/박스]", "[/요약]"):
                    if lines[i].strip():
                        box_lines.append(lines[i].strip())
                    i += 1
                i += 1
            if pending_break:
                w.blank(1, page_break=page_break_flag())
            paras = []
            for bl in box_lines:
                bm = BULLET_RE.match(bl)
                if bl.startswith("◈"):
                    paras.append((bl, st.para(hang=round(SIZE["box"] * PT * 1.5), prev=200, line=150),
                                  "gothic", SIZE["box"], True))
                elif bm:
                    lv = LEVEL_OF[bm.group(1)]
                    paras.append((bl, st.para(left=LEVELS[min(lv, 4)]["left"] // 2, hang=LEVELS[min(lv, 4)]["hang"],
                                              prev=150, line=150), "gothic", SIZE["box"] - 1, False))
                else:
                    paras.append((bl, st.para(prev=150, line=150), "gothic", SIZE["box"] - 1, False))
            w.table([[{"paras": paras, "bf": st.border("#F2F2F2", width="0.4 mm"), "height": 1600 * len(paras),
                       "margin": 1100, "vmargin": 700}]],
                    [BODY_W], outer_para=st.para(align="CENTER", prev=400, next_=400))
            continue

        # 표 (마크다운 파이프)
        if line.startswith("|"):
            rows = [line]
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(lines[i].strip())
                i += 1
            if pending_break:
                w.blank(1, page_break=page_break_flag())
            cells = [[c.strip() for c in r.strip("|").split("|")] for r in rows
                     if not re.match(r"^\|\s*:?-{2,}", r)]
            ncol = max(len(r) for r in cells)
            cells = [r + [""] * (ncol - len(r)) for r in cells]
            widths = col_widths_for(cells, BODY_W)
            bf_head = st.border("#E7E6E6", "NONE", "NONE", "SOLID", "SOLID", top_width="0.4 mm")
            bf_body = st.border(None, "NONE", "NONE", "SOLID", "SOLID")
            bf_body_v = st.border(None, "SOLID", "NONE", "SOLID", "SOLID")
            trows = []
            for r, row in enumerate(cells):
                trow = []
                for c, txt in enumerate(row):
                    numeric = bool(re.fullmatch(r"[△▲\-+]?[\d,.]+%?p?", txt))
                    trow.append({
                        "text": txt, "head": r == 0,
                        "bf": bf_head if r == 0 else (bf_body_v if c > 0 else bf_body),
                        "bold": r == 0, "height": 1700,
                        "align": "CENTER" if (r == 0 or c == 0 or len(txt) <= 12) else ("RIGHT" if numeric else "LEFT"),
                    })
                trows.append(trow)
            w.table(trows, widths, outer_para=st.para(align="CENTER", prev=200, next_=300))
            continue

        # 대제목 Ⅰ.
        m = H1_RE.match(line)
        if m:
            bf = st.border(None, "NONE", "NONE", "NONE", "SOLID", width="0.12 mm", bottom_width="0.4 mm")
            outer = st.para(align="LEFT", prev=1400 if not pending_break else 0, next_=600, keep_next=True)
            if pending_break:
                w.blank(1, page_break=page_break_flag())
            w.table([[{"text": f"{m.group(1)}. {m.group(2)}", "bf": bf, "font": "headline", "size": SIZE["h1"],
                       "align": "LEFT", "height": 2600, "margin": 200}]], [BODY_W], outer_para=outer)
            cur_level = 0
            continue

        # 중제목: ## 1 현황  (숫자 박스 + 제목)
        m = H2_RE.match(line)
        if m:
            num_w = round(SIZE["h2"] * PT * 2.2)
            bf_num = st.border("#1F3864", width="0.12 mm")
            bf_tit = st.border(None, "NONE", "NONE", "NONE", "SOLID", bottom_width="0.12 mm")
            if pending_break:
                w.blank(1, page_break=page_break_flag())
            w.table([[{"text": m.group(1), "bf": bf_num, "font": "headline", "size": SIZE["h2"], "color": "#FFFFFF",
                       "height": 2000, "margin": 100},
                      {"text": m.group(2), "bf": bf_tit, "font": "headline", "size": SIZE["h2"],
                       "align": "LEFT", "height": 2000, "margin": 500}]],
                    [num_w, BODY_W - num_w],
                    outer_para=st.para(align="LEFT", prev=1000, next_=400, keep_next=True))
            cur_level = 0
            continue

        # 참고/붙임 라벨: @참고 1 제목 / @붙임 제목
        m = re.match(r"^@(참고|붙임|별첨)\s*(\d*)\s*(.*)$", line)
        if m:
            label = f"{m.group(1)}{m.group(2)}"
            lab_w = round(SIZE["h2"] * PT * (2.6 + 0.6 * len(m.group(2))))
            pending_break = True
            w.blank(1, page_break=page_break_flag())
            w.table([[{"text": label, "bf": st.border("#1F3864"), "font": "headline", "size": SIZE["h2"], "color": "#FFFFFF",
                       "height": 2200, "margin": 100},
                      {"text": m.group(3), "bf": st.border(None, "NONE", "NONE", "NONE", "SOLID",
                                                           bottom_width="0.4 mm"),
                       "font": "headline", "size": SIZE["h1"], "align": "LEFT", "height": 2200, "margin": 600}]],
                    [lab_w, BODY_W - lab_w], outer_para=st.para(align="LEFT", next_=600, keep_next=True))
            cur_level = 0
            continue

        pb = page_break_flag()

        # 가운데 소제목 < 제목 > / [ 제목 ]
        if CENTER_RE.match(line) and not line.startswith("[박스"):
            w.p(line, st.para(align="CENTER", prev=600, next_=200, keep_next=True), "gothic", SIZE["caption"],
                True, page_break=pb)
            continue

        # 단위 표기
        if re.match(r"^\(단위\s*[:：]", line):
            w.p(line, st.para(align="RIGHT", prev=200), "gothic", SIZE["unit"], page_break=pb)
            continue

        # 기호 위계
        m = BULLET_RE.match(line)
        if m:
            sym = m.group(1)
            lv = LEVEL_OF[sym]
            if sym == "○":
                sym = "ㅇ"
            spec = LEVELS[lv]
            w.p(f"{sym} {m.group(2)}", st.para(left=spec["left"], hang=spec["hang"], prev=spec["prev"]),
                "myeongjo", body_size, page_break=pb)
            cur_level = lv
            continue

        # 주석 * ** *** / ※ (상위 항목 글자 시작 위치에 맞춤, 중고딕 13pt)
        m = NOTE_RE.match(line)
        if m:
            mark = m.group(1)
            base_left = LEVELS[cur_level]["left"] + LEVELS[cur_level]["hang"] if cur_level else 0
            hang = round(SIZE["note"] * PT * (0.8 + 0.5 * (len(mark) - 1))) if mark != "※" else round(SIZE["note"] * PT * 1.4)
            w.p(f"{mark} {m.group(2)}", st.para(left=base_left, hang=hang, prev=60, line=140),
                "gothic", SIZE["note"], page_break=pb)
            continue

        # 결론/시사점 ⇒ ☞
        m = KEY_RE.match(line)
        if m:
            w.p(f"{m.group(1)} {m.group(2)}", st.para(hang=round(body_size * PT * 1.5), prev=800),
                "myeongjo", body_size, True, page_break=pb)
            continue

        # 보도자료 본문(서술형): 첫 줄 1자 들여쓰기
        if doc.kind == "press":
            w.p(line, st.para(indent=round(SIZE["press_body"] * PT), prev=600, line=170),
                "myeongjo", SIZE["press_body"], page_break=pb)
            continue

        # 기타 일반 문단
        w.p(line, st.para(prev=300), "myeongjo", body_size, page_break=pb)

    # --- 보도자료 담당자 표 ----------------------------------------------------
    if doc.kind == "press" and doc.meta.get("담당"):
        bf_h = st.border("#E7E6E6")
        bf = st.border(None)
        rows = []
        for k, c in enumerate(doc.meta["담당"]):
            parts = [x.strip() for x in c.split("|")]
            parts += [""] * (4 - len(parts))
            rows.append([
                {"text": "담당 부서" if k == 0 else "", "bf": bf_h, "bold": True, "size": SIZE["contact"], "height": 1500},
                {"text": parts[0], "bf": bf, "size": SIZE["contact"], "height": 1500},
                {"text": parts[1], "bf": bf_h, "bold": True, "size": SIZE["contact"], "height": 1500},
                {"text": parts[2], "bf": bf, "size": SIZE["contact"], "height": 1500},
                {"text": parts[3], "bf": bf, "size": SIZE["contact"], "height": 1500},
            ])
        ws = [0.14, 0.32, 0.12, 0.2, 0.22]
        widths = [round(BODY_W * x) for x in ws]
        widths[-1] += BODY_W - sum(widths)
        w.table(rows, widths, outer_para=st.para(align="CENTER", prev=1200))


def build(input_path: Path, output: Path, fonts: str, page_number: bool) -> None:
    text = input_path.read_text(encoding="utf-8")
    doc = parse_meta(text.splitlines())
    header = (BASE_DIR / "Contents" / "header.xml").read_text(encoding="utf-8")
    st = Styles(header, FONT_SETS[fonts])
    w = Writer(st, page_number=page_number)
    build_sections(doc, w)
    w.parts = [p for p in w.parts if p]
    section_xml = w.render()
    header_xml = st.render()

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / "doc"
        shutil.copytree(BASE_DIR, work)
        (work / "Contents" / "header.xml").write_text(header_xml, encoding="utf-8")
        (work / "Contents" / "section0.xml").write_text(section_xml, encoding="utf-8")
        title = " ".join(doc.meta.get("제목", [])) or input_path.stem
        hpf = (work / "Contents" / "content.hpf").read_text(encoding="utf-8")
        hpf = hpf.replace("<opf:title/>", f"<opf:title>{escape(title)}</opf:title>")
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        hpf = re.sub(r'(<opf:meta name="(?:CreatedDate|ModifiedDate)" content="text"/>)',
                     lambda mm: mm.group(1).replace("/>", f">{now}</opf:meta>"), hpf)
        (work / "Contents" / "content.hpf").write_text(hpf, encoding="utf-8")
        (work / "Preview" / "PrvText.txt").write_text(title[:200], encoding="utf-8")

        try:
            from lxml import etree
            for name in ("Contents/header.xml", "Contents/section0.xml", "Contents/content.hpf"):
                etree.parse(str(work / name))
        except ImportError:
            print("경고: lxml 미설치 — XML 검증 생략", file=sys.stderr)

        output.parent.mkdir(parents=True, exist_ok=True)
        files = sorted(p.relative_to(work).as_posix() for p in work.rglob("*") if p.is_file())
        with ZipFile(output, "w", ZIP_DEFLATED) as zf:
            zf.write(work / "mimetype", "mimetype", compress_type=ZIP_STORED)
            for rel in files:
                if rel != "mimetype":
                    zf.write(work / rel, rel, compress_type=ZIP_DEFLATED)
    print(f"생성 완료: {output}")


def main() -> None:
    ap = argparse.ArgumentParser(description="개조식 마크업 → 정부 보고서 서식 HWPX")
    ap.add_argument("input", type=Path, help="마크업 텍스트 파일(.txt/.md)")
    ap.add_argument("-o", "--output", type=Path, required=True, help="출력 .hwpx 경로")
    ap.add_argument("--fonts", choices=sorted(FONT_SETS), default="gov",
                    help="gov=휴먼명조/HY헤드라인M/HY중고딕(기본), hamchorom=함초롬 대체")
    ap.add_argument("--no-page-number", action="store_true", help="쪽 번호(- 1 -) 넣지 않음")
    a = ap.parse_args()
    if a.output.suffix.lower() != ".hwpx":
        sys.exit("출력 파일 확장자는 .hwpx 여야 합니다 (.hwp 바이너리는 생성 불가).")
    build(a.input, a.output, a.fonts, not a.no_page_number)


if __name__ == "__main__":
    main()
