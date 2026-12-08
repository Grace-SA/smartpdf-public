"""Source-only eligibility and independent cell verification for the ordinary release."""

from bisect import bisect_right
from contextlib import closing
import ctypes
import math
import re
from PIL import ImageChops
import unicodedata

from ordinary_fonts import check_page_fonts, FontEvidenceError

import pdfplumber
import pypdfium2 as pdfium

from layout_tables import physical_page, visible_box


def ruled(segments, start, end):
    """Require continuous physical ink over the complete cell side."""
    cursor = start
    for left, right in sorted(segments):
        if right <= cursor:
            continue
        if left > cursor + 0.65:
            return False
        cursor = right
        if cursor >= end - 0.65:
            return True
    return False


class OutsideScope(ValueError):
    pass


class Unverified(ValueError):
    pass


def ordinary_grid(page):
    """Decide membership before extracting the proposed values or reading any reference."""
    if (
        page.rotation
        or page.images
        or page.annots
        or not page.chars
        or page.mediabox[:2] != (0, 0)
        or tuple(visible_box(page)) != tuple(page.mediabox)
    ):
        raise OutsideScope(
            "Choose upright pages with selectable text and no images or annotations."
        )
    if page.width * page.height > 10_000_000 or len(page.chars) > 100_000:
        raise OutsideScope("This page exceeds the ordinary table size limit.")
    if page.curves:
        raise OutsideScope(
            "This page includes graphics or filled regions that need independent review."
        )
    physical = physical_page(page)
    tables = physical.find_tables()
    if len(tables) != 1:
        raise OutsideScope(
            "Each selected page must contain one table with a complete printed grid."
        )
    table = tables[0]
    xs = sorted({x for l, _, r, _ in table.cells for x in (l, r)})
    ys = sorted({y for _, t, _, b in table.cells for y in (t, b)})
    nr, nc = len(ys) - 1, len(xs) - 1
    if nr < 2 or nc < 2 or nr * nc > 10000 or len(table.cells) != nr * nc:
        raise OutsideScope(
            "Use an unmerged rectangular grid with at least two rows and columns."
        )
    if set(table.cells) != {
        (l, t, r, b) for l, r in zip(xs, xs[1:]) for t, b in zip(ys, ys[1:])
    }:
        raise OutsideScope("The table contains split or merged cells.")
    edges = physical.edges
    if any(
        min(edge["width"], edge["height"]) <= 1
        and max(edge["width"], edge["height"]) > 2
        and (
            edge["x0"] < xs[0] - 1
            or edge["x1"] > xs[-1] + 1
            or edge["top"] < ys[0] - 1
            or edge["bottom"] > ys[-1] + 1
        )
        for edge in edges
    ):
        raise OutsideScope("Some printed lines extend outside the complete table.")
    for axis, values, start, end in [
        ("h", ys, xs[0], xs[-1]),
        ("v", xs, ys[0], ys[-1]),
    ]:
        pos, low, high = ("top", "x0", "x1") if axis == "h" else ("x0", "top", "bottom")
        for val in values:
            segments = [
                (e[low], e[high])
                for e in edges
                if e["orientation"] == axis and abs(e[pos] - val) < 0.65
            ]
            if not ruled(segments, start, end):
                raise OutsideScope("Some printed row or column borders are incomplete.")
    lines = {}
    for ch in page.chars:
        if not ch["text"].strip():
            continue
        if (
            not ch["upright"]
            or ch["matrix"][0] <= 0
            or ch["matrix"][3] <= 0
            or abs(ch["matrix"][1]) + abs(ch["matrix"][2]) > 0.001
        ):
            raise OutsideScope("Rotated or slanted text needs independent review.")
        x = (ch["x0"] + ch["x1"]) / 2
        y = (ch["top"] + ch["bottom"]) / 2
        if ch["bottom"] <= ys[0]:
            key = "heading"
        elif ch["top"] >= ys[-1]:
            key = "footer"
        else:
            i, j = bisect_right(ys, y) - 1, bisect_right(xs, x) - 1
            if not (
                0 <= i < nr
                and 0 <= j < nc
                and xs[j] - 0.1 <= ch["x0"] <= ch["x1"] <= xs[j + 1] + 0.1
                and ys[i] - 0.1 <= ch["top"] <= ch["bottom"] <= ys[i + 1] + 0.1
            ):
                raise OutsideScope("Text crosses a printed cell boundary.")
            key = (i, j)
        baseline = ch["matrix"][5]
        lo, hi = lines.get(key, (baseline, baseline))
        lines[key] = (min(lo, baseline), max(hi, baseline))
        if lines[key][1] - lines[key][0] > 2:
            raise OutsideScope(
                "Use one line per cell and at most one title and footer line."
            )
    if not any(isinstance(k, tuple) for k in lines):
        raise OutsideScope("No selectable text was found inside the grid.")
    return table, xs, ys


