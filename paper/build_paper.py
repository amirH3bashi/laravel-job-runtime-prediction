"""Render paper.md into an editable Word manuscript with figures, tables and page numbers."""

from __future__ import annotations

import pathlib
import re

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK, WD_LINE_SPACING, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

ROOT = pathlib.Path(__file__).parent
SRC = ROOT / "paper_filled.md"
if not SRC.exists():
    SRC = ROOT / "paper.md"
LOGO_CANDIDATES = [
    ROOT / "assets" / "logo_white.png",
    ROOT.parent / "proposal" / "assets" / "logo_white.png",
]
LOGO = next((p for p in LOGO_CANDIDATES if p.exists()), LOGO_CANDIDATES[0])
OUT = ROOT / "paper.docx"

BODY = "Times New Roman"
CODE = "Consolas"
INK = RGBColor(0x1B, 0x1B, 0x1B)
MUTED = RGBColor(0x55, 0x55, 0x55)
RULE = "D9D9D9"

TITLE = (
    "Predicting Job Runtime in Laravel Queues: Accuracy, Scheduling Benefits, and Inference Overhead"
)
SUBTITLE = ""
SHORT = "Predicting Job Runtime in Laravel Queues"

INLINE = re.compile(r"(\*\*.+?\*\*|`[^`]+`|\*[^*\n]+?\*|\\\*)")


def set_font(style, name=BODY, size=None, bold=None, italic=None, color=None):
    style.font.name = name
    rpr = style.element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    for attr in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
        rfonts.set(qn(attr), name)
    if size is not None:
        style.font.size = Pt(size)
    if bold is not None:
        style.font.bold = bold
    if italic is not None:
        style.font.italic = italic
    if color is not None:
        style.font.color.rgb = color


def shade(cell, fill):
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    tc_pr.append(shd)


def cell_margins(table, top=50, bottom=50, left=80, right=80):
    tbl_pr = table._tbl.tblPr
    mar = OxmlElement("w:tblCellMar")
    for side, val in (("top", top), ("left", left), ("bottom", bottom), ("right", right)):
        el = OxmlElement(f"w:{side}")
        el.set(qn("w:w"), str(val))
        el.set(qn("w:type"), "dxa")
        mar.append(el)
    tbl_pr.append(mar)


def bottom_border(paragraph, color=RULE, size=6):
    p_pr = paragraph._p.get_or_add_pPr()
    borders = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), str(size))
    bottom.set(qn("w:space"), "4")
    bottom.set(qn("w:color"), color)
    borders.append(bottom)
    p_pr.append(borders)


def field(paragraph, instruction):
    run = paragraph.add_run()
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = f" {instruction} "
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    run._r.append(begin)
    run._r.append(instr)
    run._r.append(end)


def add_runs(paragraph, text, size=None, color=None):
    for piece in INLINE.split(text):
        if not piece:
            continue
        if piece.startswith("**") and piece.endswith("**") and len(piece) > 4:
            run = paragraph.add_run(piece[2:-2])
            run.bold = True
        elif piece.startswith("`") and piece.endswith("`") and len(piece) > 2:
            run = paragraph.add_run(piece[1:-1])
            run.font.name = CODE
            run.font.size = Pt((size or 10.5) - 1)
        elif piece.startswith("*") and piece.endswith("*") and len(piece) > 2:
            run = paragraph.add_run(piece[1:-1])
            run.italic = True
        elif piece == "\\*":
            run = paragraph.add_run("*")
        else:
            run = paragraph.add_run(piece)
        if size:
            run.font.size = Pt(size)
        if color:
            run.font.color.rgb = color


def parse(text: str):
    lines = text.split("\n")
    blocks = []
    buf, bullets, numbers, table = [], [], [], []
    in_code = False
    code_buf: list[str] = []

    def flush():
        nonlocal buf, bullets, numbers, table
        if buf:
            blocks.append(("p", " ".join(x.strip() for x in buf)))
            buf = []
        if bullets:
            blocks.append(("ul", bullets))
            bullets = []
        if numbers:
            blocks.append(("ol", numbers))
            numbers = []
        if table:
            blocks.append(("table", table))
            table = []

    for raw in lines:
        line = raw.rstrip()
        s = line.strip()

        if s.startswith("```"):
            if in_code:
                blocks.append(("code", code_buf))
                code_buf = []
                in_code = False
            else:
                flush()
                in_code = True
            continue
        if in_code:
            code_buf.append(line)
            continue

        if s.startswith("|"):
            if buf or bullets or numbers:
                flush()
            cells = [c.strip() for c in s.strip("|").split("|")]
            if all(re.fullmatch(r":?-{2,}:?", c) for c in cells):
                continue
            table.append(cells)
            continue
        if table:
            blocks.append(("table", table))
            table = []

        if not s:
            flush()
            continue
        if re.fullmatch(r"-{3,}", s):
            flush()
            continue

        m = re.match(r"^!\[(.*?)\]\((.*?)\)", s)
        if m:
            flush()
            blocks.append(("fig", (m.group(1), m.group(2))))
            continue

        m = re.match(r"^(#{1,4})\s+(.*)$", s)
        if m:
            flush()
            blocks.append((f"h{len(m.group(1))}", m.group(2).strip()))
            continue

        if s.startswith("- "):
            if buf or numbers:
                flush()
            bullets.append(s[2:].strip())
            continue
        if re.match(r"^\d+\.\s+", s):
            if buf or bullets:
                flush()
            numbers.append(re.sub(r"^\d+\.\s+", "", s))
            continue

        if bullets or numbers:
            (bullets or numbers)[-1] += " " + s
            continue
        buf.append(s)

    flush()
    return blocks


