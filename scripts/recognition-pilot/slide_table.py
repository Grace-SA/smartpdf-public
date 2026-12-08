"""Locate a rectangular table grid independently in the original pilot raster."""

from itertools import groupby

from PIL import Image, ImageOps
from pptx.dml.color import RGBColor
from pptx.util import Inches, Pt


def edges(image, axis, n, span):
    pixels = ImageOps.grayscale(image)
    if axis == "x":
        pixels = pixels.transpose(Image.Transpose.TRANSPOSE)
    dark = pixels.point(lambda v: int(v < 210))
    candidates = []
    for y in range(dark.height):
        row = dark.crop((0, y, dark.width, y + 1)).tobytes()
        if max((len(x) for x in row.split(b"\x00")), default=0) >= span:
            candidates.append(y)
    centers = []
    for _, group in groupby(enumerate(candidates), lambda p: p[1] - p[0]):
        values = [p[1] for p in group]
        centers.append(round((values[0] + values[-1]) / 2))
    return centers if len(centers) == n + 1 else []


def add_table(slide, image, cells, row_count, col_count):
    xs = edges(image, "x", col_count, 90)
    ys = edges(image, "y", row_count, 180)
    if not xs or not ys:
        return None
    for c in cells:
        l, t, r, b = c["box"]
        if not (
            xs[c["col"]] <= l < r <= xs[c["col"] + c["colspan"]]
            and ys[c["row"]] <= t < b <= ys[c["row"] + c["rowspan"]]
        ):
            return None
    scale = lambda pixels: Inches(pixels / 64)
    tab = slide.shapes.add_table(
        row_count,
        col_count,
        scale(xs[0]),
        scale(ys[0]),
        scale(xs[-1] - xs[0]),
        scale(ys[-1] - ys[0]),
    ).table
    for i in range(col_count):
        tab.columns[i].width = scale(xs[i + 1] - xs[i])
    for i in range(row_count):
        tab.rows[i].height = scale(ys[i + 1] - ys[i])
    for c in cells:
        row, col = c["row"], c["col"]
        cell = tab.cell(row, col)
        if (c["rowspan"], c["colspan"]) != (1, 1):
            cell.merge(tab.cell(row + c["rowspan"] - 1, col + c["colspan"] - 1))
        cell.text = c["text"]
        cell.fill.solid()
        cell.fill.fore_color.rgb = RGBColor(255, 255, 255)
        cell.margin_left, cell.margin_top = scale(c["box"][0] - xs[col]), scale(
            c["box"][1] - ys[row]
        )
        for paragraph in cell.text_frame.paragraphs:
            for run in paragraph.runs:
                run.font.size = Pt(max(6, (c["box"][3] - c["box"][1]) * 72 / 64))
                run.font.color.rgb = RGBColor(0, 0, 0)
    return tab
