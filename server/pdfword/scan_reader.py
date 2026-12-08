"""Opt-in visual reading. Only rendered page regions reach the isolated broker."""

from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import os

import numpy as np
from docx import Document
from PIL import Image, ImageDraw, ImageFilter
import pypdfium2 as pdfium
from pypdf import PdfReader, PdfWriter

from model import Rejected
from scan_font import FAMILIES, WEIGHTS, make_lines
from verified_pages import convert_pages
from verified_prose import write_prose
from verified_table import write_verified_table
from visual_client import read_image, RecognitionUnavailable


NOTICE = "AI transcription review copy. Compare names, numbers, formatting and tables against the printed PDF."


def ranges(active, gap=1):
    indices = np.flatnonzero(active)
    return [
        (int(part[0]), int(part[-1]) + 1)
        for part in np.split(indices, np.flatnonzero(np.diff(indices) > gap) + 1)
        if len(part)
    ]


def ink_box(mask, left=0, top=0):
    yy, xx = np.where(mask)
    if not len(yy):
        raise Rejected("A printed cell or region could not be confirmed.")
    return (
        left + int(xx.min()),
        top + int(yy.min()),
        left + int(xx.max()) + 1,
        top + int(yy.max()) + 1,
    )


def rule_bands(rows, minimum):
    candidates = rows.sum(axis=1) > minimum
    for index in np.flatnonzero(candidates):
        candidates[index] = any(
            end - start > minimum for start, end in ranges(rows[index])
        )
    return ranges(candidates)


def regions(mask):
    height, width = mask.shape
    horizontal = rule_bands(mask, width * 0.25)
    vertical = rule_bands(mask.T, height * 0.16)
    if len(horizontal) >= 2 and len(vertical) >= 2:
        if not (
            3 <= len(vertical) <= 65
            and 3 <= len(horizontal) <= 201
            and (len(vertical) - 1) * (len(horizontal) - 1) <= 160
        ):
            raise Rejected("The scanned grid requires review.")
        residual = mask.copy()
        for top, bottom in horizontal:
            band = residual[top:bottom, vertical[0][0] : vertical[-1][1]]
            if not band.any(axis=0).all():
                raise Rejected("The horizontal grid lines are incomplete.")
            band[:] = False
        for left, right in vertical:
            if (
                not mask[horizontal[0][0] : horizontal[-1][1], left:right]
                .any(axis=1)
                .all()
            ):
                raise Rejected("The vertical grid lines are incomplete.")
            residual[horizontal[0][0] : horizontal[-1][1], left:right] = False
        boxes = []
        for (_, top), (bottom, _) in zip(horizontal, horizontal[1:]):
            for (_, left), (right, _) in zip(vertical, vertical[1:]):
                content = residual[top:bottom, left:right]
                if len(ranges(content.any(axis=1), 2)) != 1:
                    raise Rejected("An empty or multiline scanned cell needs review.")
                boxes.append(ink_box(content, left, top))
                content[:] = False
        if residual.any():
            raise Rejected(
                "Additional printed matter outside the scanned grid needs review."
            )
        return boxes, horizontal, vertical
    bands = ranges(mask.any(axis=1), 2)
    if not 1 <= len(bands) <= 160:
        raise Rejected("The page could not be separated into readable lines.")
    boxes = []
    for top, bottom in bands:
        line = mask[top:bottom]
        box = ink_box(line, 0, top)
        spans = ranges(line[:, box[0] : box[2]].any(axis=0))
        if any(
            b - a > max(width * 0.09, 3 * (bottom - top))
            for (_, a), (b, _) in zip(spans, spans[1:])
        ):
            raise Rejected("Separated text columns need layout review.")
        boxes.append(box)
    return boxes, [], []


