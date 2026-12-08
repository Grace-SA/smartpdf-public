"""Optional local table recognizer. Only accept a complete, independently read monochrome grid."""

import csv
from io import BytesIO
from functools import lru_cache
import os
from itertools import groupby
import json
from pathlib import Path
import subprocess
import sys

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pdf-to-excel"))


def centers(projection, minimum):
    indices = np.flatnonzero(projection > minimum)
    return [
        round(np.mean([v for _, v in group]))
        for _, group in groupby(enumerate(indices), lambda pair: pair[1] - pair[0])
    ]


def grid_edges(gray):
    ink = np.asarray(gray) < 160
    xs = centers(ink.sum(axis=0), gray.height * 0.10)
    ys = centers(ink.sum(axis=1), gray.width * 0.45)
    if not 3 <= len(xs) <= 13 or not 3 <= len(ys) <= 16:
        return None
    if min(np.diff(xs)) < 12 or min(np.diff(ys)) < 12:
        return None
    if any(ink[ys[0] : ys[-1], x].mean() < 0.98 for x in xs):
        return None
    if any(ink[y, xs[0] : xs[-1]].mean() < 0.98 for y in ys):
        return None
    # Extra content outside the one table must never disappear from the DOCX.
    outside = np.asarray(gray) < 235
    outside[max(0, ys[0] - 2) : ys[-1] + 3, max(0, xs[0] - 2) : xs[-1] + 3] = False
    return None if outside.any() else (xs, ys)


def tesseract_words(sample, language, mode):
    data = BytesIO()
    sample.save(data, format="PNG")
    raw = subprocess.run(
        [
            "tesseract",
            "stdin",
            "stdout",
            "-l",
            language,
            "--psm",
            mode,
            "tsv",
        ],
        input=data.getvalue(),
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=True,
        timeout=5,
    )
    return [
        v
        for v in csv.DictReader(
            raw.stdout.decode().splitlines(), delimiter="\t", quoting=csv.QUOTE_NONE
        )
        if v["level"] == "5" and v["text"].strip()
    ]


@lru_cache(maxsize=3)
def comparison_font(path, weight):
    font = ImageFont.truetype(path, 64)
    font.set_variation_by_axes([weight])
    return font


def matches_source_glyphs(crop, expected):
    """Verify the entire cell's ink independently when a TSV box clips a CJK radical."""
    font_path = os.environ.get("PDFWORD_GRID_FONT")
    if (
        not font_path
        or not 1 <= len(expected) <= 24
        or not all("\u3400" <= c <= "\u9fff" for c in expected)
    ):
        return False
    import cv2

    source_mask = crop.point(lambda p: 255 if p < 210 else 0)
    box = source_mask.getbbox()
    if not box:
        return False
    source = np.asarray(source_mask.crop(box)) != 0
    h, w = source.shape
    for weight in (100, 200, 400):
        font = comparison_font(font_path, weight)
        x0, y0, x1, y1 = font.getbbox(expected)
        ref = Image.new("L", (x1 - x0, y1 - y0), 255)
        ImageDraw.Draw(ref).text((-x0, -y0), expected, font=font, fill=0)
        bounds = ref.point(lambda p: 255 if p < 210 else 0).getbbox()
        if not bounds:
            continue
        ref = ref.crop(bounds)
        if abs((ref.width / ref.height) / (w / h) - 1) > 0.04:
            continue
        target = np.asarray(ref.resize((w, h), Image.Resampling.LANCZOS)) < 210
        if (source & target).sum() < 0.72 * (source | target).sum():
            continue

        # At 144 dpi, every ink pixel must be within one diagonal pixel of
        # a glyph in the other mask. A missing dot or extraneous mark can veto it.
        def covers(mask, other):
            distances = cv2.distanceTransform((~mask).astype("uint8"), cv2.DIST_L2, 5)
            return np.max(distances[other]) <= 1.42

        if covers(source, target) and covers(target, source):
            return True
    return False


def verify_cell(crop, expected):
    ink = crop.point(lambda v: 255 if v < 200 else 0)
    box = ink.getbbox()
    if box is None:
        return not expected and crop.getextrema()[0] >= 235
    if not expected or len(expected) > 160:
        return False
    faint = np.asarray(crop) < 235
    x0, y0, x1, y1 = box
    faint[max(0, y0 - 1) : y1 + 1, max(0, x0 - 1) : x1 + 1] = False
    if faint.any():
        return False
    # Require a single line of text. Complex cell layout uses the strong engine.
    actual = crop.crop(box)
    if actual.height > 84 or actual.height < 6:
        return False
    is_cjk = any("\u3400" <= ch <= "\u9fff" for ch in expected)
    enlarged = actual.resize(
        (actual.width * 2, actual.height * 2), Image.Resampling.LANCZOS
    )
    sample = ImageOps.expand(enlarged, 15, fill=255)
    if is_cjk:
        sample = sample.filter(ImageFilter.MinFilter(3))
    words = tesseract_words(sample, "chi_sim" if is_cjk else "eng", "7")
    if not words or any(not 75 <= float(w["conf"]) <= 100 for w in words):
        return False
    if ("" if is_cjk else " ").join(w["text"] for w in words) != expected:
        return False
    # A second reader must cover every dark component, including punctuation.
    remaining = np.asarray(sample) < 200
    for word in words:
        x, y, w, h = (int(word[k]) for k in ("left", "top", "width", "height"))
        if not (0 <= x < x + w <= sample.width and 0 <= y < y + h <= sample.height):
            return False
        remaining[max(0, y - 2) : y + h + 2, max(0, x - 2) : x + w + 2] = False
    return not remaining.any() or (is_cjk and matches_source_glyphs(crop, expected))


