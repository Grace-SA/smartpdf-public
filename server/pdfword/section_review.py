"""Reflow editable content and attach the printed page for checking disputed regions."""

from collections import Counter
from contextlib import closing, ExitStack
from difflib import SequenceMatcher
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import math
import os
import re

from docx import Document
from docx.enum.text import WD_COLOR_INDEX
from docx.shared import Inches, Pt
from PIL import ImageDraw
import pdfplumber
import pypdfium2 as pdfium
from pypdf import PdfReader, PdfWriter

from exporter import mark
from model import Rejected
from verified_prose import check_page_fonts, visible_print

LOCAL = "Native layout review copy."
CLOUD = "AI transcription review copy."


def normalized(value):
    return " ".join(value.split())


def compact(value):
    return "".join(value.split())


def page_image(page, *, annotations=True):
    width, height = page.get_size()
    if not all(72 <= val <= 1584 for val in (width, height)):
        raise Rejected("The page dimensions need separate review.")
    scale = min(2, math.sqrt(4_000_000 / (width * height)))
    with closing(page.render(scale=scale, draw_annots=annotations)) as bitmap:
        return bitmap.to_pil().convert("RGB")


def contains(outer, inner):
    return all(
        (
            outer[0] <= inner[0],
            outer[1] <= inner[1],
            outer[2] >= inner[2],
            outer[3] >= inner[3],
        )
    )


def point_in(box, x, y):
    return box[0] <= x < box[2] and box[1] <= y < box[3]


def overlapping_lines(page, native):
    """Keep only spatially corroborated PDFium lines in an overprinted page."""
    blocks = []
    with closing(native.get_textpage()) as tp:
        line = []

        def finish():
            if not line:
                return
            literal = "".join(s for s, _ in line).strip()
            bounds = [rect for s, rect in line if not s.isspace()]
            if not bounds or not literal.isprintable():
                line.clear()
                return
            box = (
                min(v[0] for v in bounds),
                min(v[1] for v in bounds),
                max(v[2] for v in bounds),
                max(v[3] for v in bounds),
            )
            l, t, r, b = box
            # Use the original drawing order to corroborate the line. It can
            # contain extra copies when text was printed twice at nearly the
            # same position. Never fill a missing character from another line.
            nearby = "".join(
                g["text"]
                for g in page.chars
                if point_in(
                    (l - 2, t - 2, r + 2, b + 2),
                    (g["x0"] + g["x1"]) / 2,
                    (g["top"] + g["bottom"]) / 2,
                )
            )
            ok = bool(compact(literal)) and compact(literal) in compact(nearby)
            blocks.append(
                dict(
                    kind="prose" if ok else "figure",
                    text=literal if ok else "",
                    box=box,
                    review=True,
                )
            )
            line.clear()

        for i in range(tp.count_chars()):
            value = chr(pdfium.raw.FPDFText_GetUnicode(tp, i))
            if value in "\r\n":
                finish()
            else:
                l, b, r, t = tp.get_charbox(i)
                line.append((value, (l, page.height - t, r, page.height - b)))
        finish()
    if not any(b["kind"] == "prose" for b in blocks):
        raise Rejected("No independent native text could be recovered.")
    physical = []
    for b in sorted(blocks, key=lambda row: (row["box"][1], row["box"][0])):
        overlap = next(
            (entry for entry in physical if box_overlap(entry["box"], b["box"]) >= 0.7),
            None,
        )
        if overlap is None:
            physical.append(b)
        elif overlap.get("text") != b.get("text"):
            overlap.update(kind="figure", text="", review=True)
    for b in physical:
        b["partial_overprint"] = True
    return physical


def excerpt_order(rows):
    from layout import order_blocks

    return order_blocks([dict(row, bbox=row["box"]) for row in rows])


