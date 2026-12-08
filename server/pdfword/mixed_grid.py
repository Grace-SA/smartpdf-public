"""Reconstruct a single ruled grid and its surrounding paragraphs from checked regions."""

from contextlib import closing
from pathlib import Path
import os

from docx import Document
from docx.enum.table import WD_ROW_HEIGHT_RULE
from docx.shared import Pt, RGBColor
import pdfplumber
import pypdfium2 as pdfium
from pypdf import PdfReader

from model import Rejected
from exporter import mark
from verified_prose import font_style
from verified_table import element
from ordinary_fonts import check_page_fonts
from ordinary_tables import visible_print


def compact(text):
    return "".join(text.split())


def text_lines(page, tp, box):
    l, t, r, b = box
    crop = page.crop(box)
    result = []
    check = tp.get_text_bounded(l, page.height - b, r, page.height - t)
    original_lines = [ln.strip() for ln in check.splitlines() if ln.strip()]
    extracted = crop.extract_text_lines()
    if len(extracted) != len(original_lines):
        raise Rejected("The readers disagree on printed line boundaries.")
    for line, text in zip(extracted, original_lines):
        chars = line["chars"]
        baseline = page.height - chars[0]["matrix"][5]
        if any(
            not c["upright"] or abs(page.height - c["matrix"][5] - baseline) > 0.6
            for c in chars
        ):
            raise Rejected("A table line contains overlapping or rotated text.")
        if not text.isprintable() or compact(text) != "".join(
            c["text"] for c in chars if c["text"].strip()
        ):
            raise Rejected("The printed glyphs and line text disagree.")
        # Use literal spaces from the printed text objects. PDF line clustering
        # can accidentally insert spaces between tightly kerned characters.
        glyphs = iter(c for c in chars if c["text"].strip())
        positions = [c for c in chars if c["text"].strip()]
        cursor = 0
        stops = []
        runs = []
        for char in text:
            if not char.isspace():
                glyph = next(glyphs)
                cursor += 1
                if glyph["text"] != char:
                    raise Rejected("Printed character alignment requires review.")
                style = font_style(glyph)
            elif runs:
                style = runs[-1][1]
                if (
                    char == " "
                    and cursor < len(positions)
                    and positions[cursor]["x0"] - positions[cursor - 1]["x1"]
                    > max(4, style[1] * 0.65)
                ):
                    char = "\t"
                    if not stops or stops[-1] != positions[cursor]["x0"]:
                        stops.append(positions[cursor]["x0"])
                    else:
                        continue
            else:
                raise Rejected("The line starts with ambiguous whitespace.")
            if not runs or runs[-1][1] != style:
                runs.append(["", style])
            runs[-1][0] += char
        result.append(
            dict(
                text="".join(v[0] for v in runs),
                stops=stops,
                x=line["x0"],
                baseline=baseline,
                runs=runs,
                size=max(st[1] for _, st in runs),
            )
        )
    check = tp.get_text_bounded(l, page.height - b, r, page.height - t)
    if compact(check) != compact("".join(l["text"] for l in result)):
        raise Rejected("Independent readers disagree on a printed region.")
    return result


def paragraph(para, line):
    fmt = para.paragraph_format
    fmt.space_before = fmt.space_after = Pt(0)
    fmt.line_spacing = Pt(line["size"] * 1.2)
    fmt.keep_with_next = fmt.keep_together = fmt.widow_control = False
    for literal, (family, size, bold, italic, color) in line["runs"]:
        run = para.add_run(literal)
        run.font.name, run.font.size = family, Pt(size)
        run.bold, run.italic = bold, italic
        run.font.color.rgb = RGBColor(*color)
    return fmt


def outside_line(doc, line, page_width):
    para = doc.add_paragraph()
    fmt = paragraph(para, line)
    for stop in line["stops"]:
        fmt.tab_stops.add_tab_stop(Pt(stop - line["x"]))
    y = line["baseline"] - 0.97 * line["size"]
    para._p.get_or_add_pPr().append(
        element(
            "framePr",
            wrap="none",
            hAnchor="page",
            vAnchor="page",
            x=round(line["x"] * 20),
            y=round(y * 20),
            w=round((page_width - line["x"]) * 20),
            hRule="auto",
            hSpace=0,
            vSpace=0,
        )
    )
    return para


