"""Read an editable ruled grid with the two native readers used for Excel."""

from bisect import bisect_right
from collections import defaultdict
from contextlib import closing
from pathlib import Path

from docx import Document
import pdfplumber
import pypdfium2 as pdfium
from pypdf import PdfReader

from model import Rejected
from verified_prose import font_style
from verified_table import write_verified_table
from ordinary_fonts import check_page_fonts
from ordinary_tables import checked_page, ordinary_grid


def border_width(page, xs, ys):
    widths = []
    for edge in page.lines + page.rects:
        x, y = (edge["x0"] + edge["x1"]) / 2, (edge["top"] + edge["bottom"]) / 2
        vertical = edge["width"] <= 2 and any(abs(x - pos) <= 1 for pos in xs)
        horizontal = edge["height"] <= 2 and any(abs(y - pos) <= 1 for pos in ys)
        if not vertical and not horizontal:
            raise ValueError("A printed graphic or fill lies outside the ruled grid.")
        if edge["object_type"] == "line":
            if not edge.get("stroke") or edge.get("dash") not in (
                None,
                ([], 0),
                ([], 0.0),
            ):
                raise ValueError("The border style needs review.")
            width = edge["linewidth"] or 1
            color = edge["stroking_color"]
        else:
            width = min(edge["width"], edge["height"])
            color = edge["non_stroking_color"]
        if color not in (0, (0,), (0, 0, 0)) or not 0.125 <= width <= 4:
            raise ValueError("The border colour or width needs review.")
        widths.append(width)
    if not widths or max(widths) - min(widths) > 0.125:
        raise ValueError("Grid borders have different widths.")
    return sum(widths) / len(widths)


def convert_table(source, destination, temporary, cancel=None):
    reader = PdfReader(source, strict=True)
    if len(reader.pages) != 1 or any(
        key in reader.trailer["/Root"]
        for key in ("/AcroForm", "/AA", "/OCProperties", "/OpenAction", "/Names")
    ):
        return None
    with pdfplumber.open(source) as pages, pdfium.PdfDocument(source) as document:
        page = pages.pages[0]
        if not (page.lines or page.rects):
            return None
        try:
            table, xs, ys = ordinary_grid(page)
            check_page_fonts(reader.pages[0], set())
            with closing(document[0]) as native:
                verified = checked_page(page, native, table, xs, ys)
            width = border_width(page, xs, ys)
            indexed = defaultdict(list)
            outside = defaultdict(list)
            for glyph in page.chars:
                if not glyph["text"].strip():
                    continue
                i = bisect_right(ys, (glyph["top"] + glyph["bottom"]) / 2) - 1
                j = bisect_right(xs, (glyph["x0"] + glyph["x1"]) / 2) - 1
                if not 0 <= i < len(ys) - 1 or not 0 <= j < len(xs) - 1:
                    if glyph["bottom"] <= ys[0]:
                        outside["heading"].append(glyph)
                    elif glyph["top"] >= ys[-1]:
                        outside["footer"].append(glyph)
                    else:
                        raise ValueError("Text beside the printed grid needs review.")
                    continue
                indexed[i, j].append(glyph)
            cells = []
            for value in verified["cells"]:
                i, j, text = value["r"], value["c"], value["text"]
                glyphs = indexed[i, j]
                if not glyphs:
                    if text:
                        raise ValueError("Cell contents disagree.")
                    cells.append(
                        dict(
                            text="",
                            family="Arial",
                            bold=False,
                            size=8,
                            x=xs[j],
                            baseline=(ys[i] + ys[i + 1]) / 2,
                        )
                    )
                    continue
                styles = {font_style(g) for g in glyphs}
                baselines = [page.height - g["matrix"][5] for g in glyphs]
                if len(styles) != 1 or max(baselines) - min(baselines) > 0.5:
                    raise ValueError("Mixed typography in a printed cell needs review.")
                family, size, bold, italic, color = styles.pop()
                if italic or color != (0, 0, 0):
                    raise ValueError("Cell emphasis or colour needs review.")
                cells.append(
                    dict(
                        text=text,
                        family=family,
                        bold=bold,
                        size=size,
                        x=min(g["x0"] for g in glyphs),
                        baseline=baselines[0],
                    )
                )
            context = {}
            with (
                closing(document[0]) as native,
                closing(native.get_textpage()) as textpage,
            ):
                for role, glyphs in outside.items():
                    first = min(glyphs, key=lambda g: g["x0"])
                    styles = {font_style(g) for g in glyphs}
                    baselines = [page.height - g["matrix"][5] for g in glyphs]
                    if len(styles) != 1 or max(baselines) - min(baselines) > 0.5:
                        raise ValueError(
                            "Mixed heading or footer typography needs review."
                        )
                    family, size, bold, italic, color = styles.pop()
                    if color != (0, 0, 0):
                        raise ValueError("Coloured heading or footer needs review.")
                    top, bottom = (
                        (0, ys[0]) if role == "heading" else (ys[-1], page.height)
                    )
                    text = textpage.get_text_bounded(
                        0, page.height - bottom, page.width, page.height - top
                    ).strip()
                    expected = "".join(
                        g["text"] for g in sorted(glyphs, key=lambda g: g["x0"])
                    )
                    if not text or "\n" in text or "".join(text.split()) != expected:
                        raise ValueError("Readers disagree on text outside the grid.")
                    context[role] = dict(
                        text=text,
                        family=family,
                        bold=bold,
                        italic=italic,
                        size=size,
                        x=first["x0"],
                        baseline=baselines[0],
                    )
            result = Path(temporary) / "ruled.docx"
            write_verified_table(
                page.width, page.height, xs, ys, cells, width, result, **context
            )
        except ValueError as error:
            raise Rejected("This table needs review. " + str(error)) from error
    actual = [
        cell.text for row in Document(result).tables[0].rows for cell in row.cells
    ]
    if actual != [v["text"] for v in cells]:
        raise Rejected("The editable cells disagree with their source.")
    if cancel and cancel.exists():
        raise Rejected("Conversion cancelled.")
    result.replace(destination)
    return dict(
        schema=2, engine="verified-table", tables=1, images=0, pages=1, warnings=[]
    )
