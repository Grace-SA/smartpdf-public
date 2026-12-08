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
        and len(model["heights"]) != nr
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
    if any(
        not ruled(segments, start, end)
        for segments, start, end in [
            (hs[0], x0, x1),
            (hs[-1], x0, x1),
            (vs[0], y0, y1),
            (vs[-1], y0, y1),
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
                and ruled(vs[j], t, b)
                and ruled(vs[last_j], t, b)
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
    return dict(physical, cells=output)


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
