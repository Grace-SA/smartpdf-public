"""Contact the operator's local approval broker only for a consented conversion."""

import hashlib
import json
import math
import os
from pathlib import Path
import socket


def validate_table(table):
    if not isinstance(table, dict):
        raise ValueError("Missing verified table")
    dimensions = []
    for name in ("heights", "widths"):
        axis = table[name]
        if not isinstance(axis, list) or not 1 <= len(axis) <= 256:
            raise ValueError("Invalid table dimensions")
        if any(
            type(n) not in (float, int) or not math.isfinite(n) or not 0 < n <= 20000
            for n in axis
        ):
            raise ValueError("Invalid cell dimensions")
        dimensions.append(len(axis))
    nr, nc = dimensions
    cells = table["cells"]
    if not isinstance(cells, list) or not 1 <= len(cells) <= nr * nc <= 32768:
        raise ValueError("Invalid table size")
    verified = []
    covered = set()
    for cell in cells:
        r, c, rs, cs = (cell[k] for k in ("r", "c", "rs", "cs"))
        value = cell["text"]
        if any(type(n) is not int for n in (r, c, rs, cs)) or not (
            0 <= r < r + rs <= nr and 0 <= c < c + cs <= nc
        ):
            raise ValueError("Invalid cell span")
        if not isinstance(value, str) or len(value) > 32767:
            raise ValueError("Invalid cell text")
        for row in range(r, r + rs):
            for col in range(c, c + cs):
                if (row, col) in covered:
                    raise ValueError("Overlapping cells")
                covered.add((row, col))
        verified.append(dict(r=r, c=c, rs=rs, cs=cs, text=value))
    if len(covered) != nr * nc:
        raise ValueError("Missing cells")
    return dict(
        widths=table["widths"],
        heights=table["heights"],
        cells=verified,
        method="verified-ai",
    )


class ApprovedRecognition:
    def __init__(self, source):
        self.endpoint = os.getenv("PDF_EXCEL_AI_SOCKET", "")
        if not Path(self.endpoint).is_absolute():
            raise ValueError("Recognition is unavailable")
        self.digest = hashlib.sha256(Path(source).read_bytes()).hexdigest()

    def read(self, page):
        # The operator registers public source files independently. An upload
        # path or bytes in this request would bypass that privacy boundary.
        query = dict(source=self.digest, page=page, consent=True)
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(150)
            sock.connect(self.endpoint)
            sock.sendall(json.dumps(query).encode() + b"\n")
            with sock.makefile("rb") as stream:
                raw = stream.readline(2_000_001)
        if not raw.endswith(b"\n") or len(raw) > 2_000_000:
            raise ValueError("Incomplete recognition result")
        reply = json.loads(raw)
        if (
            reply.get("source") != self.digest
            or reply.get("page") != page
            or reply.get("verified") is not True
        ):
            raise ValueError("Independent verification required")
        return validate_table(reply["table"])


def row_count_conflict(page, found, view):
    """A proposed nonempty row per line cannot exceed all visible printed lines."""
    if len(found) != 1 or page.rotation:
        return False
    words = page.crop(tuple(view)).extract_words()
    if not words:
        return False
    bands = []
    for word in sorted(words, key=lambda w: (w["top"] + w["bottom"]) / 2):
        middle = (word["top"] + word["bottom"]) / 2
        if not bands or middle - bands[-1] > 1.5:
            bands.append(middle)
    table = found[0]
    populated = {c["r"] for c in table["cells"] if c["text"].strip()}
    # Extra empty rows can also be intentional. Escalate only nonempty rows.
    return len(populated) > len(bands)
