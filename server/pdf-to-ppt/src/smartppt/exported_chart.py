"""Read labelled single-series Office plots from native PDF paths and ink-checked text."""

import ctypes
from dataclasses import dataclass
from math import atan2, degrees, dist
import re

import pypdfium2.raw as raw
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE
from pptx.util import Pt

from .printed_chart import rectangle


@dataclass
class Path:
    obj: object
    kinds: list
    points: list
    fill: bool
    color: tuple


def path(obj):
    if obj.type != raw.FPDF_PAGEOBJ_PATH:
        return None
    fill, stroke = ctypes.c_int(), ctypes.c_int()
    if not raw.FPDFPath_GetDrawMode(obj, fill, stroke) or bool(fill.value) == bool(
        stroke.value
    ):
        return None
    rgba = [ctypes.c_uint() for _ in range(4)]
    getter = (
        raw.FPDFPageObj_GetFillColor if fill.value else raw.FPDFPageObj_GetStrokeColor
    )
    if not getter(obj, *rgba):
        return None
    n = raw.FPDFPath_CountSegments(obj)
    if not 2 <= n <= 256:
        return None
    points, kinds = [], []
    matrix = obj.get_matrix()
    for i in range(n):
        segment = raw.FPDFPath_GetPathSegment(obj, i)
        x, y = ctypes.c_float(), ctypes.c_float()
        if not raw.FPDFPathSegment_GetPoint(segment, x, y):
            return None
        points.append(tuple(matrix.on_point(x.value, y.value)))
        kinds.append(raw.FPDFPathSegment_GetType(segment))
    return Path(obj, kinds, points, bool(fill.value), tuple(x.value for x in rgba))


def center(run):
    l, b, r, t = run["box"]
    return ((l + r) / 2, (b + t) / 2)


def contained(bounds, outer, pad=0):
    l, b, r, t = bounds
    return (
        outer[0] - pad <= l <= r <= outer[2] + pad
        and outer[1] - pad <= b <= t <= outer[3] + pad
    )


def unique(items):
    return items[0] if len(items) == 1 else None


def numeric(run):
    s = run["text"].strip()
    return int(s) if re.fullmatch(r"0|[1-9][0-9]{0,6}", s) else None


def cartesian(colored, labels):
    bars = [rectangle(p.obj) for p in colored]
    if all(bars) and len(bars) >= 2:
        bars.sort(key=lambda v: v[0][0])
        if max(v[0][1] for v in bars) - min(v[0][1] for v in bars) > 0.6:
            return None
        points = [((l + r) / 2, t) for (l, b, r, t), _, _ in bars]
        colors = [color for _, color, _ in bars]
        kind = XL_CHART_TYPE.COLUMN_CLUSTERED
    else:
        edges = [p for p in colored if not p.fill and p.kinds == [2, 0]]
        edges.sort(key=lambda p: p.points[0][0])
        if not edges or any(
            a.points[-1] != b.points[0] for a, b in zip(edges, edges[1:])
        ):
            return None
        points = [edges[0].points[0]] + [p.points[1] for p in edges]
        if any(b[0] <= a[0] for a, b in zip(points, points[1:])):
            return None
        for p in colored:
            if p in edges:
                continue
            l, b, r, t = p.obj.get_bounds()
            if max(r - l, t - b) > 16 or not any(
                dist(((l + r) / 2, (t + b) / 2), point) < 0.6 for point in points
            ):
                return None
        colors = [edges[0].color[:3]]
        kind = XL_CHART_TYPE.LINE_MARKERS
    if not 2 <= len(points) <= 24:
        return None
    ticks = sorted(
        [
            r
            for r in labels
            if numeric(r) is not None and r["box"][2] < points[0][0] - 25
        ],
        key=lambda r: center(r)[1],
    )
    if len(ticks) < 3:
        return None
    tick0, tick1 = numeric(ticks[0]), numeric(ticks[-1])
    if tick1 <= tick0:
        return None
    y0, y1 = center(ticks[0])[1], center(ticks[-1])[1]
    step = (y1 - y0) / (tick1 - tick0)
    delta = numeric(ticks[1]) - tick0
    if delta <= 0 or any(
        numeric(t) != tick0 + i * delta
        or abs(center(t)[1] - (y0 + (numeric(t) - tick0) * step)) > 1.6
        for i, t in enumerate(ticks)
    ):
        return None
    if kind == XL_CHART_TYPE.COLUMN_CLUSTERED and (
        tick0 != 0 or abs(bars[0][0][1] - y0) > 2
    ):
        return None
    cats = []
    values = []
    used = list(ticks)
    for x, y in points:
        cat = unique(
            [
                r
                for r in labels
                if numeric(r) is None
                and center(r)[1] < y0
                and abs(center(r)[0] - x) < 8
            ]
        )
        val = unique(
            [
                r
                for r in labels
                if r not in ticks
                and numeric(r) is not None
                and abs(center(r)[0] - x) < 32
                and abs(center(r)[1] - y) < 24
                and abs(y - (y0 + (numeric(r) - tick0) * step)) <= 1.8
            ]
        )
        if not cat or not val:
            return None
        cats.append(cat["text"])
        values.append(numeric(val))
        used.extend((cat, val))
    title = unique([r for r in labels if r not in used])
    if (
        not title
        or center(title)[1] < y1
        or len(set(cats)) != len(cats)
        or len({id(r) for r in used}) != len(used)
    ):
        return None
    return dict(
        kind=kind,
        categories=cats,
        values=values,
        title=title["text"],
        colors=colors,
        axis=(tick0, tick1, delta),
    )