def cell_typography(crop, text):
    """Recover an editable face size, baseline and inset from the measured source ink."""
    path = os.environ.get("PDFWORD_GRID_FONT")
    if not path:
        return None
    font = comparison_font(path, 100)
    # Use the same baseline coordinate system for CJK, digits and descenders.
    bounds = font.getbbox(text, anchor="ls")
    glyph = Image.new("L", (bounds[2] - bounds[0] + 4, bounds[3] - bounds[1] + 4))
    ImageDraw.Draw(glyph).text((2 - bounds[0], 2 - bounds[1]), text, font=font,
                               fill=255, anchor="ls")
    ref = glyph.point(lambda p: 255 if p > 45 else 0).getbbox()
    ink = crop.point(lambda p: 255 if p < 210 else 0).getbbox()
    if not ref or not ink:
        return None
    scale = (ink[2] - ink[0]) / (2 * (ref[2] - ref[0]))
    size = round(scale * 64 * 2) / 2
    if not 6 <= size <= 36 or abs(2 * scale * (ref[3] - ref[1]) - (ink[3] - ink[1])) > 3:
        return None
    # Three raster pixels were removed on each leading edge by the caller.
    left = (ink[0] + 3) / 2 - (bounds[0] + ref[0] - 2) * scale
    baseline = (ink[1] + 3) / 2 - (bounds[1] + ref[1] - 2) * scale
    # Word and the forward converter use the family's regular advance widths
    # for a regular editable run, even when the installed outlines are thin.
    regular = comparison_font(path, 400)
    advance = size * regular.getlength(text) / 64
    if advance <= 0:
        return None
    stretch = round(100 * scale * font.getlength(text) / advance)
    if not 75 <= stretch <= 125:
        return None
    return dict(size=size, ink_left=max(0, left), ink_baseline=baseline, ink_stretch=stretch)


def recognize(image, width, height):
    w, h = round(width * 2), round(height * 2)
    if min(w, h) < 72 or w * h > 8_000_000:
        return None
    if abs(image.width / image.height / (w / h) - 1) > 0.005:
        return None
    rgb = image.convert("RGB")
    red, green, blue = rgb.split()
    if any(
        ImageChops.difference(a, b).getextrema()[1] > 12
        for a, b in ((red, green), (green, blue), (red, blue))
    ):
        return None
    rgb = rgb.resize((w, h), Image.Resampling.LANCZOS)
    gray = rgb.convert("L")
    edges = grid_edges(gray)
    if edges is None:
        return None
    xs, ys = edges
    rows, cols = len(ys) - 1, len(xs) - 1
    from convert import scan_image_tables

    tables = scan_image_tables(rgb)
    if len(tables) != 1 or tables[0].get("sourceContext"):
        return None
    table = tables[0]
    entries = table["cells"]
    if (
        len(entries) != rows * cols
        or len(table["widths"]) != cols
        or len(table["heights"]) != rows
    ):
        return None
    if {(c["r"], c["c"]) for c in entries} != {
        (r, c) for r in range(rows) for c in range(cols)
    }:
        return None
    for measured, borders in ((table["widths"], xs), (table["heights"], ys)):
        if any(
            abs(2 * size - (b - a)) > 2
            for size, a, b in zip(measured, borders, borders[1:])
        ):
            return None
    cells = []
    for entry in entries:
        r, c, text = entry["r"], entry["c"], entry["text"]
        if (
            entry["rs"] != 1
            or entry["cs"] != 1
            or (text and not 0.90 <= entry["confidence"] <= 1)
        ):
            return None
        interior = np.asarray(
            gray.crop((xs[c] + 2, ys[r] + 2, xs[c + 1] - 1, ys[r + 1] - 1))
        )
        if (interior[[0, -1], :] < 200).any() or (interior[:, [0, -1]] < 200).any():
            return None
        crop = gray.crop((xs[c] + 3, ys[r] + 3, xs[c + 1] - 2, ys[r + 1] - 2))
        if not verify_cell(crop, text):
            return None
        style = cell_typography(crop, text) if text else {}
        if style is None or (text and (style["ink_left"] >= (xs[c+1] - xs[c])/2
                                       or not 0 < style["ink_baseline"] <= (ys[r+1] - ys[r])/2)):
            return None
        cells.append(dict(row=r, col=c, rowspan=1, colspan=1, text=text, header=False, **style))
    return dict(
        kind="table",
        source="verified-grid",
        rows=rows,
        cols=cols,
        cells=cells,
        bbox=[xs[0] / 2, ys[0] / 2, xs[-1] / 2, ys[-1] / 2],
        widths=[(b - a) / 2 for a, b in zip(xs, xs[1:])],
        row_heights=[(b - a) / 2 for a, b in zip(ys, ys[1:])],
    )


def main(request):
    with Image.open(request["image"]) as image:
        result = recognize(image, request["width"], request["height"])
    Path(request["output"]).write_text(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    from process_server import serve

    serve(main)
