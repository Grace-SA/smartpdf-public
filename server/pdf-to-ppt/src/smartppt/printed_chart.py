"""Identify rectangular printed PDF paths."""

import ctypes
import pypdfium2.raw as raw


def rectangle(obj):
    if obj.type != raw.FPDF_PAGEOBJ_PATH or raw.FPDFPath_CountSegments(obj) != 5:
        return None
    fill, stroke = ctypes.c_int(), ctypes.c_int()
    if (
        not raw.FPDFPath_GetDrawMode(obj, fill, stroke)
        or not fill.value
        or stroke.value
    ):
        return None
    matrix = obj.get_matrix()
    points = []
    for index in range(5):
        seg = raw.FPDFPath_GetPathSegment(obj, index)
        if raw.FPDFPathSegment_GetType(seg) != (
            raw.FPDF_SEGMENT_MOVETO if index == 0 else raw.FPDF_SEGMENT_LINETO
        ):
            return None
        x, y = ctypes.c_float(), ctypes.c_float()
        if not raw.FPDFPathSegment_GetPoint(seg, x, y):
            return None
        points.append(tuple(round(v, 3) for v in matrix.on_point(x.value, y.value)))
    left, bottom, right, top = (round(v, 3) for v in obj.get_bounds())
    corners = {(left, bottom), (right, bottom), (left, top), (right, top)}
    if len(corners) != 4 or set(points[:4]) != corners or points[-1] != points[0]:
        return None
    if any(x != u and y != v for (x, y), (u, v) in zip(points, points[1:])):
        return None
    rgba = [ctypes.c_uint() for _ in range(4)]
    if not raw.FPDFPageObj_GetFillColor(obj, *rgba) or rgba[-1].value != 255:
        return None
    if (
        raw.FPDFPageObj_GetClipPath(obj)
        and raw.FPDFClipPath_CountPaths(raw.FPDFPageObj_GetClipPath(obj)) > 0
    ):
        return None
    return (left, bottom, right, top), tuple(v.value for v in rgba[:3]), obj
