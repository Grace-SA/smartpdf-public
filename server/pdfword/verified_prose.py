"""Build editable native prose paragraphs while preserving their printed baselines."""

from contextlib import closing
from collections import defaultdict
from pathlib import Path
import re
import os
import sys

import pdfplumber
import pypdfium2 as pdfium
from docx import Document
from docx.enum.section import WD_SECTION_START
from docx.shared import Pt, RGBColor
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from pypdf import PdfReader

from exporter import mark

# Reuse the font and printed-ink checks of the released native Excel engine.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pdf-to-excel"))
from ordinary_fonts import check_page_fonts
from ordinary_tables import visible_print


class NeedsReview(ValueError):
    pass


def font_style(c, stroke_bands=()):
    name = c["fontname"].split("+")[-1].lower()
    if any(n in name for n in ("helvetica", "arial", "liberationsans")):
        family = "Arial"
    elif any(n in name for n in ("times", "liberationserif")):
        family = "Times New Roman"
    elif any(n in name for n in ("courier", "liberationmono")):
        family = "Courier New"
    elif name == "symbolmt" and c["text"] in {"•", "−"}:
        # Word's legacy Symbol face maps typed text through a private encoding.
        # Preserve the verified Unicode glyph in a Unicode-capable Office face.
        family = "Times New Roman"
    elif name in ("tahoma", "tahoma-bold"):
        family = "Tahoma"
    elif name in ("calibri", "calibri-bold", "calibri-italic", "calibri-bolditalic"):
        family = "Calibri"
    elif name in ("simsun", "simsun-regular"):
        family = "SimSun"
    else:
        raise NeedsReview("The original font has no verified Word equivalent.")
    color = c["non_stroking_color"] or (0,)
    if isinstance(color, (float, int)):
        color = (color,)
    if len(color) == 1:
        color = color * 3
    if len(color) != 3 or any(v < 0 or v > 1 for v in color):
        raise NeedsReview("The source colour is unsupported.")
    a, _, _, d, _, baseline = c["matrix"]
    midpoint = (c["x0"] + c["x1"]) / 2
    stroked = any(
        left <= midpoint <= right and abs(y - baseline) <= 0.05
        for left, right, y in stroke_bands
    )
    size = c["size"]
    if stroked and d and 0.95 <= abs(a / d) <= 1.05:
        size *= abs(a / d)
    return (
        family,
        round(size * 2) / 2,
        stroked or "bold" in name,
        any(n in name for n in ("italic", "oblique")),
        tuple(round(v * 255) for v in color),
    )


def uniform_tracking(gaps):
    """Return Word character spacing in twips for a consistent PDF adjustment."""
    if len(gaps) < 2 or abs(sum(gaps)) < 0.5:
        return 0
    units = round(20 * sum(gaps) / len(gaps))
    if abs(units) > 15 or any(abs(gap - units / 20) > 0.16 for gap in gaps):
        return 0
    return units


def check_text_resources(container, seen_fonts, depth=0, visited=None):
    if depth > 12:
        raise NeedsReview("The document contains deeply nested resources.")
    if visited is None:
        visited = set()
    if id(container) in visited:
        return
    visited.add(id(container))
    resources = container.get("/Resources")
    if not resources:
        raise NeedsReview("Inherited form resources require separate verification.")
    resources = resources.get_object()
    if resources.get("/Font"):
        check_page_fonts(container, seen_fonts, identity_reference=os.environ.get("PDFWORD_REFERENCE_GLYPHS"))
    external = resources.get("/XObject")
    if external:
        for reference in external.get_object().values():
            child = reference.get_object()
            if child.get("/Subtype") != "/Form" or any(key in child for key in ("/OC", "/Group", "/SMask")):
                raise NeedsReview("Non-text artwork or transparency needs review.")
            check_text_resources(child, seen_fonts, depth + 1, visited)


