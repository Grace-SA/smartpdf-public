"""Source verification for scanned, aligned, borderless tables with complete rows."""

from itertools import groupby
from statistics import median
import subprocess
import unicodedata

from PIL import ImageOps

from span_grid import read_candidate
from specimens import png


def intervals(projection, gap):
    runs = []
    for active, group in groupby(enumerate(projection), key=lambda pair: bool(pair[1])):
        pixels = [i for i, _ in group]
        if active:
            if runs and pixels[0] - runs[-1][1] < gap:
                runs[-1] = (runs[-1][0], pixels[-1] + 1)
            else:
                runs.append((pixels[0], pixels[-1] + 1))
    return runs


def regions(image):
    if image.width * image.height > 4_000_000:
        raise ValueError("Scan too large")
    mask = ImageOps.grayscale(image).point(lambda v: 255 if v < 160 else 0)
    _, vertical = mask.getprojection()
    rows = intervals(vertical, 5)
    if not 3 <= len(rows) <= 100:
        raise ValueError("Expected multiple separated rows")
    height = median(b - t for t, b in rows)
    if not 9 <= height <= 48:
        raise ValueError("Unsupported type size")
    result = {}
    centers = []
    for row, (t, b) in enumerate(rows):
        if not height * 0.5 <= b - t <= height * 1.6:
            raise ValueError("Ambiguous line height")
        strip = mask.crop((0, t, image.width, b))
        horizontal, _ = strip.getprojection()
        columns = intervals(horizontal, max(15, round(height * 1.35)))
        if not 2 <= len(columns) <= 20 or (row and len(columns) != len(centers)):
            raise ValueError("Ragged rows or ambiguous columns")
        if not row:
            centers = [[] for _ in columns]
        for col, (l, r) in enumerate(columns):
            box = strip.crop((l, 0, r, b - t)).getbbox()
            result[row, col] = dict(
                kind="cell",
                row=row,
                col=col,
                rowspan=1,
                colspan=1,
                box=[l, t + box[1], r, t + box[3]],
            )
            centers[col].append((l, r))
    for left, right in zip(centers, centers[1:]):
        if max(r for _, r in left) + height > min(l for l, _ in right):
            raise ValueError("No continuous inter-column gutter")
    return result


def verified_cells(image, answers):
    physical = regions(image)
    if len(answers) != 2:
        return None
    readings = [read_candidate(physical, a) for a in answers]
    if readings[0] is None or readings[0] != readings[1]:
        return None
    for ans in answers:
        for claimed in ans["objects"]:
            key = (claimed.get("row"), claimed.get("col"))
            if (
                key not in physical
                or readings[0][key] != claimed["text"]
                or (claimed.get("rowspan"), claimed.get("colspan")) != (1, 1)
                or max(abs(a - b) for a, b in zip(physical[key]["box"], claimed["box"]))
                > 8
            ):
                return None
    result = []
    for key, cell in physical.items():
        l, t, r, b = cell["box"]
        patch = image.crop(
            (
                max(0, l - 6),
                max(0, t - 6),
                min(image.width, r + 6),
                min(image.height, b + 6),
            )
        )
        read = subprocess.run(
            ["tesseract", "stdin", "stdout", "-l", "eng", "--psm", "7"],
            input=png(patch),
            capture_output=True,
            timeout=25,
        )
        text = readings[0][key]
        if (
            read.returncode
            or unicodedata.normalize("NFC", read.stdout.decode().strip()) != text
        ):
            return None
        result.append(dict(cell, text=text))
    return result