def unobstructed_excerpt(page, native, source_page, band=None):
    """Corroborate a local excerpt outside filled drawings on a mixed-orientation page."""
    import ctypes
    from PIL import ImageChops

    if source_page.rotation or not any(not c["upright"] for c in page.chars):
        return None
    # Work on a disposable copy. Only remove text objects. Leave paint, masks
    # and drawing order intact, and never export anything inside removed bounds.
    wr = PdfWriter()
    wr.add_page(source_page)
    data = BytesIO()
    wr.write(data)
    with pdfium.PdfDocument(data.getvalue()) as clone, closing(clone[0]) as target:
        raw = pdfium.raw
        text = []
        excluded = {}
        objects = list(target.get_objects())
        if len(objects) > 2000:
            return None
        for obj in objects:
            if obj.type == raw.FPDF_PAGEOBJ_TEXT:
                text.append((obj, obj.get_bounds()))
            elif obj.type == raw.FPDF_PAGEOBJ_PATH:
                fill, stroke = ctypes.c_int(), ctypes.c_int()
                if not raw.FPDFPath_GetDrawMode(obj, fill, stroke):
                    return None
                l, b, r, t = obj.get_bounds()
                if fill.value and min(r-l, t-b) > 2:
                    for prior, bounds in text:
                        if box_overlap((l,b,r,t), bounds) > 0:
                            excluded[prior] = bounds
            else:
                return None
        if band is not None:
            lo, hi = band
            for prior, bounds in text:
                if bounds[1] < lo or bounds[3] > hi:
                    excluded[prior] = bounds
        if not excluded or len(excluded) == len(text):
            return None
        areas = []
        for obj, (l,b,r,t) in excluded.items():
            areas.append((l-1, page.height-t-1, r+1, page.height-b+1))
            target.remove_obj(obj)
            obj.close()
        try:
            visible_print(target)
        except ValueError:
            if band is not None:
                return None
            # Keep the recheck bounded. A failed character test in one band
            # cannot certify that band or prevent testing a disjoint one.
            rows = []
            for i in range(4):
                region = (i * page.height / 4, (i + 1) * page.height / 4)
                rows.extend(unobstructed_excerpt(page, native, source_page, region) or [])
            return excerpt_order(rows) or None
        changes = ImageChops.difference(page_image(native), page_image(target))
        sx, sy = changes.width / page.width, changes.height / page.height
        upright = page.filter(lambda obj: obj.get("upright", True))
        try:
            blocks = overlapping_lines(upright, target)
        except Rejected:
            return None
        result = []
        for row in blocks:
            l,t,r,b = row["box"]
            rect = (math.floor(l*sx)-1, math.floor(t*sy)-1,
                    math.ceil(r*sx)+1, math.ceil(b*sy)+1)
            if (row["kind"] == "prose" and not any(box_overlap(row["box"], area) for area in areas)
                    and changes.crop(rect).getbbox() is None):
                result.append(row)
        return result or None


def native_sections(page, native, source_page):
    # Confirm visible ink before using ANY string from a local PDF text layer.
    # If the independent readers disagree, no source-layer text is exported.
    try:
        visible_print(native)
    except ValueError as exc:
        excerpt = unobstructed_excerpt(page, native, source_page)
        if excerpt:
            return excerpt
        raise Rejected(
            "The native text could not be matched to the visible page."
        ) from exc
    try:
        check_page_fonts(
            source_page,
            set(),
            identity_reference=os.environ.get("PDFWORD_REFERENCE_GLYPHS"),
        )
        unknown_font = False
    except ValueError:
        unknown_font = True
    page = page.dedupe_chars(tolerance=0.05)
    chars = page.chars
    if any(not c["upright"] for c in chars):
        upright = page.filter(lambda obj: obj.get("upright", True))
        if not upright.chars:
            raise Rejected("Rotated characters could not be independently verified on this page.")
        # Only spatially matched upright lines are eligible for a local excerpt.
        return excerpt_order(overlapping_lines(upright, native))
    if not 1 <= len(chars) <= 25000 or any(not c["text"].isprintable() for c in chars):
        raise Rejected("The page contains unsupported native text.")
    with closing(native.get_textpage()) as tp:
        literal = tp.get_text_bounded()
    if Counter(compact(literal)) != Counter(compact("".join(g["text"] for g in chars))):
        return overlapping_lines(page, native)
    tables = [
        t
        for t in page.find_tables()
        if 2 <= len(t.columns) <= 32 and 2 <= len(t.rows) <= 100
    ]
    tables = [
        t
        for t in tables
        if not any(t != u and contains(t.bbox, u.bbox) for u in tables)
    ]
    if len(tables) > 16:
        raise Rejected("The page has too many independent grids.")
    remaining = set(range(len(chars)))
    blocks = []

    def extract(area):
        inside = [
            i
            for i in sorted(remaining)
            if point_in(
                area,
                (chars[i]["x0"] + chars[i]["x1"]) / 2,
                (chars[i]["top"] + chars[i]["bottom"]) / 2,
            )
        ]
        ids = {id(chars[i]) for i in inside}
        remaining.difference_update(inside)
        region = page.filter(lambda obj: id(obj) in ids)
        return region.extract_text() or ""

    for table in tables:
        xs = sorted({x for cell in table.cells for x in (cell[0], cell[2])})
        ys = sorted({y for cell in table.cells for y in (cell[1], cell[3])})
        if len(xs) != len(table.columns) + 1 or len(ys) != len(table.rows) + 1:
            raise Rejected(
                "The original grid does not have unambiguous cell boundaries."
            )
        rows = [["" for _ in xs[1:]] for _ in ys[1:]]
        checks = [[False for _ in xs[1:]] for _ in ys[1:]]
        merges = []
        for cell in table.cells:
            l, t, r, b = cell
            i, j = ys.index(t), xs.index(l)
            rows[i][j] = extract(cell)
            with closing(native.get_textpage()) as tp:
                witness = tp.get_text_bounded(l, page.height - b, r, page.height - t)
            checks[i][j] = unknown_font or normalized(witness) != normalized(rows[i][j])
            if (ys.index(b), xs.index(r)) != (i + 1, j + 1):
                merges.append((i, j, ys.index(b) - 1, xs.index(r) - 1))
        blocks.append(
            dict(
                kind="table",
                box=table.bbox,
                rows=rows,
                merges=merges,
                cell_review=checks,
                review=unknown_font,
            )
        )
    ids = {id(chars[i]) for i in remaining}
    leftovers = page.filter(lambda obj: id(obj) in ids)
    for line in leftovers.extract_text_lines():
        blocks.append(
            dict(
                kind="prose",
                text=line["text"],
                box=tuple(line[k] for k in ("x0", "top", "x1", "bottom")),
                review=unknown_font,
            )
        )
    blocks.sort(key=lambda b: (b["box"][1], b["box"][0]))
    emitted = "".join(
        b.get("text", "") + "".join(map("".join, b.get("rows", []))) for b in blocks
    )
    if Counter(compact(literal)) != Counter(compact(emitted)):
        raise Rejected("Editable content does not account for every printed character.")
    return blocks


