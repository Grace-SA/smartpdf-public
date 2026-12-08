"""Local first-pass for the synthetic pilot. A ruled grid needs structural evidence."""

import csv
from io import StringIO
import subprocess

from specimens import entry, png


def recognize(image):
    mono = image.convert("L")
    if any(
        sum(mono.crop((0, y, mono.width, y + 1)).histogram()[:64]) > mono.width // 2
        for y in range(mono.height)
    ):
        return None, "table-structure-needed"
    args = ["tesseract", "stdin", "stdout", "-l", "eng", "--psm", "6", "tsv"]
    run = subprocess.run(args, input=png(image), capture_output=True, timeout=25)
    if run.returncode:
        return None, "ocr-failed"
    rows = csv.DictReader(
        StringIO(run.stdout.decode()), delimiter="\t", quoting=csv.QUOTE_NONE
    )
    lines = {}
    for row in rows:
        if row["level"] != "5" or not row["text"].strip():
            continue
        if float(row["conf"]) < 90:
            return None, "low-confidence"
        key = tuple(row[k] for k in ("block_num", "par_num", "line_num"))
        lines.setdefault(key, []).append(row)
    objects = []
    for words in lines.values():
        xs = [int(w["left"]) for w in words]
        ys = [int(w["top"]) for w in words]
        right = max(int(w["left"]) + int(w["width"]) for w in words)
        bottom = max(int(w["top"]) + int(w["height"]) for w in words)
        objects.append(
            entry(
                "line",
                " ".join(w["text"] for w in words),
                [min(xs), min(ys), right, bottom],
            )
        )
    return (
        ({"uncertain": False, "objects": objects}, "local-text")
        if objects
        else (None, "empty")
    )


def corroborate_numbers(image, items):
    """Check claimed numeric tokens a second time against their original pixel crops."""
    import re

    numeric = re.compile(r"[+\-−]?\d+(?:[.,]\d+)*")
    for item in items:
        claimed = numeric.findall(item["text"])
        if not claimed:
            continue
        left, top, right, bottom = item["box"]
        crop = image.crop(
            (
                max(left - 6, 0),
                max(top - 5, 0),
                min(right + 6, image.width),
                min(bottom + 5, image.height),
            )
        )
        attempt = subprocess.run(
            ["tesseract", "stdin", "stdout", "-l", "eng", "--psm", "7"],
            input=png(crop),
            capture_output=True,
            timeout=25,
        )
        if attempt.returncode or numeric.findall(attempt.stdout.decode()) != claimed:
            return False
    return True
