"""Contact the operator's local approval broker only for a consented conversion."""

from collections import Counter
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
        self.source = Path(source)
        self.digest = hashlib.sha256(self.source.read_bytes()).hexdigest()

    def matches_source(self, path, page):
        if Path(path) == self.source:
            return True
        # Preparation may rewrite fonts or rotate other selected pages. Only
        # reuse coordinates when this complete displayed page is identical.
        import pypdfium2 as pdfium
        from contextlib import closing

        def fingerprint(pdf):
            with closing(pdfium.PdfDocument(pdf)) as document, closing(
                document[page - 1]
            ) as pg:
                width, height = pg.get_size()
                if not (0 < width * height <= 2_000_000):
                    return None
                with closing(pg.render(scale=2)) as bmp:
                    return (
                        pg.get_bbox(),
                        pg.get_rotation(),
                        bmp.width,
                        bmp.height,
                        hashlib.sha256(bmp.buffer).digest(),
                    )

        original = fingerprint(self.source)
        return original is not None and original == fingerprint(path)

    def read(self, page, region=None):
        # The operator registers public source files independently. An upload
        # path or bytes in this request would bypass that privacy boundary.
        query = dict(source=self.digest, page=page, consent=True)
        if region is not None:
            query["region"] = region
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
            or reply.get("region") != region
            or reply.get("verified") is not True
        ):
            raise ValueError("Independent verification required")
        return validate_table(reply["table"])


def source_conflict(page, table, view):
    """Detect digits absent from a candidate or too many populated rows."""
    if page.rotation:
        return False
    # Compare digit inventories only inside complete source regions. Digits
    # crossing a proposed boundary leave the comparison indeterminate.
    box = table.get("bbox")
    if (
        not box
        or box[0] < view[0]
        or box[1] < view[1]
        or box[2] > view[2]
        or box[3] > view[3]
    ):
        return False
    left, top, right, bottom = box
    printed = []
    for char in page.chars:
        digits = [v for v in char["text"] if v.isdecimal()]
        if (
            not digits
            or char["x0"] >= right
            or char["x1"] <= left
            or char["top"] >= bottom
            or char["bottom"] <= top
        ):
            continue
        if (
            char["x0"] < left
            or char["x1"] > right
            or char["top"] < top
            or char["bottom"] > bottom
        ):
            break
        printed.extend(digits)
    else:
        extracted = Counter(
            v for c in table["cells"] for v in c["text"] if v.isdecimal()
        )
        if printed and Counter(printed) != extracted:
            return True
    words = page.crop(tuple(box)).extract_words()
    if not words:
        return False
    bands = []
    for word in sorted(words, key=lambda w: (w["top"] + w["bottom"]) / 2):
        middle = (word["top"] + word["bottom"]) / 2
        if not bands or middle - bands[-1] > 1.5:
            bands.append(middle)
    populated = {c["r"] for c in table["cells"] if c["text"].strip()}
    # Extra empty rows can also be intentional. Escalate only nonempty rows.
    return len(populated) > len(bands)


def relative_region(box, view):
    width, height = view[2] - view[0], view[3] - view[1]
    return [
        (box[0] - view[0]) / width,
        (box[1] - view[1]) / height,
        (box[2] - view[0]) / width,
        (box[3] - view[1]) / height,
    ]
