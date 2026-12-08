"""Verify and refine an operator-built editable slide against measured source ink."""

from math import ceil, floor
import numpy as np
from pptx.util import Pt
from slide_export import restore_point


def source_boxes(page, image_size, points, angle, regions):
    import pymupdf

    w, h = image_size
    scale = w / points[0]
    pix = page.get_pixmap(
        matrix=pymupdf.Matrix(scale, scale), colorspace=pymupdf.csGRAY
    )
    gray = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width)
    boxes = []
    for l, t, r, b in regions:
        corners = [restore_point(x, y, w, h, angle) for x in (l, r) for y in (t, b)]
        x0 = max(0, floor(min(x for x, y in corners)) - 2)
        y0 = max(0, floor(min(y for x, y in corners)) - 2)
        x1 = ceil(max(x for x, y in corners)) + 2
        y1 = ceil(max(y for x, y in corners)) + 2
        rows, cols = np.where(gray[y0:y1, x0:x1] < 155)
        if not rows.size:
            raise ValueError("Missing source ink")
        boxes.append(
            [
                (cols.min() + x0) / scale,
                (rows.min() + y0) / scale,
                (cols.max() + 1 + x0) / scale,
                (rows.max() + 1 + y0) / scale,
            ]
        )
    return boxes


def printed_lines(page):
    import pymupdf

    pix = page.get_pixmap(matrix=pymupdf.Matrix(2, 2), alpha=False)
    rgb = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
    result = []
    # Spacing between native glyphs is measurable. Suppress synthetic spaces
    # inserted by the PDF extractor while preserving encoded literal spaces.
    flags = pymupdf.TEXTFLAGS_DICT | pymupdf.TEXT_INHIBIT_SPACES
    for block in page.get_text("dict", flags=flags)["blocks"]:
        for line in block.get("lines", []):
            text = "".join(s["text"] for s in line["spans"])
            l, t, r, b = line["bbox"]
            x = max(0, floor(2 * l) - 3)
            y = max(0, floor(2 * t) - 3)
            crop = rgb[y : ceil(2 * b) + 3, x : ceil(2 * r) + 3].astype(float)
            edge = np.concatenate((crop[0], crop[-1], crop[:, 0], crop[:, -1]))
            bg = np.median(edge, axis=0)
            if np.quantile(abs(edge - bg), 0.95) > 12:
                raise ValueError("Printed text overlaps another object")
            mask = np.max(abs(crop - bg), axis=2) > 30
            padded = np.pad(mask.astype(np.uint8), 1)
            neighbors = sum(
                padded[j : j + mask.shape[0], k : k + mask.shape[1]]
                for j in range(3)
                for k in range(3)
            )
            rr, cc = np.where(mask & (neighbors >= 3))
            if not rr.size:
                raise ValueError("Missing editable glyphs")
            result.append(
                (
                    text,
                    [
                        (x + cc.min()) / 2,
                        (y + rr.min()) / 2,
                        (x + cc.max() + 1) / 2,
                        (y + rr.max() + 1) / 2,
                    ],
                )
            )
    return result


def measure_shapes(prs, desired, printed, *, refine=False):
    if len(prs.slides) != 1:
        raise ValueError("Expected one slide")
    shapes = [s for s in prs.slides[0].shapes if s.has_text_frame]
    if len(shapes) != len(desired) or len(printed) != len(desired):
        raise ValueError("Incomplete slide")
    remaining = list(printed)
    errors = []
    for shape, target in zip(shapes, desired):
        matches = [
            (max(abs(x - y) for x, y in zip(target, box)), i)
            for i, (text, box) in enumerate(remaining)
            if text == shape.text
        ]
        if not matches:
            raise ValueError("Forward text differs from the editable source")
        matches.sort()
        if len(matches) > 1 and matches[0][0] == matches[1][0]:
            raise ValueError("Ambiguous printed text")
        err, i = matches[0]
        _, observed = remaining.pop(i)
        errors.append(float(err))
        if not refine:
            continue
        delta = np.array(target) - observed
        run = shape.text_frame.paragraphs[0].runs[0]
        props = run._r.get_or_add_rPr()
        adjustment = (delta[2] - delta[0]) / max(1, len(shape.text) - 1)
        if abs(adjustment) > run.font.size.pt * 0.2:
            raise ValueError("Unsupported tracking adjustment")
        props.set("spc", str(int(props.get("spc", "0")) + round(adjustment * 100)))
        shape.left += Pt(delta[0])
        shape.top += Pt((delta[1] + delta[3]) / 2)
    return errors