def visible_print(native, *, detached_images=False, text_forms=False):
    """Require each source character to contribute visible ink to the rendered page."""
    raw = pdfium.raw
    objects = list(native.get_objects())
    if text_forms:
        # The Word caller independently verifies each form resource and permits only text leaves.
        objects = [obj for obj in objects if obj.type != raw.FPDF_PAGEOBJ_FORM]
    if detached_images:
        text_bounds = [o.get_bounds() for o in objects if o.type == raw.FPDF_PAGEOBJ_TEXT]
        for obj in objects:
            if obj.type == raw.FPDF_PAGEOBJ_IMAGE:
                l, b, r, t = obj.get_bounds()
                if any(min(r, x1) > max(l, x0) and min(t, y1) > max(b, y0)
                       for x0, y0, x1, y1 in text_bounds):
                    raise Unverified("An image overlaps the original text.")
        objects = [o for o in objects if o.type != raw.FPDF_PAGEOBJ_IMAGE]
    if len(objects) > 20000 or any(
        o.type not in (raw.FPDF_PAGEOBJ_TEXT, raw.FPDF_PAGEOBJ_PATH) for o in objects
    ):
        raise Unverified("This page contains unsupported layered content.")
    text_objects = []
    extents = []
    for obj in objects:
        if obj.type == raw.FPDF_PAGEOBJ_TEXT:
            text_objects.append(obj)
            extents.append(obj.get_bounds())
        else:
            fill, stroke = ctypes.c_int(), ctypes.c_int()
            if not raw.FPDFPath_GetDrawMode(obj, fill, stroke):
                raise Unverified("A printed path could not be inspected.")
            l, b, r, t = obj.get_bounds()
            if (
                fill.value
                and min(r - l, t - b) > 2
                and any(
                    min(r, x1) > max(l, x0) and min(t, y1) > max(b, y0)
                    for x0, y0, x1, y1 in extents
                )
            ):
                raise Unverified("A filled shape overlaps previously printed text.")
    scale = min(2, math.sqrt(4_000_000 / (native.get_width() * native.get_height())))

    def raster():
        with closing(native.render(scale=scale)) as bitmap:
            return bitmap.to_pil().convert("RGB")

    original = raster()
    try:
        for obj in text_objects:
            if not raw.FPDFPageObj_SetIsActive(obj, False):
                raise Unverified(
                    "The page text could not be checked against its rendering."
                )
        without = raster()
    finally:
        for obj in text_objects:
            raw.FPDFPageObj_SetIsActive(obj, True)
    channels = ImageChops.difference(original, without).split()
    ink = ImageChops.lighter(
        ImageChops.lighter(channels[0], channels[1]), channels[2]
    ).point(lambda p: 255 if p > 24 else 0)
    with closing(native.get_textpage()) as text:
        for i in range(text.count_chars()):
            code = raw.FPDFText_GetUnicode(text, i)
            if not code or chr(code).isspace():
                continue
            l, b, r, t = text.get_charbox(i)
            box = (
                math.floor(l * scale),
                math.floor((native.get_height() - t) * scale),
                math.ceil(r * scale),
                math.ceil((native.get_height() - b) * scale),
            )
            if not (
                0 <= box[0] < box[2] <= ink.width
                and 0 <= box[1] < box[3] <= ink.height
                and ink.crop(box).getbbox()
            ):
                raise Unverified(
                    "Some selectable characters have no confirmed printed ink."
                )