def build():
    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Cm(21), Cm(29.7)
    sec.top_margin, sec.bottom_margin = Cm(2.3), Cm(2.2)
    sec.left_margin, sec.right_margin = Cm(2.4), Cm(2.4)
    sec.header_distance, sec.footer_distance = Cm(1.1), Cm(1.1)

    normal = doc.styles["Normal"]
    set_font(normal, size=10.5, color=INK)
    pf = normal.paragraph_format
    pf.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
    pf.line_spacing = 1.12
    pf.space_after = Pt(5)
    pf.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY

    for name, size, before, after in (("Heading 1", 13.5, 16, 6),
                                      ("Heading 2", 11.5, 12, 4),
                                      ("Heading 3", 10.5, 10, 3)):
        st = doc.styles[name]
        set_font(st, size=size, bold=True, color=INK)
        st.paragraph_format.space_before = Pt(before)
        st.paragraph_format.space_after = Pt(after)
        st.paragraph_format.keep_with_next = True
        st.paragraph_format.line_spacing = 1.05

    # ---- title block (no separate cover page: a manuscript starts with the title)
    if LOGO.exists():
        doc.add_picture(str(LOGO), width=Cm(2.0))
        doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER

    def centered(text, size, bold=False, italic=False, color=INK, before=0, after=0):
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_before = Pt(before)
        p.paragraph_format.space_after = Pt(after)
        r = p.add_run(text)
        r.bold, r.italic = bold, italic
        r.font.size = Pt(size)
        r.font.color.rgb = color

    centered("Imam Reza International University  ·  Department of Computer Engineering and Information Technology",
             8.5, color=MUTED, before=6, after=10)
    centered(TITLE, 17, bold=True, after=12)
    centered("Amirhosein Bagheri Sheshtamad, Ali Zahedi", 11, after=2)
    centered("402151018@imamreza.ac.ir · 402151051@imamreza.ac.ir", 8.5, color=MUTED, after=2)
    centered("Department of Computer Engineering and Information Technology, Imam Reza International University, Mashhad, Iran",
             9, color=MUTED, after=14)

    rule = doc.add_paragraph()
    rule.paragraph_format.space_after = Pt(12)
    bottom_border(rule, "BFBFBF", 8)

    sec.different_first_page_header_footer = True
    header = sec.header.paragraphs[0]
    header.paragraph_format.tab_stops.add_tab_stop(Cm(16.2), WD_TAB_ALIGNMENT.RIGHT)
    r = header.add_run(SHORT)
    r.font.size = Pt(8)
    r.font.color.rgb = MUTED
    header.add_run("\t")
    bottom_border(header, RULE, 4)

    footer = sec.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for text in ("Page ",):
        r = footer.add_run(text)
        r.font.size = Pt(8)
        r.font.color.rgb = MUTED
    field(footer, "PAGE")
    r = footer.add_run(" of ")
    r.font.size = Pt(8)
    r.font.color.rgb = MUTED
    field(footer, "NUMPAGES")

    fig_no = 0
    blocks = parse(SRC.read_text(encoding="utf-8"))
    in_refs = False

    for kind, payload in blocks:
        if kind == "h1":
            in_refs = payload.strip().lower().endswith("references")
            doc.add_heading(payload, level=1)
            continue
        if kind == "h2":
            doc.add_heading(payload, level=2)
            continue
        if kind == "h3":
            doc.add_heading(payload, level=3)
            continue

        if kind == "code":
            for i, code_line in enumerate(payload):
                p = doc.add_paragraph()
                pf = p.paragraph_format
                pf.space_before = Pt(5) if i == 0 else Pt(0)
                pf.space_after = Pt(1) if i == len(payload) - 1 else Pt(0)
                pf.line_spacing = 1.0
                pf.left_indent = Cm(0.35)
                pf.keep_with_next = i < len(payload) - 1
                p.alignment = WD_ALIGN_PARAGRAPH.LEFT
                run = p.add_run(code_line if code_line else " ")
                run.font.name = CODE
                run.font.size = Pt(8)
                p_pr = p._p.get_or_add_pPr()
                shd = OxmlElement("w:shd")
                shd.set(qn("w:val"), "clear")
                shd.set(qn("w:color"), "auto")
                shd.set(qn("w:fill"), "F5F6F7")
                p_pr.append(shd)
            continue

        if kind == "p":
            if payload.startswith("[[TABLE "):
                m = re.match(r"\[\[TABLE (\d+): (.*?)\]\]$", payload)
                if m:
                    cap = doc.add_paragraph()
                    cap.paragraph_format.keep_with_next = True
                    cap.paragraph_format.space_before = Pt(8)
                    cap.paragraph_format.space_after = Pt(4)
                    r1 = cap.add_run(f"Table {m.group(1)}. ")
                    r1.bold = True
                    r1.font.size = Pt(8.5)
                    r2 = cap.add_run(m.group(2))
                    r2.font.size = Pt(8.5)
                    continue
            p = doc.add_paragraph()
            add_runs(p, payload)
            continue

        if kind == "ul":
            for item in payload:
                p = doc.add_paragraph(style="List Bullet")
                p.paragraph_format.space_after = Pt(2)
                p.paragraph_format.left_indent = Cm(0.7)
                add_runs(p, item)
            continue

        if kind == "ol":
            indent = Cm(0.8)
            for i, item in enumerate(payload, 1):
                p = doc.add_paragraph()
                p.paragraph_format.left_indent = indent
                p.paragraph_format.first_line_indent = -indent
                p.paragraph_format.tab_stops.add_tab_stop(indent, WD_TAB_ALIGNMENT.LEFT)
                p.paragraph_format.space_after = Pt(3 if in_refs else 2)
                p.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.LEFT
                num = p.add_run(f"{i}.\t")
                num.font.size = Pt(8.8 if in_refs else 10.5)
                add_runs(p, item, size=8.8 if in_refs else None)
            continue

        if kind == "fig":
            caption, path = payload
            img = (ROOT / path).resolve()
            fig_no += 1
            if img.exists():
                doc.add_picture(str(img), width=Cm(14.2))
                doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
            cap = doc.add_paragraph()
            cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
            cap.paragraph_format.space_after = Pt(10)
            r = cap.add_run(f"Figure {fig_no}. ")
            r.bold = True
            r.font.size = Pt(8.5)
            r2 = cap.add_run(caption)
            r2.font.size = Pt(8.5)
            r2.italic = True
            continue

        if kind == "table":
            rows = payload
            cols = len(rows[0])
            if doc.paragraphs:
                doc.paragraphs[-1].paragraph_format.keep_with_next = True
            t = doc.add_table(rows=len(rows), cols=cols)
            t.style = "Table Grid"
            t.alignment = WD_TABLE_ALIGNMENT.CENTER
            t.autofit = False
            cell_margins(t)

            tr_pr = t.rows[0]._tr.get_or_add_trPr()
            hdr = OxmlElement("w:tblHeader")
            hdr.set(qn("w:val"), "true")
            tr_pr.append(hdr)

            text_width = 16.2
            weights = []
            for c in range(cols):
                longest = max(len(row[c]) if c < len(row) else 0 for row in rows)
                weights.append(max(longest, 6) ** 0.8)
            total = sum(weights)
            widths = [max(1.5, text_width * w / total) for w in weights]
            scale = text_width / sum(widths)
            widths = [w * scale for w in widths]

            for ri, row in enumerate(rows):
                for ci in range(cols):
                    cell = t.cell(ri, ci)
                    cell.width = Cm(widths[ci])
                    para = cell.paragraphs[0]
                    para.paragraph_format.space_after = Pt(1)
                    para.paragraph_format.line_spacing = 1.0
                    para.alignment = WD_ALIGN_PARAGRAPH.LEFT
                    add_runs(para, row[ci] if ci < len(row) else "", size=8.6)
                    if ri == 0:
                        shade(cell, "F2F3F5")
                        for run in para.runs:
                            run.bold = True
            for row in t.rows:
                for ci, cell in enumerate(row.cells):
                    cell.width = Cm(widths[ci])

            # keep rows of a short table together instead of splitting it across pages
            if len(t.rows) <= 9:
                for ri, row in enumerate(t.rows):
                    if ri < len(t.rows) - 1:
                        for cell in row.cells:
                            for para in cell.paragraphs:
                                para.paragraph_format.keep_with_next = True
            spacer = doc.add_paragraph()
            spacer.paragraph_format.space_after = Pt(2)
            continue

    doc.core_properties.title = f"{TITLE}: {SUBTITLE}"
    doc.core_properties.author = "Amirhosein Bagheri Sheshtamad; Ali Zahedi"
    doc.core_properties.subject = "Empirical study of job runtime prediction in Laravel queues"
    doc.save(OUT)
    print(f"wrote {OUT} ({OUT.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    build()
