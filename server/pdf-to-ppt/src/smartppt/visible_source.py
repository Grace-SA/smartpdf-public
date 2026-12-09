"""Keep hidden PDF layers and overpainted text out of editable objects."""

import ctypes
import math
from contextlib import closing
from PIL import ImageChops
import numpy as np
from .layout import page_background
import pypdfium2 as pdfium


def overlaps(a, b):
    return a[0] < b[2] and a[2] > b[0] and a[1] < b[3] and a[3] > b[1]


def visible_runs(page, objects, runs, removable, excluded=()):
    raw = pdfium.raw
    ptr = lambda obj: ctypes.cast(obj.raw, ctypes.c_void_p).value
    positions = {ptr(obj): i for i, obj in enumerate(objects)}
    bounds = [obj.get_bounds() for obj in objects]
    allowed = set()
    for obj in removable:
        index = positions.get(ptr(obj))
        rgba = [ctypes.c_uint() for _ in range(4)]
        clip = raw.FPDFPageObj_GetClipPath(obj)
        if (
            index is None
            or raw.FPDFTextObj_GetTextRenderMode(obj) != 0
            or (clip and raw.FPDFClipPath_CountPaths(clip) > 0)
            or not raw.FPDFPageObj_GetFillColor(obj, *rgba)
            or rgba[3].value != 255
            or any(overlaps(bounds[index], rect) for rect in excluded)
            or any(overlaps(bounds[index], later) for later in bounds[index + 1 :])
        ):
            continue
        allowed.add(ptr(obj))
    if allowed:
        # Removing disjoint candidate objects produces a mask of their actual
        # visible contribution. This also catches text matching its background
        # and hidden optional-content layers without exporting their strings.
        source = page_background(page, [], max_side=2200, annotations=True)
        removed = page_background(
            page,
            [o for o in removable if ptr(o) in allowed],
            max_side=2200,
            annotations=True,
        )
        ink = np.asarray(ImageChops.difference(source, removed)).max(axis=2) >= 12
        w, h = page.get_size()
        sx, sy = source.width / w, source.height / h
        with closing(page.get_textpage()) as tp:
            for run in runs:
                key = run["object_id"]
                if key not in allowed:
                    continue
                for i in range(run["index"], run["end_index"]):
                    char = raw.FPDFText_GetUnicode(tp, i)
                    if char and chr(char).isspace():
                        continue
                    left, bottom, right, top = tp.get_charbox(i)
                    region = ink[
                        max(0, math.floor((h - top) * sy)) : math.ceil(
                            (h - bottom) * sy
                        ),
                        max(0, math.floor(left * sx)) : math.ceil(right * sx),
                    ]
                    if not region.any():
                        allowed.discard(key)
                        break
    return [r for r in runs if r["object_id"] in allowed], [
        o for o in removable if ptr(o) in allowed
    ]