def box_overlap(a, b):
    area = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(
        0, min(a[3], b[3]) - max(a[1], b[1])
    )
    return area / max(
        1, min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    )


def validated(answer, size):
    if (
        not isinstance(answer, dict)
        or not isinstance(answer.get("blocks"), list)
        or not 1 <= len(answer["blocks"]) <= 120
    ):
        return []
    blocks = []
    for block in answer["blocks"]:
        if not isinstance(block, dict):
            return []
        kind, box, txt, rows = (block.get(k) for k in ("kind", "box", "text", "rows"))
        if (
            kind not in ("prose", "heading", "table", "figure")
            or not isinstance(box, list)
            or len(box) != 4
            or any(type(n) is not int or not 0 <= n <= 1000 for n in box)
            or box[2] <= box[0]
            or box[3] <= box[1]
            or not isinstance(txt, str)
            or len(txt) > 10000
            or not isinstance(rows, list)
            or len(rows) > 150
        ):
            return []
        if kind == "table":
            if (
                txt
                or not rows
                or not any(
                    isinstance(row, list)
                    and any(isinstance(v, str) and v.strip() for v in row)
                    for row in rows
                )
                or not all(
                    isinstance(row, list)
                    and 1 <= len(row) <= 32
                    and len(row) == len(rows[0])
                    and all(
                        isinstance(v, str)
                        and len(v) < 2000
                        and normalized(v).isprintable()
                        for v in row
                        if v
                    )
                    and all(isinstance(v, str) for v in row)
                    for row in rows
                )
            ):
                return []
        elif (
            rows
            or (kind == "figure" and txt)
            or (
                kind != "figure"
                and (not txt.strip() or not normalized(txt).isprintable())
            )
        ):
            return []
        blocks.append(
            dict(
                kind=kind,
                text=txt,
                rows=rows,
                box=tuple(n * size[i % 2] / 1000 for i, n in enumerate(box)),
            )
        )
    return blocks


def lines_in_box(page, box):
    # Source strings corroborate model output internally. This text is never
    # used to populate a cloud draft and cannot leak hidden PDF text.
    l, t, r, b = box
    region = page.filter(
        lambda g: (
            g["object_type"] == "char"
            and point_in(
                (l - 1, t - 1, r + 1, b + 1),
                (g["x0"] + g["x1"]) / 2,
                (g["top"] + g["bottom"]) / 2,
            )
        )
    )
    return region.extract_text() or ""