def source_pages(path):
    reader = PdfReader(path, strict=True)
    if reader.is_encrypted or not 1 <= len(reader.pages) <= 200:
        raise NeedsReview("Choose an unlocked PDF with 1 to 200 pages.")
    root = reader.trailer["/Root"]
    if any(
        k in root
        for k in ("/AcroForm", "/AA", "/OCProperties", "/OpenAction", "/Names")
    ):
        raise NeedsReview("This document contains interactive or layered content.")
    pages = []
    seen = set()
    with pdfplumber.open(path) as document, pdfium.PdfDocument(path) as original:
        for i, page in enumerate(document.pages):
            ref = reader.pages[i]
            if ref.get("/Annots") or ref.get("/AA"):
                raise NeedsReview("The page contains annotations or actions.")
            with closing(original[i]) as native:
                forms = any(obj.type == pdfium.raw.FPDF_PAGEOBJ_FORM for obj in native.get_objects())
                if forms:
                    check_text_resources(ref, seen)
                else:
                    check_page_fonts(ref, seen, identity_reference=os.environ.get("PDFWORD_REFERENCE_GLYPHS"))
                if (
                    native.get_rotation()
                    or not all(72 <= x <= 1584 for x in native.get_size())
                    or any(
                        abs(a - b) > 0.05
                        for a, b in zip(
                            native.get_bbox(), (0, 0, page.width, page.height)
                        )
                    )
                    or any(
                        o.type not in (pdfium.raw.FPDF_PAGEOBJ_TEXT, pdfium.raw.FPDF_PAGEOBJ_FORM)
                        for o in native.get_objects()
                    )
                ):
                    raise NeedsReview(
                        "This page requires a separate layout or scan review."
                    )
                if not 0 < len(page.chars) <= 25000:
                    raise NeedsReview("No supported amount of visible text was found.")
                visible_print(native, text_forms=forms)
                stroke_bands = []
                for obj in native.get_objects():
                    if obj.type == pdfium.raw.FPDF_PAGEOBJ_TEXT and pdfium.raw.FPDFTextObj_GetTextRenderMode(obj) == 2:
                        left, _, right, _ = obj.get_bounds()
                        stroke_bands.append((left, right, obj.get_matrix().f))
                with closing(native.get_textpage()) as tp:
                    other = tp.get_text_bounded()
            lines = []
            spaces = defaultdict(list)
            for glyph in page.chars:
                if glyph["text"] == " ":
                    spaces[round(glyph["matrix"][5], 1)].append(glyph)
            for line in page.extract_text_lines():
                chars = line["chars"]
                baselines = [page.height - c["matrix"][5] for c in chars]
                if max(baselines) - min(baselines) > 0.75:
                    raise NeedsReview("The line has multiple baselines.")
                runs = []
                tabs = []
                gaps = []
                prev = None
                for c in chars:
                    matrix = c["matrix"]
                    if (
                        not c["upright"]
                        or abs(matrix[1]) + abs(matrix[2]) > 0.002
                        or not c["text"].isprintable()
                    ):
                        raise NeedsReview("Text direction or encoding is ambiguous.")
                    style = font_style(c, stroke_bands)
                    if prev:
                        gap = c["x0"] - prev["x1"]
                        marks = [
                            sp
                            for sp in spaces[round(matrix[5], 1)]
                            if prev["x1"] < (sp["x0"] + sp["x1"]) / 2 < c["x0"]
                        ]
                        if prev["text"].strip() and c["text"].strip() and gap <= style[1] * 0.20:
                            gaps.append(gap)
                        bullet_gap = prev["text"] in {"•", "◦"} and gap > style[1] * 0.55
                        if bullet_gap or gap > max(10, style[1] * 1.15):
                            prefix = "".join(run[0] for run in runs).strip()
                            if tabs or not re.fullmatch(r"(?:[A-Za-z]|[0-9]{1,3}|[IVXLCDMivxlcdm]{2,8})[.)]|[•◦]", prefix):
                                raise NeedsReview("The line has separate columns.")
                            # A measured tab keeps the list label aligned with the
                            # original heading without guessing a number of spaces.
                            tabs.append(c["x0"])
                            runs[-1][0] += "\t"
                        elif (marks or gap > style[1] * 0.20) and not (
                            prev["text"].isspace() or c["text"].isspace()
                        ):
                            # Preserve each explicit printed space, including its font.
                            # A visual word gap without a space glyph contributes one.
                            marks.sort(key=lambda mark: mark["x0"])
                            styles = [font_style(mark, stroke_bands) for mark in marks]
                            for space_style in styles or [runs[-1][1]]:
                                if runs[-1][1] != space_style:
                                    runs.append(["", space_style])
                                runs[-1][0] += " "
                    if not runs or runs[-1][1] != style:
                        runs.append(["", style])
                    runs[-1][0] += c["text"]
                    prev = c
                text = "".join(r[0] for r in runs)
                if re.sub(r"[ \t]+", " ", text) != line["text"]:
                    raise NeedsReview("Readers disagree on words or spacing.")
                lines.append(
                    dict(
                        text=text,
                        runs=runs,
                        tabs=tabs,
                        x=line["x0"],
                        right=line["x1"],
                        tracking=uniform_tracking(gaps) if len(runs) == 1 else 0,
                        baseline=baselines[0],
                        size=max(r[1][1] for r in runs),
                    )
                )
            if not lines or re.sub(r"\s+", "", other) != "".join(
                "".join(l["text"].split()) for l in lines
            ):
                raise NeedsReview("The original reading order could not be confirmed.")
            if any(
                b["baseline"] - a["baseline"] < min(a["size"], b["size"]) * 0.85
                for a, b in zip(lines, lines[1:])
            ):
                raise NeedsReview("The original text lines overlap.")
            pages.append(dict(width=page.width, height=page.height, lines=lines))
            page.close()
    return pages


