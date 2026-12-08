"""Verify two synthetic slide transcriptions against glyphs printed in the source."""

from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from slide_panels import panel


@lru_cache(maxsize=192)
def face(path, size, weight):
    font = ImageFont.truetype(path, size, layout_engine=ImageFont.Layout.BASIC)
    font.set_variation_by_axes([weight])
    return font


def match_glyphs(crop, text, font_path):
    """Compare unscaled source pixels; bound per-glyph differences as well as the line."""
    if not text or len(text) > 160:
        return None
    mask = np.asarray(crop.convert("L")) < 155
    h, w = mask.shape
    candidates = []
    for size in range(max(8, round(h * 0.8)), min(72, round(h * 1.65)) + 1):
        for weight in (400, 700):
            font = face(str(font_path), size, weight)
            if abs(font.getlength(text) - w) > max(8, size * 1.5):
                continue
            l, t, r, b = font.getbbox(text)
            image = Image.new("L", (r - l + 4, b - t + 4))
            ImageDraw.Draw(image).text((2 - l, 2 - t), text, font=font, fill=255)
            ink = image.point(lambda v: 255 if v >= 110 else 0).getbbox()
            if not ink:
                continue
            template = image.crop(ink)
            if abs(template.width - w) > 2 or abs(template.height - h) > 2:
                continue
            # A deskew/resample may clip a single antialiased edge. Keep font
            # pixels at their native size while finding the best integer alignment.
            original = np.pad(mask, 3)
            binary = np.asarray(template) >= 110
            trials = []
            for dx in range(-1, 2):
                for dy in range(-1, 2):
                    compare = np.zeros_like(original)
                    th, tw = binary.shape
                    compare[3 + dy : 3 + dy + th, 3 + dx : 3 + dx + tw] = binary
                    intersection = original & compare
                    union = original | compare
                    trials.append(
                        (intersection.sum() / max(1, union.sum()), intersection, union)
                    )
            score, both, either = max(trials, key=lambda q: q[0])
            # A disagreement in a single digit must not be hidden by a long correct line.
            windows = [
                (
                    both[:, x : x + max(4, size // 2)].sum(),
                    either[:, x : x + max(4, size // 2)].sum(),
                )
                for x in range(0, w + 6, max(4, size // 2))
            ]
            least = min((a / b for a, b in windows if b >= 10), default=0)
            candidates.append((float(score), float(least), size, weight))
    return max(candidates, default=None)


def verified_panel(case, image, regions, readings, font_path):
    if len(readings) != 2 or not all(
        isinstance(a, dict) and a.get("uncertain") is False for a in readings
    ):
        return None
    _, boxes = panel(case)
    if len(regions) != len(boxes) or any(
        len(a["objects"]) != len(boxes) for a in readings
    ):
        return None
    accepted = []
    for j, (box, region) in enumerate(zip(boxes, regions)):
        items = [a["objects"][j] for a in readings]
        if any(
            len(o["box"]) != 4 or max(abs(x - y) for x, y in zip(o["box"], box)) > 8
            for o in items
        ):
            return None
        strings = {o["text"] for o in items}
        # A whitespace disagreement is resolvable only when the actual glyphs and
        # horizontal spacing match one candidate on the unscaled source raster.
        if len({"".join(t.split()) for t in strings}) != 1:
            return None
        hits = []
        for text in strings:
            evidence = match_glyphs(image.crop(region), text, font_path)
            if evidence and evidence[0] >= 0.86 and evidence[1] >= 0.67:
                hits.append(
                    dict(
                        text=text,
                        bbox=region,
                        overlap=evidence[0],
                        minimum_patch=evidence[1],
                        pixel_size=evidence[2],
                        weight=evidence[3],
                    )
                )
        if len(hits) != 1:
            return None
        accepted.extend(hits)
    return accepted