def visual_sections(page, image, cancel, *, trusted_native=False):
    from visual_client import read_image

    if cancel and cancel.exists():
        raise Rejected("Conversion cancelled.")
    answers = read_image(
        "word-sections", image, 0, socket_path=os.environ["PDFWORD_AI_SOCKET"]
    )
    readers = [validated(a, (page.width, page.height)) for a in answers]
    if len(readers) != 2 or not any(readers):
        raise Rejected("No complete editable reading was available.")
    # Astra is returned second by the broker. Use a complete reading as the
    # draft, then compare each group with the other reader and the source.
    other, blocks = readers
    if not blocks:
        blocks, other = other, []
    for b in blocks:
        neighbours = [
            a
            for a in other
            if a["kind"] != "figure" and box_overlap(a["box"], b["box"]) >= 0.52
        ]
        if b["kind"] == "table":
            # Agreement on the words does not verify their cell ownership.
            grids = [
                t
                for t in page.find_tables()
                if box_overlap(t.bbox, b["box"]) >= 0.8
                and len(t.rows) == len(b["rows"])
                and len(t.columns) == len(b["rows"][0])
            ]
            geometry = grids[0].extract() if len(grids) == 1 else []
            corroborated = any(a["rows"] == b["rows"] for a in neighbours)
            b["review"] = not (corroborated and geometry)
            b["cell_review"] = [
                [
                    bool(v)
                    and (
                        not corroborated
                        or not geometry
                        or normalized(geometry[i][j] or "") != normalized(v)
                    )
                    for j, v in enumerate(row)
                ]
                for i, row in enumerate(b["rows"])
            ]
        elif b["kind"] == "figure":
            b["review"] = True
        else:
            original = normalized(lines_in_box(page, b["box"]))
            others = normalized(" ".join(a["text"] for a in neighbours))
            proposed = normalized(b["text"])
            if trusted_native:
                # A raised digit can be transcribed as a Unicode superscript.
                # Write the literal digit with Word superscript formatting only
                # when the source in this same region confirms that spelling.
                digits = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹", "0123456789")
                if proposed.translate(digits) != proposed and compact(
                    proposed.translate(digits)
                ) == compact(original):
                    b["superscripts"] = True
            comparison = (
                proposed.translate(digits) if b.get("superscripts") else proposed
            )
            exact_source = bool(original) and comparison == original
            exact_pair = bool(others) and proposed in others
            b["review"] = not (exact_source and (exact_pair or trusted_native))
            # Highlight unmatched words when a second witness actually agrees
            # with part of the paragraph. Never replace its literal text.
            if b["review"]:
                tokens = proposed.split()
                matches = []
                witnesses = [original] if trusted_native else [v for v in (original, others) if v]
                for witness in witnesses:
                    m = SequenceMatcher(None, tokens, witness.split(), autojunk=False)
                    matches.append(
                        {
                            i
                            for a, _, n in m.get_matching_blocks()
                            for i in range(a, a + n)
                        }
                    )
                if not any(len(v) >= len(tokens) * 0.45 for v in matches):
                    b["kind"] = "figure"
                    b["review"] = True
                    continue
                common = set.intersection(*matches)
                b["uncertain_words"] = set(range(len(tokens))) - common
    for a in other:
        if not any(box_overlap(a["box"], b["box"]) >= 0.52 for b in blocks):
            blocks.append(dict(kind="figure", box=a["box"], review=True))
    # Locate selectable printed regions that neither reader included without
    # copying their text. Hidden producer marks can only cause a review notice.
    uncovered = [
        w
        for w in page.extract_words()
        if not any(
            point_in(
                (b["box"][0] - 2, b["box"][1] - 2, b["box"][2] + 2, b["box"][3] + 2),
                (w["x0"] + w["x1"]) / 2,
                (w["top"] + w["bottom"]) / 2,
            )
            for b in blocks
        )
    ]
    for words in group_lines(uncovered):
        blocks.append(
            dict(
                kind="figure",
                box=(
                    min(w["x0"] for w in words),
                    min(w["top"] for w in words),
                    max(w["x1"] for w in words),
                    max(w["bottom"] for w in words),
                ),
                review=True,
            )
        )
    from checkbox_grid import checkbox_grids
    return checkbox_grids(blocks, other, image, (page.width, page.height))


def group_lines(words):
    groups = []
    for word in sorted(words, key=lambda w: (w["top"], w["x0"])):
        if not groups or abs(word["top"] - groups[-1][0]["top"]) > 2:
            groups.append([])
        groups[-1].append(word)
    return groups


def excerpt_paragraphs(blocks):
    """Join only nearby wrapped lines in the same column, retaining omitted-region barriers."""
    paragraphs = []
    previous = None
    if any("box" not in row for row in blocks):
        return [row["text"] for row in blocks if row["kind"] == "prose" and row.get("text", "").strip()]
    for row in excerpt_order(blocks):
        if row["kind"] != "prose" or not row.get("text", "").strip():
            previous = None
            continue
        value = row["text"]
        joins = False
        if previous is not None:
            left, top, right, bottom = row["box"]
            x, y, end, base = previous["box"]
            height = bottom - top
            # Continued prose shares its margin and type size. Hanging labels,
            # numbered items, short captions and column changes start new paragraphs.
            joins = (height > 0 and abs(left - x) <= max(1.0, height * 0.2)
                     and 0.72 * height <= base - y <= 1.4 * height
                     and 0 < top - y <= height * 1.95
                     and end - x >= max(height * 7, (right - left) * 0.73)
                     and not re.match(r"^[•▪◦]|^\(?[0-9A-Za-z]{1,3}[.)]\s", value)
                     and not re.search(r"[.!?:;]\s*$", previous["text"]))
        if joins:
            paragraphs[-1] += " " + value
        else:
            paragraphs.append(value)
        previous = row
    return paragraphs


