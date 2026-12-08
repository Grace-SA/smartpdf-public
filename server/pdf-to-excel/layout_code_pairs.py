"""Recover a clipped directory of aligned identifier/name pairs from native PDF text."""

from contextlib import closing
from ctypes import byref, c_uint
from pathlib import Path
from statistics import median

import pypdfium2 as pdfium
import pypdfium2.raw as raw
from pdfplumber.utils import extract_text


def recover(table, page, source):
    # Require some independent evidence that a table exists before examining a
    # borderless page. Preserve the original result on ambiguous documents.
    if (
        len(table["widths"]) != 2
        or not 8 <= len(table["heights"]) <= 250
        or page.rotation
        or page.images
        or page.edges
        or page.annots
        or tuple(page.mediabox) != tuple(page.cropbox)
        or page.mediabox[:2] != (0, 0)
        or len(page.chars) > 16000
        or not Path(source).is_file()
        or any(c["rs"] != 1 or c["cs"] != 1 for c in table["cells"])
    ):
        return table
    try:
        with pdfium.PdfDocument(source) as doc, closing(
            doc[page.page_number - 1]
        ) as pg, closing(pg.get_textpage()) as textpage:
            return from_objects(table, page, pg, textpage) or table
    except (pdfium.PdfiumError, ValueError, IndexError, RuntimeError):
        return table


def from_objects(table, page, pg, textpage):
    if pg.get_rotation() or pg.get_size() != (page.width, page.height):
        return None
    rows = {}
    for obj in pg.get_objects():
        if obj.type != raw.FPDF_PAGEOBJ_TEXT:
            return None
        channels = [c_uint() for _ in range(4)]
        if (
            raw.FPDFTextObj_GetTextRenderMode(obj) != 0
            or not raw.FPDFPageObj_GetFillColor(obj, *(byref(c) for c in channels))
            or channels[3].value != 255
            or max(c.value for c in channels[:3]) > 180
        ):
            return None
        obj.textpage = textpage
        value = " ".join(obj.extract().split())
        if not value:
            continue
        matrix = obj.get_matrix()
        if (
            abs(matrix.b) > 1e-6
            or abs(matrix.c) > 1e-6
            or matrix.a <= 0
            or matrix.d <= 0
        ):
            return None
        l, b, r, t = obj.get_bounds()
        rows.setdefault(round(page.height - matrix.f, 1), []).append(
            (l, page.height - t, r, page.height - b, value)
        )
    lines = [sorted(row) for _, row in sorted(rows.items())]
    start = next(
        (
            i
            for i, row in enumerate(lines)
            if row[0][4].isascii() and row[0][4].isdigit()
        ),
        len(lines),
    )
    head, body = lines[:start], lines[start:]
    if not (1 <= len(head) <= 3 and 8 <= len(body) <= 250):
        return None
    n = len(body[0])
    if n not in (4, 6, 8, 10) or any(len(row) != n for row in body):
        return None
    if any(
        not all(v[4].isascii() and v[4].isdigit() for v in row[::2])
        or not all(any(ch.isalpha() for ch in v[4]) for v in row[1::2])
        for row in body
    ):
        return None
    # Numeric columns are stable left- or centre-aligned codes. Each header
    # over a code must be centred on it; the paired label lies to its right.
    # A directory repeats its parent identifiers down the page. Independent
    # side-by-side lists with a different identifier on each row stay separate.
    for col in range(0, n, 2):
        members = {(row[col][4], row[col + 1][4]) for row in body}
        ids = {ident for ident, _ in members}
        if len(ids) != len(members):
            return None
        if col < n - 2 and len(ids) > len(body) // 2:
            return None
        if col == n - 2 and len(ids) < 4:
            return None
    centers = []
    for col in range(0, n, 2):
        mids = [(row[col][0] + row[col][2]) / 2 for row in body]
        if max(mids) - min(mids) > 2:
            return None
        centers.append(median(mids))
    header = [[] for _ in range(n)]
    for row in head:
        for item in row:
            mid = (item[0] + item[2]) / 2
            options = [2 * k for k, x in enumerate(centers) if abs(x - mid) < 2]
            if not options:
                options = [
                    2 * k + 1
                    for k, x in enumerate(centers)
                    if x < mid and (k + 1 == len(centers) or mid < centers[k + 1])
                ]
            if len(options) != 1 or not any(c.isalpha() for c in item[4]):
                return None
            header[options[0]].append(item)
    if not all(header):
        return None
    cells = [header] + [[[field] for field in row] for row in body]
    xmin = [min(v[0] for row in cells for v in row[j]) for j in range(n)]
    xmax = [max(v[2] for row in cells for v in row[j]) for j in range(n)]
    ymin = [min(v[1] for col in row for v in col) for row in cells]
    ymax = [max(v[3] for col in row for v in col) for row in cells]

    def bounds(starts, ends):
        if any(right + 0.5 >= left for right, left in zip(ends, starts[1:])):
            return []
        return [
            starts[0] - 0.25,
            *[(a + b) / 2 for a, b in zip(ends, starts[1:])],
            ends[-1] + 0.25,
        ]

    xs, ys = bounds(xmin, xmax), bounds(ymin, ymax)
    if not xs or not ys:
        return None
    values = [[" ".join(v[4] for v in group) for group in row] for row in cells]
    # Every pre-existing column must fully survive, in sequence, in one
    # unambiguous column pair. A model row may have concatenated two records.
    old = [[] for _ in range(2)]
    for c in sorted(table["cells"], key=lambda c: (c["r"], c["c"])):
        old[c["c"]].extend(c["text"].split())
    preserved = sum(
        all([s for row in values for s in row[j + k].split()] == old[k] for k in (0, 1))
        for j in range(0, n, 2)
    )
    if preserved != 1:
        return None
    # Assign each original native glyph using the measured gutters. PDFium
    # text-object strings and the independently positioned glyphs must agree.
    from bisect import bisect_right

    glyphs = {}
    for glyph in page.chars:
        if not glyph["text"].strip():
            continue
        col = bisect_right(xs, (glyph["x0"] + glyph["x1"]) / 2) - 1
        row = bisect_right(ys, (glyph["top"] + glyph["bottom"]) / 2) - 1
        if not (0 <= col < n and 0 <= row < len(cells)) or not glyph["upright"]:
            return None
        glyphs.setdefault((row, col), []).append(glyph)
    output = []
    for i, row in enumerate(values):
        for j, value in enumerate(row):
            ink = extract_text(glyphs.get((i, j), []), x_tolerance=1.5, y_tolerance=2)
            if " ".join(ink.split()) != value:
                return None
            output.append(dict(r=i, c=j, rs=1, cs=1, text=value))
    return dict(
        cells=output,
        widths=[b - a for a, b in zip(xs, xs[1:])],
        heights=[b - a for a, b in zip(ys, ys[1:])],
        bbox=[xs[0], ys[0], xs[-1], ys[-1]],
        method="native-code-pairs",
        sourceGeometry=True,
        headerRows=1,
    )
