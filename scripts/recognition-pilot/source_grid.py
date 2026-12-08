"""Align a local OCR table after independent cloud readings agree with its source pixels.

The caller supplies recognizer output, never a reference answer. No network calls
occur here. This operator experiment is outside the customer conversion routes.
"""

import sys
from pathlib import Path

from PIL import ImageChops
from ledger_specimens import frame_image
from local_scan import corroborate_numbers
from specimens import SIZE

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server/pdfword"))
from grid_ocr_process import cell_typography, grid_edges


def align(raster, local_rows, readings):
    if (
        len(readings) != 2
        or not local_rows
        or not all(isinstance(row, list) for row in local_rows)
    ):
        return None
    rgb = raster.convert("RGB")
    red, green, blue = rgb.split()
    if (
        max(
            ImageChops.difference(a, b).getextrema()[1]
            for a, b in ((red, green), (green, blue))
        )
        > 12
    ):
        return None
    gray = rgb.convert("L")
    edges = grid_edges(gray)
    if not edges:
        return None
    xs, ys = edges
    nr, nc = len(ys) - 1, len(xs) - 1
    if len(local_rows) != nr or any(len(row) != nc for row in local_rows):
        return None
    count = nr * nc
    for result in readings:
        if (
            not isinstance(result, dict)
            or result.get("uncertain") is not False
            or not isinstance(result.get("objects"), list)
            or len(result["objects"]) != count
        ):
            return None
    _, left, top, px, py, scale = frame_image(rgb, SIZE)
    cells = []
    numeric_crops = []
    for r, row in enumerate(local_rows):
        for c, text in enumerate(row):
            if not isinstance(text, str) or not text.strip() or len(text) > 160:
                return None
            x0, y0 = xs[c] + 3, ys[r] + 3
            crop = gray.crop((x0, y0, xs[c + 1] - 2, ys[r + 1] - 2))
            ink = crop.point(lambda v: 255 if v < 190 else 0).getbbox()
            if not ink:
                return None
            x, y, right, bottom = ink
            source_box = (
                px + (x0 + x - left) * scale,
                py + (y0 + y - top) * scale,
                px + (x0 + right - left) * scale,
                py + (y0 + bottom - top) * scale,
            )
            for result in readings:
                obj = result["objects"][r * nc + c]
                if not isinstance(obj, dict) or (
                    obj.get("kind"),
                    obj.get("text"),
                    obj.get("row"),
                    obj.get("col"),
                    obj.get("rowspan"),
                    obj.get("colspan"),
                ) != ("cell", text, r, c, 1, 1):
                    return None
                box = obj.get("box")
                if (
                    not isinstance(box, list)
                    or len(box) != 4
                    or any(type(v) is not int for v in box)
                ):
                    return None
                if max(abs(a - b) for a, b in zip(box, source_box)) > 8:
                    return None
            # OCR must use the original ink at source resolution. Provider boxes
            # have already passed the independent geometry and ownership checks.
            numeric_crops.append(
                dict(text=text, box=[x0 + x, y0 + y, x0 + right, y0 + bottom])
            )
            style = cell_typography(crop, text)
            if (
                not style
                or style["ink_left"] >= (xs[c + 1] - xs[c]) / 2
                or not 0 < style["ink_baseline"] <= (ys[r + 1] - ys[r]) / 2
            ):
                return None
            cells.append(
                dict(
                    row=r, col=c, rowspan=1, colspan=1, text=text, header=False, **style
                )
            )
    if not corroborate_numbers(rgb, numeric_crops):
        return None
    return dict(
        kind="table",
        source="verified-grid",
        verification="local-table-two-cloud-readings-and-source-pixels",
        rows=nr,
        cols=nc,
        cells=cells,
        bbox=[xs[0] / 2, ys[0] / 2, xs[-1] / 2, ys[-1] / 2],
        widths=[(b - a) / 2 for a, b in zip(xs, xs[1:])],
        row_heights=[(b - a) / 2 for a, b in zip(ys, ys[1:])],
    )