def checked_page(page, native, table, xs, ys):
    if native.get_rotation() or any(
        abs(a - b) > 0.02
        for a, b in zip(native.get_mediabox(), (0, 0, page.width, page.height))
    ):
        raise Unverified("The original page coordinates do not agree.")
    for obj in native.get_objects():
        if obj.type == pdfium.raw.FPDF_PAGEOBJ_TEXT:
            rgba = [ctypes.c_uint() for _ in range(4)]
            if (
                pdfium.raw.FPDFTextObj_GetTextRenderMode(obj) != 0
                or not pdfium.raw.FPDFPageObj_GetFillColor(obj, *rgba)
                or rgba[-1].value != 255
            ):
                raise Unverified("Text visibility could not be confirmed.")
    visible_print(native)
    values = table.extract(x_tolerance=2, y_tolerance=3)
    cells = []
    with closing(native.get_textpage()) as text:
        for i, (top, bottom) in enumerate(zip(ys, ys[1:])):
            for j, (left, right) in enumerate(zip(xs, xs[1:])):
                expected = values[i][j] or ""
                observed = text.get_text_bounded(
                    left, page.height - bottom, right, page.height - top
                ).strip()
                # A single original baseline was established before reading.
                # PDFium can insert line breaks between adjacent CJK font runs.
                observed = re.sub(
                    r"(?<=[\u3400-\u9fff])[\r\n]+(?=[\u3400-\u9fff])", "", observed
                )
                # Some printers map a Kangxi radical to the identical printed
                # ideograph and preserve the intended text in ActualText.
                original = expected.strip()
                agrees = len(observed) == len(original) and all(
                    a == b
                    or (
                        0x2F00 <= ord(a) <= 0x2FD5
                        and unicodedata.normalize("NFKC", a) == b
                    )
                    for a, b in zip(original, observed)
                )
                if not agrees or any(
                    unicodedata.category(c) in ("Cc", "Cs", "Co") or c == "\ufffd"
                    for c in expected
                ):
                    raise Unverified(
                        "A printed value could not be confirmed by the second PDF reader."
                    )
                cells.append(dict(r=i, c=j, rs=1, cs=1, text=observed))
    return dict(
        cells=cells,
        widths=[b - a for a, b in zip(xs, xs[1:])],
        heights=[b - a for a, b in zip(ys, ys[1:])],
        bbox=list(table.bbox),
        method="ordinary",
    )


def selected_tables(path, selected, max_cells, reader):
    from source_context import page_context

    tables = []
    seen_fonts = set()
    used = 0
    with pdfplumber.open(path) as doc, pdfium.PdfDocument(path) as native:
        for index in selected:
            pg = doc.pages[index]
            try:
                table, xs, ys = ordinary_grid(pg)
                try:
                    check_page_fonts(reader.pages[index], seen_fonts)
                except FontEvidenceError as error:
                    raise Unverified(str(error)) from error
                used += (len(xs) - 1) * (len(ys) - 1)
                if used > max_cells:
                    raise OutsideScope(
                        "The selected pages exceed the workbook cell limit."
                    )
                with closing(native[index]) as n:
                    item = checked_page(pg, n, table, xs, ys)
                item.update(page=index + 1, index=1)
                item["sourceContext"] = page_context(pg, [item])
                tables.append(item)
            except (OutsideScope, Unverified) as err:
                raise type(err)(f"Page {index+1}. {err}") from err
            finally:
                pg.close()
    return tables