def read_regions(image, boxes, cancel, *, printed_prose=False):
    readings = []
    for start in range(0, len(boxes), 8):
        if cancel and cancel.exists():
            raise Rejected("Conversion cancelled.")
        group = boxes[start : start + 8]
        panel = Image.new(
            "RGB",
            (
                max(r - l for l, t, r, b in group) + 50,
                sum(b - t + 24 for l, t, r, b in group),
            ),
            "white",
        )
        draw = ImageDraw.Draw(panel)
        y = 6
        for i, box in enumerate(group, 1):
            draw.text((4, y + 2), str(i), fill="blue")
            panel.paste(image.crop(box), (38, y))
            y += box[3] - box[1] + 24
        answers = read_image(
            "word-lines", panel, len(group), socket_path=os.environ["PDFWORD_AI_SOCKET"]
        )
        if len(answers) != 2 or any(
            not isinstance(a, dict)
            or a.get("uncertain") is not False
            or not isinstance(a.get("lines"), list)
            or len(a["lines"]) != len(group)
            for a in answers
        ):
            raise Rejected("Some printed words could not be independently read.")
        for a, b in zip(answers[0]["lines"], answers[1]["lines"]):
            if printed_prose and all(
                isinstance(v, dict)
                and isinstance(v.get("text"), str)
                and v["text"].isprintable()
                for v in (a, b)
            ):
                a, b = (
                    dict(v, text=" ".join(filter(None, v["text"].split(" "))))
                    for v in (a, b)
                )
            if a != b or not isinstance(a, dict):
                raise Rejected("Independent readings differ on text or emphasis.")
            text, style = a.get("text"), a.get("style")
            if (
                not isinstance(text, str)
                or not text.strip()
                or len(text) > 700
                or not text.isprintable()
                or "[unreadable]" in text.lower()
                or style not in {f"{k}-{v}" for k in FAMILIES for v in WEIGHTS}
            ):
                raise Rejected("The printed content or typography needs review.")
            readings.append((text, style))
    return readings


def printed_mask(image):
    pixels = np.asarray(image.convert("RGB"), dtype=np.int16)
    if (pixels.max(axis=2) - pixels.min(axis=2) > 14).any():
        raise Rejected("Coloured text or graphics require a separate layout review.")
    grey = image.convert("L")
    ink = np.asarray(grey) < 160
    # Pale strokes touching dark ink can be antialiasing. Separate pale marks
    # would disappear when reconstructing the page from black text alone.
    near_ink = (
        np.asarray(
            Image.fromarray(ink.astype("uint8") * 255).filter(ImageFilter.MaxFilter(5))
        )
        > 0
    )
    if ((np.asarray(grey) < 232) & ~near_ink).any():
        raise Rejected("Faint printed marks could not be safely transcribed.")
    return ink