def write_prose(pages, destination):
    doc = Document()
    for key, relation in list(doc.part.package.rels.items()):
        if relation.reltype.endswith("/thumbnail"):
            del doc.part.package.rels[key]
    doc.core_properties.author = "Smart PDF"
    doc.core_properties.last_modified_by = "Smart PDF"
    normal = doc.styles["Normal"]
    normal.paragraph_format.space_after = Pt(0)
    for index, page in enumerate(pages):
        section = (
            doc.add_section(WD_SECTION_START.NEW_PAGE) if index else doc.sections[0]
        )
        section.page_width = Pt(page["width"])
        section.page_height = Pt(page["height"])
        section.header_distance = section.footer_distance = Pt(0)
        section.top_margin = section.left_margin = section.bottom_margin = (
            section.right_margin
        ) = Pt(0)
        previous = None
        emitted_bottom = 0.0
        paragraph_spacing = 0.0
        for line in page["lines"]:
            measure = line["size"]
            bottom = line["baseline"] + 0.23 * measure
            # Word places the baseline relative to the bottom of an exact line.
            # Use the source baseline advance for tight leading to avoid drift.
            advance = bottom - emitted_bottom
            spacing = min(measure * 1.2, advance)
            continuation = (
                previous is not None
                and not line.get("tabs") and not previous.get("tabs")
                and abs(previous["x"] - line["x"]) < 1
                and previous["runs"][-1][1] == line["runs"][0][1]
                and abs(advance - paragraph_spacing) <= 0.05
            )
            if continuation:
                para.add_run().add_break()
                emitted_bottom += paragraph_spacing
            else:
                para = doc.add_paragraph()
                fmt = para.paragraph_format
                fmt.widow_control = False
                fmt.keep_with_next = False
                fmt.keep_together = False
                fmt.left_indent = Pt(line["x"])
                for stop in line.get("tabs", []):
                    fmt.tab_stops.add_tab_stop(Pt(stop))
                paragraph_spacing = round(spacing * 20) / 20
                fmt.line_spacing = Pt(paragraph_spacing)
                fmt.space_before = Pt(max(0, advance - paragraph_spacing))
                emitted_bottom += paragraph_spacing + fmt.space_before.pt
            for text, (family, size, bold, italic, color) in line["runs"]:
                run = para.add_run(text)
                run.font.name = family
                if family == "SimSun":
                    run._element.rPr.rFonts.set(qn("w:eastAsia"), family)
                if line.get("tracking"):
                    tracking = OxmlElement("w:spacing")
                    tracking.set(qn("w:val"), str(line["tracking"]))
                    run._element.rPr.append(tracking)
                run.font.size = Pt(size)
                run.bold = bold
                run.italic = italic
                run.font.color.rgb = RGBColor(*color)
            if previous is None:
                mark(para, index)
            previous = line
    doc.save(destination)


def convert_prose(source, destination, temporary, cancel=None):
    from model import Rejected

    try:
        pages = source_pages(source)
    except ValueError as error:
        raise Rejected("This document needs review. " + str(error)) from error
    temporary = Path(temporary) / "prose.docx"
    write_prose(pages, temporary)
    expected = [line["text"] for page in pages for line in page["lines"]]
    readback = [
        line
        for paragraph in Document(temporary).paragraphs
        for line in paragraph.text.splitlines()
        if line
    ]
    if readback != expected:
        raise Rejected("The editable text and reading order could not be verified.")
    if cancel and Path(cancel).exists():
        raise Rejected("Conversion cancelled.")
    temporary.replace(destination)
    return dict(
        schema=2,
        engine="verified-prose",
        pages=len(pages),
        images=0,
        tables=0,
        warnings=[],
    )
