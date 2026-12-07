"""Editable transcription of clear text scans with conservative coverage checks."""

from pathlib import Path
import sys

from PIL import Image, ImageDraw
from model import Rejected

# Use the same installed Tesseract and TSV reader as the independent PPT verifier.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "office"))
from tesseract_lines import read_lines


def recognize(image, width, height):
    try:
        result = read_lines(Path(image))
    except Exception as exc:
        raise Rejected("CPU OCR could not finish. Try a clearer scan.") from exc
    lines = result["blocks"]
    if not lines or len(lines) > 2000 or any(line["confidence"] < 75 for line in lines):
        raise Rejected(
            "This scan contains uncertain text. Review or use a clearer scan."
        )
    with Image.open(image) as src:
        ink = src.convert("L").point(lambda value: 255 if value < 160 else 0)
    before = ink.histogram()[255]
    drawing = ImageDraw.Draw(ink)
    sx, sy = width / ink.width, height / ink.height
    blocks = []
    for line in lines:
        x, y, r, b = line["bbox"]
        drawing.rectangle((x - 1, y - 1, r + 1, b + 1), fill=0)
        blocks.append(
            dict(
                kind="paragraph",
                text=line["content"],
                source="tesseract",
                bbox=[x * sx, y * sy, r * sx, b * sy],
                size=max(6, min(48, (b - y) * sy)),
            )
        )
    if not before or ink.histogram()[255] > max(20, before * 0.015):
        raise Rejected(
            "This scan contains graphics or table lines that cannot be reconstructed reliably."
        )
    return blocks
