"""Source-only ink crops from three operator-authored synthetic regression slides."""

from functools import lru_cache
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path

from PIL import Image

SOURCES = {
    "zh-report-upright": "83887269ef4a03153382f8261965057f5103c95d4dda6547d47a9bf50c5d0c90",
    "zh-table-upright": "535ca4ad0998b0ee247abb61f8b5606fae42130e8c079e6e60c212e922d3b5b7",
    "zh-table-skew": "d9fbb0d188b6e92441a9d83be0585ae1ac5541f2141fc7bb1f186bcf51b2924d",
}
PANELS = {f"{name}-panel-{i+1}": (name, i) for name in SOURCES for i in range(4)}


def runs(projection, minimum_gap):
    import numpy as np

    indexes = np.flatnonzero(projection)
    if not indexes.size:
        return []
    return [
        (int(seq[0]), int(seq[-1]) + 1)
        for seq in np.split(indexes, np.flatnonzero(np.diff(indexes) > minimum_gap) + 1)
    ]


@lru_cache(maxsize=3)
def segments(name, directory):
    import numpy as np
    from pypdfium2 import PdfDocument

    data = (Path(directory) / (name + ".pdf")).read_bytes()
    if sha256(data).hexdigest() != SOURCES[name]:
        raise ValueError("Synthetic slide identity mismatch")
    with PdfDocument(data) as doc:
        pg = doc[0]
        if len(doc) != 1 or pg.get_textpage().count_chars():
            raise ValueError("Expected one image-only page")
        img = pg.render(scale=2.375).to_pil().convert("L")
        points = pg.get_size()
    mini = img.resize((img.width // 2, img.height // 2))

    def strength(angle):
        mask = (
            np.asarray(
                mini.rotate(angle, resample=Image.Resampling.BILINEAR, fillcolor=255)
            )
            < 150
        )
        return float(np.square(mask.sum(axis=1).astype(float)).sum())

    angle = max((i / 10 for i in range(-30, 31)), key=strength)
    image = img.rotate(angle, resample=Image.Resampling.BICUBIC, fillcolor=255)
    ink = np.asarray(image) < 155
    # Ignore long horizontal rules while preserving all text and its original pixels.
    ink[ink.sum(axis=1) > image.width * 0.6, :] = False
    regions = []
    for y0, y1 in runs(ink.any(axis=1), 4):
        if y1 - y0 < 6:
            continue
        for x0, x1 in runs(ink[y0:y1].any(axis=0), 42):
            ys, xs = np.where(ink[y0:y1, x0:x1])
            box = (
                int(x0 + xs.min()),
                int(y0 + ys.min()),
                int(x0 + xs.max() + 1),
                int(y0 + ys.max() + 1),
            )
            regions.append(box)
    return image, points, angle, regions


def panel(case):
    name, index = PANELS[case]
    image, _, _, regions = segments(name, os.environ["SMARTPDF_PILOT_SYNTHETIC_SLIDES"])
    subset = regions[index * 7 : (index + 1) * 7]
    if not subset:
        raise ValueError("Synthetic slide panel is empty")
    sheet = Image.new("RGB", (768, 512), "white")
    locations = []
    for j, box in enumerate(subset):
        crop = image.crop(box)
        scale = min(1.35, 730 / crop.width, 52 / crop.height)
        size = (round(crop.width * scale), round(crop.height * scale))
        x, y = 16, 14 + 70 * j
        sheet.paste(crop.resize(size, Image.Resampling.LANCZOS), (x, y))
        locations.append((x, y, x + size[0], y + size[1]))
    return sheet, locations