def build(page, table, grid, above, below, width):
    doc = Document()
    doc.core_properties.author = doc.core_properties.last_modified_by = "Smart PDF"
    for key, rel in list(doc.part.package.rels.items()):
        if rel.reltype.endswith("/thumbnail"):
            del doc.part.package.rels[key]
    left, top, right, bottom = table.bbox
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Pt(page.width), Pt(page.height)
    sec.top_margin, sec.left_margin = Pt(top), Pt(left)
    sec.bottom_margin = sec.right_margin = Pt(0)
    sec.header_distance = sec.footer_distance = Pt(0)
    for line in above:
        outside_line(doc, line, page.width)
    rows, cols = len(grid), len(grid[0])
    tab = doc.add_table(rows, cols)
    tab.autofit = False
    tab._tbl.tblPr.append(element("tblCellMar"))
    borders = element("tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        borders.append(
            element(edge, val="single", sz=max(1, round(width * 8)), color="000000")
        )
    tab._tbl.tblPr.append(borders)
    for j, col in enumerate(tab.columns):
        a, _, b, _ = table.rows[0].cells[j]
        col.width = Pt(b - a)
        for cell in col.cells:
            cell.width = col.width
    for i, row in enumerate(tab.rows):
        _, t, _, b = table.rows[i].bbox
        row.height, row.height_rule = Pt(b - t), WD_ROW_HEIGHT_RULE.EXACTLY
        for j, cell in enumerate(row.cells):
            lines = grid[i][j]
            x, y, r, end = table.rows[i].cells[j]
            margin = element("tcMar")
            for edge in ("left", "top", "right", "bottom"):
                margin.append(element(edge, w=0, type="dxa"))
            cell._tc.get_or_add_tcPr().append(margin)
            previous_bottom = y
            for k, line in enumerate(lines):
                para = cell.paragraphs[0] if k == 0 else cell.add_paragraph()
                fmt = paragraph(para, line)
                for stop in line["stops"]:
                    fmt.tab_stops.add_tab_stop(Pt(stop - x))
                advance = line["baseline"] + line["size"] * 0.23 - previous_bottom
                if advance <= 0:
                    raise Rejected("The native table lines overlap.")
                spacing = min(advance, 1.2 * line["size"])
                fmt.line_spacing = Pt(spacing)
                fmt.space_before = Pt(advance - spacing)
                fmt.left_indent = Pt(max(0, line["x"] - x))
                previous_bottom += spacing + fmt.space_before.pt
    for line in below:
        outside_line(doc, line, page.width)
    mark(doc.paragraphs[0] if above else tab.cell(0, 0).paragraphs[0], 0)
    return doc


def convert_mixed_grid(source, destination, temp, cancel):
    reader = PdfReader(source, strict=True)
    if len(reader.pages) != 1 or any(
        k in reader.trailer["/Root"]
        for k in ("/AcroForm", "/AA", "/OCProperties", "/OpenAction", "/Names")
    ):
        return None
    pg = reader.pages[0]
    if pg.get("/Annots") or pg.get("/AA") or pg.get("/Rotate", 0):
        return None
    with (
        pdfplumber.open(source) as raw,
        pdfium.PdfDocument(source) as pdf,
        closing(pdf[0]) as native,
        closing(native.get_textpage()) as tp,
    ):
        page = raw.pages[0]
        if page.images or page.curves or not page.rects or page.lines:
            return None
        tables = page.find_tables()
        if len(tables) != 1:
            return None
        table = tables[0]
        rows = table.rows
        if not (
            2 <= len(rows) <= 150
            and 2 <= len(rows[0].cells) <= 32
            and len(rows) * len(rows[0].cells) <= 800
        ):
            return None
        if any(not c for row in rows for c in row.cells):
            return None
        columns = [(c[0], c[2]) for c in rows[0].cells]
        if any([(c[0], c[2]) for c in row.cells] != columns for row in rows):
            return None
        xs = [v[0] for v in columns] + [columns[-1][1]]
        ys = [row.bbox[1] for row in rows] + [rows[-1].bbox[3]]
        sizes = []
        for rect in page.rects:
            w, h = rect["width"], rect["height"]
            if (
                rect["stroke"]
                or not rect["fill"]
                or rect["non_stroking_color"] not in (0, (0,), (0, 0, 0))
            ):
                return None
            center_x = (rect["x0"] + rect["x1"]) / 2
            center_y = (rect["top"] + rect["bottom"]) / 2
            horizontal = h <= 2 and any(abs(center_y - y) <= 0.25 for y in ys)
            vertical = w <= 2 and any(abs(center_x - x) <= 0.25 for x in xs)
            if (
                not (horizontal or vertical)
                or rect["x0"] < xs[0] - 1
                or rect["x1"] > xs[-1] + 1
                or rect["top"] < ys[0] - 1
                or rect["bottom"] > ys[-1] + 1
            ):
                return None
            sizes.append(min(w, h))
        if min(sizes) < 0.125 or max(sizes) - min(sizes) > 0.125:
            return None
        try:
            check_page_fonts(
                pg, set(), identity_reference=os.environ.get("PDFWORD_REFERENCE_GLYPHS")
            )
            visible_print(native)
        except ValueError as exc:
            raise Rejected(str(exc)) from exc
        above = text_lines(page, tp, (0, 0, page.width, ys[0])) if ys[0] > 0 else []
        below = (
            text_lines(page, tp, (0, ys[-1], page.width, page.height))
            if ys[-1] < page.height
            else []
        )
        for l, r in [(0, xs[0]), (xs[-1], page.width)]:
            if (
                r > l
                and tp.get_text_bounded(
                    l, page.height - ys[-1], r, page.height - ys[0]
                ).strip()
            ):
                raise Rejected("The table has a separate side column.")
        grid = []
        for row in rows:
            if cancel and cancel.exists():
                raise Rejected("Conversion cancelled.")
            grid.append([text_lines(page, tp, box) for box in row.cells])
        if not any(len(cell) > 1 for row in grid for cell in row):
            return None
        result = build(page, table, grid, above, below, sum(sizes) / len(sizes))
        output = Path(temp) / "mixed-grid-result.docx"
        result.save(output)
        saved = Document(output)
        if [[c.text for c in row.cells] for row in saved.tables[0].rows] != [
            ["\n".join(l["text"] for l in cell) for cell in row] for row in grid
        ]:
            raise Rejected("The editable table text could not be verified.")
        if [p.text for p in saved.paragraphs] != [l["text"] for l in above + below]:
            raise Rejected("The text outside the table could not be verified.")
        output.replace(destination)
    return dict(
        schema=2,
        engine="mixed-grid-review",
        pages=1,
        images=0,
        tables=1,
        warnings=[
            "Native layout review copy. Compare the multiline table, spacing and page layout against the source."
        ],
    )
