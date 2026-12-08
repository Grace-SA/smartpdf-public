"""Estimate Word typography from independently identified faces and printed ink."""

import os
from collections import Counter
from functools import lru_cache
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from model import Rejected

FAMILIES = {
    "serif": ("Serif", "Times New Roman"),
    "sans": ("Sans", "Arial"),
    "mono": ("Mono", "Courier New"),
}
WEIGHTS = {
    "regular": "Regular",
    "bold": "Bold",
    "italic": "Italic",
    "bolditalic": "BoldItalic",
}


@lru_cache(maxsize=96)
def reference_font(root, family, weight, points):
    path = Path(root) / f"Liberation{FAMILIES[family][0]}-{WEIGHTS[weight]}.ttf"
    return ImageFont.truetype(str(path), round(points * 8))


def corroborated_words(actual, reference, text):
    """Isolate words at matching white gaps when platform kerning shifts a long line."""
    count = len(text.split())
    if count < 3:
        return False

    def word_masks(ink):
        columns = np.flatnonzero(ink.any(axis=0))
        gaps = np.diff(columns)
        if len(gaps) < count - 1:
            return []
        boundaries = np.sort(np.argsort(gaps)[-(count - 1) :])
        if np.min(gaps[boundaries]) < 3:
            return []
        return [(part[0], part[-1] + 1) for part in np.split(columns, boundaries + 1)]

    spans = word_masks(actual)
    reference_spans = word_masks(reference)
    if len(spans) != count or len(reference_spans) != count:
        return False
    for (left, right), (start, end) in zip(spans, reference_spans):
        if abs(left - start) > 4 or abs(right - end) > 4:
            return False
        observed = actual[:, left:right]
        expected = np.asarray(
            Image.fromarray(reference[:, start:end]).resize(
                (right - left, actual.shape[0]), Image.Resampling.NEAREST
            )
        )
        if (observed & expected).sum() < 0.35 * (observed | expected).sum():
            return False
    return True


def fitted_line(mask, box, text, style, points, root):
    family, weight = style.split("-")
    face = reference_font(root, family, weight, points)
    l, t, r, b = face.getbbox(text, anchor="ls")
    anchor_x, anchor_y = (-l // 4 + 8) * 4, (-t // 4 + 8) * 4
    width, height = ((anchor_x + r) // 4 + 9) * 4, ((anchor_y + b) // 4 + 9) * 4
    if width * height > 10_000_000:
        raise Rejected("This line is too large to verify.")
    image = Image.new("L", (width, height), 255)
    ImageDraw.Draw(image).text(
        (anchor_x, anchor_y), text, anchor="ls", font=face, fill=0
    )
    reference = (
        np.asarray(image.resize((width // 4, height // 4), Image.Resampling.LANCZOS))
        < 160
    )
    yy, xx = np.where(reference)
    if not len(xx):
        raise Rejected("The proposed text has no matching printed marks.")
    left, top, right, bottom = box
    actual = mask[top:bottom, left:right]
    ref = reference[yy.min() : yy.max() + 1, xx.min() : xx.max() + 1]
    aligned = np.asarray(
        Image.fromarray(ref).resize(
            (right - left, bottom - top), Image.Resampling.NEAREST
        )
    )
    overlap = int((actual & aligned).sum()) / max(1, int((actual | aligned).sum()))
    if abs(actual.shape[0] - ref.shape[0]) > max(5, actual.shape[0] * 0.22) or (
        overlap < 0.30 and not corroborated_words(actual, aligned, text)
    ):
        raise Rejected("The printed shape could not corroborate the proposed line.")
    spacing = round(10 * (right - left - ref.shape[1]) / max(1, len(text) - 1))
    if abs(spacing) > 20:
        raise Rejected("The printed line width could not be corroborated.")
    bold, italic = "bold" in weight, "italic" in weight
    fit_score = overlap / (
        1 + abs(actual.shape[0] - ref.shape[0]) + abs(actual.shape[1] - ref.shape[1])
    )
    return fit_score, dict(
        text=text,
        runs=[[text, (FAMILIES[family][1], points, bold, italic, (0, 0, 0))]],
        x=float((left - xx.min() + anchor_x // 4) / 2),
        baseline=float((top - yy.min() + anchor_y // 4) / 2),
        size=points,
        tracking=spacing,
    )


def make_lines(mask, boxes, readings):
    root = os.environ.get("PDFWORD_SCAN_FONTS", "/usr/share/fonts/truetype/liberation")
    estimates = []
    for box, (text, style) in zip(boxes, readings, strict=True):
        family, weight = style.split("-")
        width = reference_font(root, family, weight, 32).getlength(text) / 128
        estimates.append((box[2] - box[0]) / max(width, 0.001))
    frequencies = Counter(
        (style, round(size * 2) / 2)
        for (text, style), size in zip(readings, estimates)
        if len(text) >= 8
    )
    lines = []
    for box, (text, style), estimate in zip(boxes, readings, estimates):
        nearby = [
            (count, -abs(points - estimate), points)
            for (kind, points), count in frequencies.items()
            if style == kind and count >= 3 and abs(points - estimate) <= 0.65
        ]
        size = max(nearby)[2] if nearby else round(estimate * 2) / 2
        if not 6 <= size <= 70:
            raise Rejected("The printed type size could not be established.")
        if len(text) >= 8:
            try:
                _, line = fitted_line(mask, box, text, style, size, root)
                lines.append(line)
                continue
            except Rejected:
                pass
        # Width can underestimate the type size on a line ending in narrow
        # digits. Test both measured dimensions against the original ink.
        family, weight = style.split("-")
        face = reference_font(root, family, weight, 32)
        l, t, r, b = face.getbbox(text, anchor="ls")
        ink_estimate = 128 * (box[3] - box[1]) / max(1, b - t)
        sizes = {size}
        for guess in (estimate, ink_estimate):
            sizes.update(
                n / 2
                for n in range(
                    max(12, round(guess * 2) - 3), min(140, round(guess * 2) + 3) + 1
                )
            )
        fits = []
        for candidate in sorted(sizes):
            try:
                fits.append(fitted_line(mask, box, text, style, candidate, root))
            except Rejected:
                continue
        if not fits:
            raise Rejected("The printed size and shape could not be corroborated.")
        _, line = max(fits, key=lambda item: item[0])
        lines.append(line)
    return lines
