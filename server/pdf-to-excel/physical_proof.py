"""Recover a model's row-count error when all native borders and cell readings agree."""

from contextlib import closing
from itertools import accumulate
from pathlib import Path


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


def terminal_grid_bottom(verticals, bottom, last_row_top, chars):
    """A detached bottom rule is unambiguous only if all dividers end together.

    Restrict this case to a thin, empty strip below a fully ruled last row.
    A missing divider, isolated broken corner or text crossing the tips makes
    the ordinary continuous-border check apply instead.
    """
    ends = [
        max((end for start, end in segments if start < bottom and end > last_row_top), default=0)
        for segments in verticals
    ]
    first, last = min(ends), max(ends)
    row_height = bottom - last_row_top
    if first <= last_row_top or last - first > 0.1:
        return bottom
    if not 0 < bottom - first <= min(2, row_height / 12):
        return bottom
    if any(c["text"].strip() and c["top"] < bottom and c["bottom"] > first for c in chars):
        return bottom
    return first


def verified_grid(model, physical, page, pdf):
    from layout_tables import overlap, physical_page
    import pypdfium2
    from pdfplumber.utils import extract_text

    nr, nc = len(physical["heights"]), len(physical["widths"])
    frame = physical["bbox"]
    if not (
        physical.get("closedGrid")
        and 8 <= nr <= 250
        and 3 <= nc <= 30
        and nr * nc <= 4000
        and len(model["widths"]) == nc
        and overlap(frame, model["bbox"]) >= 0.97
        and max(abs(a - b) for a, b in zip(frame, model["bbox"])) <= 4
    ):
        return None
    if page.rotation or page.mediabox[:2] != (0, 0) or page.annots:
        return None
    if not Path(pdf).is_file():
        return None
    x0, y0, x1, y1 = frame
    xs = list(accumulate(physical["widths"], initial=x0))
    ys = list(accumulate(physical["heights"], initial=y0))
    if abs(xs[-1] - x1) > 0.15 or abs(ys[-1] - y1) > 0.15:
        return None
    edges = physical_page(page).edges
    hs = [
        [
            (e["x0"], e["x1"])
            for e in edges
            if e["orientation"] == "h" and abs(e["top"] - y) < 0.65
        ]
        for y in ys
    ]
    vs = [
        [
            (e["top"], e["bottom"])
            for e in edges
            if e["orientation"] == "v" and abs(e["x0"] - x) < 0.65
        ]
        for x in xs
    ]
    ink_bottom = terminal_grid_bottom(vs, y1, ys[-2], page.chars)
    if any(
        not ruled(segments, start, end)
        for segments, start, end in [
            (hs[0], x0, x1),
            (hs[-1], x0, x1),
            (vs[0], y0, ink_bottom),
            (vs[-1], y0, ink_bottom),
        ]
    ):
        return None
    with pypdfium2.PdfDocument(pdf) as doc, closing(
        doc[page.page_number - 1]
    ) as pg, closing(pg.get_textpage()) as native:
        left, bottom, right, top = pg.get_mediabox()
        if (
            (left, bottom) != (0, 0)
            or pg.get_rotation()
            or abs(top - page.mediabox[3]) > 0.05
        ):
            return None
        output = []
        for c in physical["cells"]:
            i, j = c["r"], c["c"]
            last_i = i + c["rs"]
            last_j = j + c["cs"]
            l, t, r, b = xs[j], ys[i], xs[last_j], ys[last_i]
            if not (
                ruled(hs[i], l, r)
                and ruled(hs[last_i], l, r)
                and ruled(vs[j], t, min(b, ink_bottom))
                and ruled(vs[last_j], t, min(b, ink_bottom))
            ):
                return None
            actual = native.get_text_bounded(l, top - b, r, top - t)
            text = c["text"]
            if " ".join(actual.split()) != " ".join(text.split()):
                if "".join(actual.split()) != "".join(text.split()):
                    return None
                # A small font can have visible word gaps narrower than the
                # default extraction tolerance. Require the independent reader
                # and a second native-glyph pass to agree on every word break.
                chars = [
                    g for g in page.within_bbox((l, t, r, b)).chars if g.get("upright")
                ]
                if not chars:
                    return None
                precise = extract_text(chars, x_tolerance=1, y_tolerance=3)
                if " ".join(precise.split()) != " ".join(actual.split()):
                    return None
                text = precise
            output.append(dict(c, text=text))
    if len(model["heights"]) == nr:
        return restore_column_text(model, output)
    return dict(physical, cells=output)


def restore_column_text(model, verified_cells):
    """Move text across row boundaries only if both entire column readings agree.

    Preserve model topology and require matching physical spans for every edit.
    Source-only populated cells or a missing value invalidate the repair.
    """
    physical = {(c["r"], c["c"]): c for c in verified_cells}
    cells = sorted(model["cells"], key=lambda c: (c["r"], c["c"]))
    original_columns, source_columns = {}, {}
    corrected = []
    changed = False
    for c in cells:
        source = physical.pop((c["r"], c["c"]), None)
        before = c["text"]
        after = source["text"] if source else ""
        if " ".join(before.split()) != " ".join(after.split()):
            if not source or (c["rs"], c["cs"]) != (source["rs"], source["cs"]):
                return None
            corrected.append(dict(c, text=after))
            changed = True
        else:
            corrected.append(c)
        original_columns.setdefault(c["c"], []).extend(before.split())
        source_columns.setdefault(c["c"], []).extend(after.split())
    if not changed or any(c["text"].strip() for c in physical.values()):
        return None
    if original_columns != source_columns:
        return None
    return dict(model, cells=corrected)


def recover(model, native, page, source):
    """Return a unique source-certified grid; preserve the default route on error."""
    from pypdfium2 import PdfiumError

    try:
        matches = [
            v
            for t in native
            if (v := verified_grid(model, t, page, source)) is not None
        ]
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        AttributeError,
        PdfiumError,
    ):
        return None
    return matches[0] if len(matches) == 1 else None