def colour_margin(image):
    """Isolate a small coloured margin separated from the body by white paper."""
    pixels = np.asarray(image.convert("RGB"), dtype=np.int16)
    height, width = pixels.shape[:2]
    ys, xs = np.where(np.ptp(pixels, axis=2) > 14)
    if not len(xs) or xs.max() - xs.min() >= width / 4:
        return None
    if ys.min() > height * 0.85:
        bottom = height
        search = range(int(ys.min()) - 1, int(height * 0.8), -1)
    elif ys.max() < height * 0.15:
        bottom = 0
        search = range(int(ys.max()) + 1, int(height * 0.2))
    else:
        return None
    whitespace = 0
    for y in search:
        whitespace = whitespace + 1 if pixels[y].min() >= 245 else 0
        if whitespace >= max(8, height // 100):
            return (0, min(y, bottom), width, max(y, bottom))
    return None


def margin_review(sheet, page, destination, cancel, index):
    from io import BytesIO
    import pdfplumber
    from docx.shared import Inches
    from section_review import new_review_document, page_image, visual_sections, write_page

    if any(obj.type != pdfium.raw.FPDF_PAGEOBJ_IMAGE for obj in page.get_objects()):
        return None
    image = page_image(page)
    margin = colour_margin(image)
    if margin is None:
        return None
    body = image.copy()
    body.paste("white", margin)
    with pdfplumber.open(sheet) as pdf:
        pg = pdf.pages[0]
        blocks = visual_sections(pg, body, cancel)
        doc = new_review_document()
        partial = any(b["kind"] == "figure" for b in blocks)
        count = write_page(doc, index, blocks, image, (pg.width, pg.height),
                           start_page=False, image_only_regions=partial)
    # Preserve all original pixels in the isolated band, including adjacent
    # black lettering. Never substitute a generated signature or a guessed name.
    doc.add_paragraph("Printed margin detail · retained as an image")
    buf = BytesIO()
    image.crop(margin).save(buf, "PNG")
    buf.seek(0)
    doc.add_picture(buf, width=Inches(6.1))
    doc.save(destination)
    return count, partial


def needs_section_reading(page):
    raw = pdfium.raw
    objects = list(page.get_objects())
    if objects and all(obj.type == raw.FPDF_PAGEOBJ_IMAGE for obj in objects):
        from checkbox_grid import printed_option_matrix
        from section_review import page_image

        if printed_option_matrix(page_image(page)):
            return True
    text = [obj for obj in objects if obj.type == raw.FPDF_PAGEOBJ_TEXT
            and raw.FPDFTextObj_GetTextRenderMode(obj) in (0, 1, 2)]
    return (bool(page.get_rotation())
            or any(abs(obj.get_matrix().b) > 0.01 or abs(obj.get_matrix().c) > 0.01 for obj in text)
            or bool(text and any(obj.type == raw.FPDF_PAGEOBJ_IMAGE for obj in objects)))


def read_complex_page(sheet, page, destination, cancel, index):
    """Read the rendered source orientation once, after opt-in and native rejection."""
    import pdfplumber
    from section_review import new_review_document, page_image, visual_sections, write_page

    image = page_image(page)
    doc = new_review_document()
    with pdfplumber.open(sheet) as pdf:
        pg = pdf.pages[0]
        blocks = visual_sections(pg, image, cancel)
        partial = any(b["kind"] == "figure" for b in blocks)
        tables = write_page(doc, index, blocks, image, (pg.width, pg.height),
                           start_page=False, image_only_regions=partial)
    doc.save(destination)
    return tables, partial


def scanned_page(page, destination, cancel):
    objects = list(page.get_objects())
    # Some scanners include an invisible search layer. Read only the pixels.
    raw = pdfium.raw
    text_modes = [
        raw.FPDFTextObj_GetTextRenderMode(obj)
        for obj in objects
        if obj.type == raw.FPDF_PAGEOBJ_TEXT
    ]
    has_image = any(obj.type == raw.FPDF_PAGEOBJ_IMAGE for obj in objects)
    unsupported = any(
        obj.type not in (raw.FPDF_PAGEOBJ_IMAGE, raw.FPDF_PAGEOBJ_TEXT)
        for obj in objects
    )
    # Image-only pages can have a hidden search layer. Printed text pages may
    # also need visual reading when their character map is missing.
    permitted_modes = {3} if has_image else {0, 2}
    width, height = page.get_size()
    if page.get_rotation() or not (
        72 <= width <= 1584 and 72 <= height <= 1584 and width * height <= 1_500_000
    ):
        raise Rejected("The page orientation or dimensions need separate review.")
    complex_print = has_image and any(
        obj.type != raw.FPDF_PAGEOBJ_IMAGE for obj in objects
    )
    if (
        complex_print
        and all(
            obj.type
            in (raw.FPDF_PAGEOBJ_IMAGE, raw.FPDF_PAGEOBJ_TEXT, raw.FPDF_PAGEOBJ_PATH)
            for obj in objects
        )
        and any(mode in (0, 2) for mode in text_modes)
        and all(mode in (0, 2, 3) for mode in text_modes)
    ):
        from visual_lines import write_layout

        scale = min(3, (4_000_000 / (width * height)) ** 0.5)
        with closing(page.render(scale=scale, draw_annots=True)) as bitmap:
            visible = bitmap.to_pil().convert("RGB")
        write_layout(visible, (width, height), destination, cancel, preserve_rules=True)
        return 0
    if unsupported or any(mode not in permitted_modes for mode in text_modes):
        raise Rejected("This page needs a separate layout review.")
    with closing(page.render(scale=2, draw_annots=True)) as bitmap:
        image = bitmap.to_pil().convert("RGB")
    try:
        mask = printed_mask(image)
        boxes, ys, xs = regions(mask)
    except Rejected:
        from visual_lines import write_layout

        # Render from the original page at the higher recognition resolution.
        # This branch only runs in the consented scan worker.
        scale = min(3, (4_000_000 / (width * height)) ** 0.5)
        with closing(page.render(scale=scale, draw_annots=True)) as bitmap:
            visible = bitmap.to_pil().convert("RGB")
        write_layout(visible, (width, height), destination, cancel)
        return 0
    readings = read_regions(image, boxes, cancel)
    lines = make_lines(mask, boxes, readings)
    if xs:
        cells = []
        for line in lines:
            family, size, bold, italic, color = line["runs"][0][1]
            if italic or abs(line["tracking"]) > 4:
                raise Rejected("Cell styling could not be preserved.")
            cells.append(
                dict(
                    text=line["text"],
                    family=family,
                    size=size,
                    bold=bold,
                    x=line["x"],
                    baseline=line["baseline"],
                )
            )
        write_verified_table(
            width,
            height,
            [sum(x) / 4 for x in xs],
            [sum(y) / 4 for y in ys],
            cells,
            (ys[0][1] - ys[0][0]) / 2,
            destination,
        )
    else:
        write_prose([dict(width=width, height=height, lines=lines)], destination)
    return int(bool(xs))


def convert_scan(source, destination, cancel):
    from worker import preflight

    preflight(source, review_signatures=True)
    reader = PdfReader(source, strict=True)
    root = reader.trailer["/Root"]
    if any(
        key in root
        for key in ("/AcroForm", "/AA", "/OCProperties", "/OpenAction", "/Names")
    ) or any(p.get("/Annots") or p.get("/AA") for p in reader.pages):
        from section_review import review_document
        return review_document(source, destination, cancel, cloud=True)
    tables = 0
    warnings = [NOTICE]
    assembled = None
    images = 0
    partial_pages = []
    with (
        TemporaryDirectory(dir=Path(destination).parent) as work,
        pdfium.PdfDocument(source) as pdf,
    ):
        for i, src in enumerate(reader.pages):
            if cancel and cancel.exists():
                raise Rejected("Conversion cancelled.")
            with TemporaryDirectory(dir=work) as temp:
                folder = Path(temp)
                sheet = folder / "page.pdf"
                word = folder / "page.docx"
                w = PdfWriter()
                w.add_page(src)
                w.write(sheet)
                try:
                    native = convert_pages(sheet, word, temp, cancel)
                    tables += native["tables"]
                    warnings.extend(native["warnings"])
                except Rejected:
                    if cancel and cancel.exists():
                        raise
                    try:
                        with closing(pdf[i]) as page:
                            complex_page = needs_section_reading(page)
                            review = (read_complex_page(sheet, page, word, cancel, i)
                                      if complex_page else margin_review(sheet, page, word, cancel, i))
                            if review is None:
                                tables += scanned_page(page, word, cancel)
                            else:
                                tables += review[0]
                                if complex_page:
                                    warnings.append(f"Source page {i + 1} was read from its printed layout. Compare the reading order with the original PDF.")
                                else:
                                    warnings.append("The isolated coloured margin is preserved as a printed image. Check its details against the original PDF.")
                                if review[1]:
                                    partial_pages.append(i + 1)
                    except RecognitionUnavailable as error:
                        raise Rejected(str(error)) from error
                doc = Document(word)
                images += len(doc.element.xpath(".//a:blip"))
                if assembled is None:
                    assembled = doc
                else:
                    from review_sections import append_review_page
                    append_review_page(assembled, doc, i)
        if cancel and cancel.exists():
            raise Rejected("Conversion cancelled.")
        final = Path(work) / "visual.docx"
        assembled.save(final)
        actual = Document(final)
        if len(actual.tables) != tables or len(
            actual.element.xpath(".//w:bookmarkStart")
        ) != len(reader.pages):
            raise Rejected("The editable results did not retain every page.")
        if len(actual.element.xpath(".//a:blip")) != images:
            raise Rejected("The printed images could not be verified.")
        if partial_pages:
            warnings.extend(["Incomplete transcription. Some printed regions remain image-only.",
                             "Incomplete source pages: " + ", ".join(map(str, partial_pages)) + "."])
        if actual.element.xpath(".//w:highlight"):
            warnings.append(
                "Text highlighted in yellow had conflicting readings. Compare those lines with the original PDF."
            )
        final.replace(destination)
    return dict(
        schema=2,
        engine="visual-review",
        pages=len(reader.pages),
        images=images,
        tables=tables,
        warnings=list(dict.fromkeys(warnings)),
    )