def pie(colored, labels):
    sectors = [
        p
        for p in colored
        if p.fill and p.kinds[:2] == [2, 1] and p.kinds[-2:] == [0, 0]
    ]
    keys = [(p, rectangle(p.obj)) for p in colored if p not in sectors]
    if (
        not 2 <= len(sectors) <= 20
        or len(keys) != len(sectors)
        or any(not r for _, r in keys)
    ):
        return None
    origin = sectors[0].points[-2]

    def bearing(point):
        return degrees(atan2(point[0] - origin[0], point[1] - origin[1])) % 360

    sectors.sort(key=lambda p: bearing(p.points[0]))
    cats = []
    values = []
    colors = []
    extents = []
    used = []
    radius = dist(origin, sectors[0].points[0])
    for i, p in enumerate(sectors):
        if (
            p.color[3] != 255
            or dist(origin, p.points[-2]) > 0.1
            or dist(p.points[-3], sectors[(i + 1) % len(sectors)].points[0]) > 0.2
        ):
            return None
        if abs(dist(origin, p.points[0]) - radius) > 0.3:
            return None
        start = bearing(p.points[0])
        extent = (bearing(p.points[-3]) - start) % 360
        val = unique(
            [
                r
                for r in labels
                if numeric(r) is not None
                and dist(origin, center(r)) < radius
                and (bearing(center(r)) - start) % 360 < extent
            ]
        )
        key = unique([rect for k, rect in keys if k.color == p.color])
        if not val or not key:
            return None
        l, b, r, t = key[0]
        cat = unique(
            [
                v
                for v in labels
                if numeric(v) is None
                and 0 < v["box"][0] - r < 18
                and abs(center(v)[1] - (b + t) / 2) < 4
            ]
        )
        if not cat:
            return None
        cats.append(cat["text"])
        values.append(numeric(val))
        colors.append(p.color[:3])
        extents.append(extent)
        used.extend((cat, val))
    title = unique([r for r in labels if r not in used])
    if (
        not title
        or center(title)[1] <= origin[1] + radius
        or len(set(cats)) != len(cats)
        or not sum(values)
        or any(abs(e - v * 360 / sum(values)) > 1 for e, v in zip(extents, values))
    ):
        return None
    return dict(
        kind=XL_CHART_TYPE.PIE,
        categories=cats,
        values=values,
        title=title["text"],
        colors=colors,
        first_angle=round(bearing(sectors[0].points[0])) % 360,
    )


def identify(page, objects, runs):
    if len(objects) > 512 or any(
        o.type not in (raw.FPDF_PAGEOBJ_PATH, raw.FPDF_PAGEOBJ_TEXT) for o in objects
    ):
        return None
    paths = [path(o) for o in objects if o.type == raw.FPDF_PAGEOBJ_PATH]
    if any(p is None for p in paths):
        return None
    frame = unique(
        [
            p
            for p in paths
            if not p.fill
            and p.color[3] == 0
            and p.kinds == [2, 0, 0, 0, 0]
            and p.points[0] == p.points[-1]
        ]
    )
    if not frame:
        return None
    x, y = zip(*frame.points)
    outer = min(x), min(y), max(x), max(y)
    if set(frame.points) != {(outer[i], outer[j]) for i in (0, 2) for j in (1, 3)}:
        return None
    inside = [
        p for p in paths if p is not frame and contained(p.obj.get_bounds(), outer, 0.5)
    ]
    if any(p.color[3] != 255 for p in inside):
        return None
    colored = [p for p in inside if max(p.color[:3]) - min(p.color[:3]) > 18]
    lines = [p for p in inside if p not in colored]
    if not colored or any(
        p.fill or any(k not in (0, 2) for k in p.kinds) for p in lines
    ):
        return None
    labels = [r for r in runs if contained(r["box"], outer)]
    if not labels:
        return None
    # Only consume a chart if every printed field and colored path fits the inferred type.
    spec = (
        pie(colored, labels)
        if any(1 in p.kinds for p in colored)
        else cartesian(colored, labels)
    )
    if spec:
        spec.update(
            outer=outer, labels=labels, remove=[p.obj for p in inside], exported=True
        )
    return spec


def draw(slide, spec, height, scale, ox, oy):
    l, b, r, t = spec["outer"]
    data = CategoryChartData()
    data.categories = spec["categories"]
    data.add_series(spec["title"], spec["values"])
    chart = slide.shapes.add_chart(
        spec["kind"],
        Pt(ox + l * scale),
        Pt(oy + (height - t) * scale),
        Pt((r - l) * scale),
        Pt((t - b) * scale),
        data,
    ).chart
    # A single named series supplies the displayed chart title in PowerPoint.
    # Stirling may assign Arial to the slide theme while the chart was printed
    # in another family. Scope the recovered face to this chart alone.
    faces = {row.get("source_font") for row in spec["labels"]}
    if len(faces) == 1:
        face = faces.pop()
        if isinstance(face, str) and 0 < len(face) <= 128 and face.isprintable():
            chart.font.name = face
    series = chart.series[0]
    plot = chart.plots[0]
    plot.has_data_labels = True
    plot.data_labels.show_value = True
    chart.has_legend = spec["kind"] == XL_CHART_TYPE.PIE
    if chart.has_legend:
        plot.first_slice_angle = spec["first_angle"]
    else:
        axis = chart.value_axis
        axis.minimum_scale, axis.maximum_scale, axis.major_unit = spec["axis"]
    if spec["kind"] == XL_CHART_TYPE.LINE_MARKERS:
        series.format.line.color.rgb = RGBColor(*spec["colors"][0])
    else:
        for point, color in zip(series.points, spec["colors"]):
            point.format.fill.solid()
            point.format.fill.fore_color.rgb = RGBColor(*color)