def write_page(doc, index, blocks, im, size, *, start_page=True, compact_review=False, image_only_regions=False):
    if not any(b["kind"] != "figure" for b in blocks):
        raise Rejected("No editable content could be recovered.")
    if index and start_page:
        doc.add_page_break()
    if any(b.get("partial_overprint") for b in blocks):
        values = excerpt_paragraphs(blocks)
        section = doc.sections[0]
        section.page_width, section.page_height = map(Pt, size)
        section.left_margin = section.right_margin = Pt(min(36, size[0] * 0.07))
        section.top_margin = section.bottom_margin = Pt(min(30, size[1] * 0.06))
        count = sum(len(v.split()) for v in values)
        title = doc.add_paragraph(
            f"Page {index + 1} · Partial transcription", style="Heading 1"
        )
        mark(title, index)
        doc.add_paragraph(
            f"Only {count} editable words could be recovered. Other printed text could not be independently matched to the page. Check the original PDF before using this excerpt."
        )
        for value in values:
            paragraph = doc.add_paragraph()
            paragraph.paragraph_format.space_after = Pt(0)
            paragraph.paragraph_format.line_spacing = 1.0
            paragraph.add_run(value).font.size = Pt(10)
        return 0
    if compact_review:
        section = doc.sections[0]
        section.page_width, section.page_height = map(Pt, size)
        section.left_margin = section.right_margin = Pt(36)
        section.top_margin = section.bottom_margin = Pt(30)
    status = "Partial transcription" if image_only_regions else "Editable review"
    title = doc.add_paragraph(f"Page {index + 1} · {status}", style="Heading 1")
    if compact_review:
        title.runs[0].font.size = Pt(12)
        title.paragraph_format.space_before = title.paragraph_format.space_after = Pt(0)
    mark(title, index)
    message = "Compare the editable text with the printed reference. Yellow marks indicate uncertain text or structure. The text follows reading order and may use more pages."
    if image_only_regions:
        message += " Some regions remain image-only. Check their contents and any footnote links against the original PDF."
    doc.add_paragraph(message)
    reference = im.copy()
    draw = ImageDraw.Draw(reference)
    tables = 0
    for b in blocks:
        if b["review"] or any(any(row) for row in b.get("cell_review", [])):
            l, t, r, end = b["box"]
            draw.rectangle(
                (
                    l * im.width / size[0],
                    t * im.height / size[1],
                    r * im.width / size[0],
                    end * im.height / size[1],
                ),
                outline=(202, 92, 0),
                width=2,
            )
        if b["kind"] == "figure":
            continue
        if b["kind"] == "table":
            rows = b["rows"]
            tab = doc.add_table(len(rows), len(rows[0]))
            if not b.get("checkbox_grid"):
                tab.style = "Table Grid"
            for i, j, k, m in b.get("merges", []):
                tab.cell(i, j).merge(tab.cell(k, m))
            for i, row in enumerate(rows):
                for j, value in enumerate(row):
                    if not value:
                        continue
                    cell_para = tab.cell(i, j).paragraphs[0]
                    run = cell_para.add_run(value)
                    if b.get("checkbox_grid"):
                        cell_para.paragraph_format.space_after = Pt(0)
                        cell_para.paragraph_format.line_spacing = 1.0
                        run.font.size = Pt(10)
                    if (
                        b.get("cell_review", [])[i][j]
                        if "cell_review" in b
                        else b["review"]
                    ):
                        run.font.highlight_color = WD_COLOR_INDEX.YELLOW
            tables += 1
        else:
            para = doc.add_paragraph(
                style="Heading 2" if b["kind"] == "heading" else None
            )
            if compact_review and b["kind"] == "heading":
                para.paragraph_format.space_before = Pt(3)
                para.paragraph_format.space_after = Pt(1)
            if b.get("superscripts"):
                for literal in re.split(r"([⁰¹²³⁴⁵⁶⁷⁸⁹]+)", b["text"]):
                    if literal:
                        raised = literal[0] in "⁰¹²³⁴⁵⁶⁷⁸⁹"
                        run = para.add_run(
                            literal.translate(str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹", "0123456789"))
                            if raised
                            else literal
                        )
                        run.font.superscript = raised
                        if b["review"]:
                            run.font.highlight_color = WD_COLOR_INDEX.YELLOW
            elif "uncertain_words" in b:
                for i, word in enumerate(normalized(b["text"]).split()):
                    run = para.add_run((" " if i else "") + word)
                    if i in b["uncertain_words"]:
                        run.font.highlight_color = WD_COLOR_INDEX.YELLOW
            else:
                run = para.add_run(b["text"])
                if b["review"]:
                    run.font.highlight_color = WD_COLOR_INDEX.YELLOW
    if compact_review:
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
        from printed_layout import set_picture_position

        # Section assembly copies body XML, so page-specific formatting must
        # travel on the paragraphs themselves, including heading runs.
        for para in doc.paragraphs:
            fmt = para.paragraph_format
            fmt.space_before = Pt(0)
            fmt.space_after = Pt(1)
            fmt.line_spacing = 1.0
            fmt.keep_with_next = False
            fmt.widow_control = False
            for run in para.runs:
                run.font.size = Pt(11 if para.style.name.startswith("Heading") else 10)
        thumb = min(size[0] * 0.26, 160 * im.width / im.height)
        buf = BytesIO()
        reference.save(buf, "PNG")
        if buf.tell() > 8 * 1024**2:
            raise Rejected("The printed reference exceeds the supported image size.")
        buf.seek(0)
        run = title.add_run()
        run.add_picture(buf, width=Pt(thumb))
        set_picture_position(run, size[0] - 36 - thumb, 30)
        anchor = run._r.xpath(".//wp:anchor")[0]
        anchor.set("behindDoc", "0")
        anchor.set("distL", "76200")
        wrap = OxmlElement("wp:wrapSquare")
        wrap.set("wrapText", "left")
        anchor.replace(anchor.find(qn("wp:wrapNone")), wrap)
        return tables
    doc.add_page_break()
    doc.add_paragraph(f"Page {index + 1} · Printed reference", style="Heading 1")
    doc.add_paragraph(
        "Orange outlines identify areas to compare with the original, including any printed content that could not be transcribed."
    )
    buf = BytesIO()
    reference.save(buf, "PNG")
    if buf.tell() > 8 * 1024**2:
        raise Rejected("The printed reference exceeds the supported image size.")
    buf.seek(0)
    doc.add_picture(buf, width=Inches(min(6.1, 7.3 * im.width / im.height)))
    return tables


def new_review_document():
    doc = Document()
    for key, rel in list(doc.part.package.rels.items()):
        if rel.reltype.endswith("/thumbnail"):
            del doc.part.package.rels[key]
    doc.core_properties.author = doc.core_properties.last_modified_by = "SmartPDF"
    doc.core_properties.title = "Editable review with printed references"
    return doc


def review_document(source, destination, cancel, *, cloud=False):
    """Use this route only after the original conversion rejected an input."""
    from worker import preflight
    from static_signatures import signature_widgets
    from visual_client import RecognitionUnavailable

    preflight(source, review_signatures=cloud)
    reader = PdfReader(source, strict=True)
    root = reader.trailer["/Root"]
    if any(k in root for k in ("/AA", "/OCProperties", "/Names")):
        raise Rejected("Layered or interactive documents need separate review.")
    widgets = signature_widgets(reader, detached=cloud)
    has_widget = False
    for pg in reader.pages:
        for ref in pg.get("/Annots", []):
            a = ref.get_object()
            if id(a) in widgets:
                has_widget = True
                if not cloud:
                    raise Rejected("The signature appearance needs visual review.")
                continue
            action = a.get("/A")
            action = action.get_object() if action else {}
            if (
                a.get("/Subtype") != "/Link"
                or a.get("/AA")
                or action.get("/Next")
                or action.get("/S") not in (None, "/GoTo", "/URI")
            ):
                raise Rejected("An interactive annotation needs separate review.")

    doc = None
    placed = 0
    partial_pages = []
    omitted_pages = []
    unlinked_notes = []
    reflowed_notes = []
    locally_verified = []
    num_tables = 0
    expected_images = 0
    with ExitStack() as stack:
        layout_source = stack.enter_context(pdfplumber.open(source))
        tmp = stack.enter_context(TemporaryDirectory(dir=Path(destination).parent))
        render_path = source
        if has_widget and not root.get("/AcroForm"):
            # A detached read-only widget still has a printable appearance.
            # Rebind only the preflight-validated fields for the renderer.
            from pypdf.generic import DictionaryObject, NameObject, ArrayObject

            copy = PdfWriter(clone_from=source)
            fields = [
                a
                for pg in copy.pages
                for a in pg.get("/Annots", [])
                if a.get_object().get("/Subtype") == "/Widget"
            ]
            copy._root_object[NameObject("/AcroForm")] = DictionaryObject(
                {NameObject("/Fields"): ArrayObject(fields)}
            )
            render_path = Path(tmp) / "printed-form.pdf"
            copy.write(render_path)
        original = stack.enter_context(pdfium.PdfDocument(render_path))
        original.init_forms()
        for index, src in enumerate(reader.pages):
            if cancel and cancel.exists():
                raise Rejected("Conversion cancelled.")
            with closing(original[index]) as native:
                image = page_image(native)
            # Normalize orientation for local readers only after proving the
            # printed pixels still match. The reference is always the original.
            wr = PdfWriter()
            part = wr.add_page(src)
            if part.rotation:
                part.transfer_rotation_to_content()
            single = Path(tmp) / "page.pdf"
            wr.write(single)
            with (
                pdfplumber.open(single) as parsed,
                pdfium.PdfDocument(single) as working,
                closing(working[0]) as native,
            ):
                pg = layout_source.pages[index] if src.rotation else parsed.pages[0]
                # A signature on the cover does not make every subsequent page
                # a visual recognition task. The strict converter must accept the
                # page unchanged and its printed pixels must match the input.
                if (cloud and len(reader.pages) > 1 and not src.rotation
                        and not src.get("/Annots") and not pg.images
                        and page_image(native).tobytes() == image.tobytes()):
                    from verified_prose import convert_prose
                    from review_sections import append_review_page

                    native_docx = Path(tmp) / "strict-page.docx"
                    try:
                        convert_prose(single, native_docx, tmp, cancel)
                    except Rejected:
                        if cancel and cancel.exists():
                            raise
                    else:
                        candidate = Document(native_docx)
                        if doc is None:
                            doc = candidate
                        else:
                            append_review_page(doc, candidate, index)
                        placed += 1
                        locally_verified.append(index + 1)
                        continue
                trusted = False
                signature_boxes = []
                if cloud:
                    try:
                        trusted = False
                        if not has_widget and (
                            not src.get("/Annots")
                            or page_image(native, annotations=False).tobytes()
                            == image.tobytes()
                        ):
                            try:
                                visible_print(native)
                                check_page_fonts(
                                    part,
                                    set(),
                                    identity_reference=os.environ.get(
                                        "PDFWORD_REFERENCE_GLYPHS"
                                    ),
                                )
                                trusted = True
                            except ValueError:
                                pass
                        blocks = visual_sections(
                            pg, image, cancel, trusted_native=trusted
                        )
                        for ref in src.get("/Annots", []):
                            annot = ref.get_object()
                            if id(annot) in widgets:
                                l, b, r, t = map(float, annot["/Rect"])
                                if src.rotation:
                                    raise Rejected(
                                        "A rotated signature appearance needs separate review."
                                    )
                                area = (l, pg.height - t, r, pg.height - b)
                                signature_boxes.append(area)
                                for block in blocks:
                                    if box_overlap(area, block["box"]) > 0.65:
                                        block.update(
                                            kind="figure", text="", rows=[], review=True
                                        )
                    except RecognitionUnavailable as exc:
                        raise Rejected(str(exc)) from exc
                else:
                    try:
                        if (
                            (len(reader.pages) == 1 and not (pg.lines or pg.rects))
                            or pg.images
                            or not pg.chars
                            or page_image(native, annotations=False).tobytes()
                            != image.tobytes()
                        ):
                            raise Rejected("A printed region needs a visual reading.")
                        blocks = native_sections(pg, native, part)
                    except Rejected as error:
                        if len(reader.pages) == 1 or (cancel and cancel.exists()):
                            raise
                        # Never copy text from a page whose printed content failed validation.
                        blocks = []
                        omitted_pages.append(index + 1)
                        omission = str(error)
                    try:
                        check_page_fonts(
                            part,
                            set(),
                            identity_reference=os.environ.get(
                                "PDFWORD_REFERENCE_GLYPHS"
                            ),
                        )
                        trusted = True
                    except ValueError:
                        pass
                if cancel and cancel.exists():
                    raise Rejected("Conversion cancelled.")
                page_partial = any(b.get("partial_overprint") for b in blocks)
                if page_partial:
                    partial_pages.append(index + 1)
                result = None
                if not page_partial and (cloud or trusted):
                    from printed_layout import native_paragraph_regions, placed_page

                    candidate = new_review_document()
                    try:
                        result = placed_page(
                            candidate,
                            native_paragraph_regions(blocks) if not cloud else blocks,
                            pg,
                            native,
                            image,
                            0,
                            trusted,
                            signature_boxes,
                        )
                    except (ValueError, ArithmeticError):
                        result = None
                if not blocks and not cloud:
                    candidate = new_review_document()
                    heading = candidate.add_heading(f"Page {index + 1} · Not transcribed", 1)
                    mark(heading, 0)
                    candidate.add_paragraph(f"No editable text was recovered for source page {index + 1}. {omission} Consult this page in the original PDF.")
                elif result is None:
                    candidate = new_review_document()
                    num_tables += write_page(
                        candidate,
                        index,
                        blocks,
                        image,
                        (pg.width, pg.height),
                        start_page=False,
                        compact_review=cloud and len(reader.pages) > 1 and min(pg.width, pg.height) >= 360,
                    )
                    expected_images += int(not page_partial)
                else:
                    placed += 1
                    num_tables += result[0]
                    expected_images += result[1]
                if any(p.text in ("Printed reference · compare columns and numbered notes", "Reflowed source columns · editable numbered notes") for p in candidate.paragraphs):
                    reflowed_notes.append(index + 1)
                # A printed note number can survive as editable text even if
                # the callout could not be linked. Disclose this on both surfaces.
                if not candidate.element.xpath(".//w:footnoteReference") and any(
                    re.match(r"^[¹²³⁴⁵⁶⁷⁸⁹][⁰¹²³⁴⁵⁶⁷⁸⁹]*\s*\w", b.get("text", ""))
                    for b in blocks
                ):
                    candidate.add_paragraph("Check numbered notes on this source page. Their Word footnote links could not be verified.")
                    unlinked_notes.append(index + 1)
                if doc is None:
                    doc = candidate
                else:
                    from review_sections import append_review_page

                    append_review_page(doc, candidate, index)
                if (
                    sum(len(part.blob) for part in doc.part.package.image_parts)
                    > 28 * 1024**2
                ):
                    raise Rejected(
                        "The combined printed references exceed the output limit."
                    )
        if len(omitted_pages) == len(reader.pages):
            raise Rejected("No source page could be transcribed.")
        final = Path(tmp) / "review.docx"
        doc.save(final)
        saved = Document(final)
        if (
            len(saved.element.xpath(".//a:blip")) != expected_images
            or len(saved.tables) != num_tables
        ):
            raise Rejected(
                "The printed references and editable tables could not be verified."
            )
        if final.stat().st_size > 30 * 1024**2 or (cancel and cancel.exists()):
            raise Rejected("The document exceeds the result limit or was cancelled.")
        final.replace(destination)
    label = CLOUD if cloud and len(locally_verified) < len(reader.pages) else LOCAL
    warnings = [
        label
        + " Editable reading-order draft with printed page references. Compare highlighted text, tables and outlined regions against the original."
    ]
    if placed == len(reader.pages):
        warnings = [
            label
            + " Editable content follows measured source positions. Compare the column order, footnotes and marked regions with the original PDF."
        ]
    elif partial_pages or omitted_pages:
        warnings = [
            label
            + " Incomplete transcription. Some printed text could not be independently verified. Compare the excerpt with your original PDF."
        ]
        if omitted_pages:
            warnings = [label + " Incomplete transcription. Source pages marked as missing contain no editable transcription. Check the original PDF."]
        if len(reader.pages) > 1:
            numbers = ", ".join(str(n) for n in sorted(partial_pages + omitted_pages))
            message = f"Incomplete source pages: {numbers}."
            if omitted_pages:
                message += " No transcription on pages " + ", ".join(map(str, omitted_pages)) + "."
            warnings.append(message + " See the marked pages in the document.")
    elif placed:
        warnings.append(
            "Some pages use measured source positions; other pages include printed references."
        )
    if reflowed_notes:
        if placed == len(reader.pages):
            warnings = [label + " Measured pages and reflowed footnote pages are combined. Compare the editable body and notes with the original."]
        warnings.append("Source pages with reflowed text and linked Word footnotes: " + ", ".join(map(str, reflowed_notes)) + ".")
    if unlinked_notes:
        warnings.append("Word footnote links could not be verified on source pages: " + ", ".join(map(str, unlinked_notes)) + ".")
    if locally_verified:
        warnings.append("Source pages verified locally: " + ", ".join(map(str, locally_verified)) + ".")
    if has_widget:
        warnings.append(
            "Compare the signature appearance against the original PDF. A Word draft cannot verify a PDF signature."
        )
    return dict(
        schema=2,
        engine="section-review",
        pages=len(reader.pages),
        tables=num_tables,
        images=expected_images,
        warnings=warnings,
    )
