"""Read bounded, local Tesseract TSV line evidence for editable Office conversion."""

import csv
import hashlib
import io
import subprocess

from PIL import Image


def read_lines(image):
    with Image.open(image) as source:
        width, height = source.size
    if width * height > 16_000_000:
        raise ValueError("OCR image exceeds pixel budget")
    result = subprocess.run(
        ["tesseract", str(image), "stdout", "-l", "eng+chi_sim", "--psm", "3", "tsv"],
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=120,
    )
    if len(result.stdout) > 2 * 1024 * 1024:
        raise ValueError("OCR output exceeds limit")
    lines = {}
    for row in csv.DictReader(
        io.StringIO(result.stdout.decode()), delimiter="\t", quoting=csv.QUOTE_NONE
    ):
        if row["level"] != "5" or not row["text"].strip():
            continue
        key = tuple(
            row[field] for field in ("page_num", "block_num", "par_num", "line_num")
        )
        x, y, w, h = (int(row[field]) for field in ("left", "top", "width", "height"))
        if not (0 <= x < x + w <= width and 0 <= y < y + h <= height):
            raise ValueError("Invalid word bounds")
        box = [x, y, x + w, y + h]
        line = lines.setdefault(
            key, {"label": "text", "bbox": box, "words": [], "confidence": 100.0}
        )
        left, top, right, bottom = line["bbox"]
        line["bbox"] = [
            min(left, x),
            min(top, y),
            max(right, x + w),
            max(bottom, y + h),
        ]
        line["words"].append(row["text"].strip())
        confidence = float(row["conf"])
        if not 0 <= confidence <= 100:
            raise ValueError("Invalid word confidence")
        line["confidence"] = min(line["confidence"], confidence)
    blocks = []
    for line in lines.values():
        line["content"] = " ".join(line.pop("words"))
        blocks.append(line)
    return {
        "engine": "Tesseract",
        "input_sha256": hashlib.sha256(image.read_bytes()).hexdigest(),
        "image_size": [width, height],
        "coordinate_space": "pixels",
        "blocks": blocks,
        "capped": False,
    }
