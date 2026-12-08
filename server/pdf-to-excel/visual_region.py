"""Read a complete displayed table crop and check cell assignments against source glyphs."""

from contextlib import closing
from tempfile import TemporaryDirectory
from pathlib import Path
from statistics import median
from collections import defaultdict
import math
import os
import re

import pdfplumber
import pypdfium2 as pdfium

from source_orientation import upright_source
from source_rotation import prepared_rotation

SUPERSCRIPTS = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹", "0123456789")


def compact(text):
    return "".join(text.translate(SUPERSCRIPTS).split())


def matrix(answer):
    if answer.get("uncertain") is not False:
        raise ValueError("Uncertain table reading")
    rows = answer["rows"]
    if not isinstance(rows, list) or not 2 <= len(rows) <= 200:
        raise ValueError("Unsupported rows")
    cols = len(rows[0])
    if not 2 <= cols <= 64 or any(
        not isinstance(row, list)
        or len(row) != cols
        or any(not isinstance(v, str) or len(v) > 32767 for v in row)
        for row in rows
    ):
        raise ValueError("Unsupported columns")
    merged = {}
    covered = set()
    for span in answer["merges"]:
        if len(span) != 4 or any(type(x) is not int for x in span):
            raise ValueError("Invalid span")
        r, c, h, w = span
        if not (0 <= r < r + h <= len(rows) and 0 <= c < c + w <= cols and h * w > 1):
            raise ValueError("Span outside table")
        region = {(i, j) for i in range(r, r + h) for j in range(c, c + w)}
        if region & covered or any(rows[i][j].strip() for i, j in region - {(r, c)}):
            raise ValueError("Span overlaps another cell")
        merged[r, c] = (h, w)
        covered.update(region)
    return rows, merged, covered


def supported_pair(answers, native_rows):
    parsed = [matrix(answer) for answer in answers]
    if len(parsed) != 2:
        raise ValueError("Two readings required")
    first, second = sorted(parsed, key=lambda p: len(p[0]))
    a, merges, covered = first
    b, other, _ = second
    if len(b) != len(a):
        # A visual reader can insert spacer rows. Remove them only if the source
        # layout corroborates the shorter count and none crosses a merged cell.
        if len(a) != native_rows or merges != other:
            raise ValueError("Different row counts")
        end = max((r + h for (r, _), (h, _) in merges.items()), default=0)
        b = [row for i, row in enumerate(b) if i < end or any(v.strip() for v in row)]
    if merges != other or a != b:
        raise ValueError("Independent readings differ")
    return a, merges, covered


def locate(values, stream):
    """Assign every observed glyph exactly once, including relocated merged headings."""
    if "".join(values) == stream:
        pos = 0
        starts = []
        for value in values:
            starts.append(pos)
            pos += len(value)
        return starts
    if sum(map(len, values)) != len(stream):
        raise ValueError("The source and reading have different lengths")
    free = bytearray(b"1") * len(stream)
    starts = [None] * len(values)
    for i in sorted(range(len(values)), key=lambda i: -len(values[i])):
        word = values[i]
        if not word:
            continue
        hits = []
        at = stream.find(word)
        while at >= 0:
            if b"0" not in free[at : at + len(word)]:
                hits.append(at)
                if len(hits) > 1:
                    raise ValueError("Ambiguous source location")
            at = stream.find(word, at + 1)
        if not hits:
            raise ValueError("Missing source glyphs")
        starts[i] = hits[0]
        free[hits[0] : hits[0] + len(word)] = b"0" * len(word)
    if b"1" in free:
        raise ValueError("Unassigned source text")
    return starts


def axis(extents, low, high):
    if any(not v for v in extents):
        raise ValueError("Unsupported row or column position")
    ranges = [(min(v), max(v)) for v in extents]
    if any(r >= l for (_, r), (l, _) in zip(ranges, ranges[1:])):
        raise ValueError("Overlapping source positions")
    return [low, *[(r + l) / 2 for (_, r), (l, _) in zip(ranges, ranges[1:])], high]


def leader_boundary(text, matches, spaces):
    """Resolve the gap between a label and its leaders from measured advances.

    Some fonts map one printed dot to two Unicode characters (space + dot).
    At the start of a leader run, that mapping alone cannot establish a word
    boundary. Choose the nearer of zero and one measured space on the baseline.
    """
    run = re.search(r"(?<=\w)([ \t]*)(?=\.(?:[ \t]*\.){2,})", text)
    if run is None:
        return text
    index = sum(not c.isspace() for c in text[: run.start()])
    previous, dot = matches[index - 1][3], matches[index][3]
    if (
        dot["text"].strip() != "."
        or not dot["text"].startswith(" ")
        or not dot["upright"]
    ):
        return text
    widths = spaces.get((dot["fontname"], round(dot["size"], 3)))
    if not widths or abs(previous["bottom"] - dot["bottom"]) > 0.5:
        return text
    distance = dot["x0"] - previous["x1"]
    width = median(widths)
    if distance < -width or distance > 1.5 * width:
        return text
    separator = " " if abs(distance - width) < abs(distance) else ""
    return text[: run.start()] + separator + text[run.end() :]


def checked_table(answers, proposal, page):
    rows, merges, covered = supported_pair(answers, len(proposal["heights"]))
    left, top, right, bottom = proposal["bbox"]
    glyphs = []
    stream = []
    spaces = defaultdict(list)
    for g in page.chars:
        x = (g["x0"] + g["x1"]) / 2
        y = (g["top"] + g["bottom"]) / 2
        if left - 1 <= x <= right + 1 and top - 1 <= y <= bottom + 1:
            if g["text"] == " " and g["upright"] and g["width"] > 0:
                spaces[g["fontname"], round(g["size"], 3)].append(g["width"])
            for char in g["text"]:
                if not char.isspace():
                    glyphs.append((char, x, y, g))
                    stream.append(char.translate(SUPERSCRIPTS))
    cells = [
        dict(
            r=i,
            c=j,
            rs=merges.get((i, j), (1, 1))[0],
            cs=merges.get((i, j), (1, 1))[1],
            text=v,
        )
        for i, row in enumerate(rows)
        for j, v in enumerate(row)
        if (i, j) in merges or (i, j) not in covered
    ]
    values = [compact(c["text"]) for c in cells]
    if len(stream) > 40000 or sum(map(len, values)) != len(stream):
        raise ValueError("Incomplete printed region")
    starts = locate(values, "".join(stream))
    xx = [[] for _ in rows[0]]
    yy = [[] for _ in rows]
    bounds = []
    for cell, value, start in zip(cells, values, starts):
        if not value:
            bounds.append(None)
            continue
        matches = glyphs[start : start + len(value)]
        xs = [x for _, x, _, _ in matches]
        ys = [y for _, _, y, _ in matches]
        bounds.append((min(xs), min(ys), max(xs), max(ys)))
        if cell["cs"] == 1:
            xx[cell["c"]].extend(xs)
        if cell["rs"] == 1:
            yy[cell["r"]].extend(ys)
        # Preserve native codepoints (for example raised reference digits)
        # and a printed line break after a hyphen. Visual spacing elsewhere is retained.
        cursor = 0
        literal = []
        for char in cell["text"]:
            if char.isspace():
                literal.append(char)
            else:
                original, _, y, _ = matches[cursor]
                if (
                    cursor
                    and matches[cursor - 1][0] == "-"
                    and y - matches[cursor - 1][2] > 2
                    and literal[-1] == "-"
                ):
                    literal.append("\n")
                literal.append(original)
                cursor += 1
        cell["text"] = leader_boundary("".join(literal), matches, spaces)
    xs, ys = axis(xx, left - 1, right + 1), axis(yy, top - 1, bottom + 1)
    for c, box in zip(cells, bounds):
        if box and not (
            xs[c["c"]] <= box[0] <= box[2] <= xs[c["c"] + c["cs"]]
            and ys[c["r"]] <= box[1] <= box[3] <= ys[c["r"] + c["rs"]]
        ):
            raise ValueError("Source lies outside the proposed cell")
    return dict(
        cells=cells,
        bbox=[xs[0], ys[0], xs[-1], ys[-1]],
        widths=[b - a for a, b in zip(xs, xs[1:])],
        heights=[b - a for a, b in zip(ys, ys[1:])],
        method="source-checked-visual",
    )


def region_tables(source, index, original):
    """Propose regions locally. Send only original displayed pixels across the socket."""
    from convert import ruled_tables, ConversionError
    from layout_tables import extract_layout_tables, LayoutError
    from visual_client import read_image, rendered

    models = os.environ.get("PDF_EXCEL_MODELS")
    if not models:
        return []
    with TemporaryDirectory() as tmp, prepared_rotation(source, [index], Path(tmp)) as (
        rotated,
        _,
    ), upright_source(rotated, [index], Path(tmp)) as (upright, _):
        with pdfplumber.open(upright) as doc, pdfium.PdfDocument(
            upright
        ) as pdf, closing(pdf[index]) as page:
            pg = doc.pages[index]
            if any(abs(a - b) > 0.1 for a, b in zip(pg.bbox, (0, 0, *page.get_size()))):
                return []
            original_image, scale = rendered(original, 3)
            if upright != source:
                image, factor = rendered(page, 3)
                if (
                    scale != factor
                    or image.size != original_image.size
                    or image.tobytes() != original_image.tobytes()
                ):
                    return []
            try:
                proposals = extract_layout_tables(
                    upright, [index], models, doc.pages, ruled_tables
                ).get(index, [])
            except (ConversionError, LayoutError):
                return []
            if not 1 <= len(proposals) <= 6:
                return []
            found = []
            for proposal in proposals:
                l, t, r, b = proposal["bbox"]
                if not (
                    0 <= l < r <= original_image.width / scale + 0.1
                    and 0 <= t < b <= original_image.height / scale + 0.1
                ):
                    return []
                crop = original_image.crop(
                    (
                        math.floor(l * scale),
                        math.floor(t * scale),
                        math.ceil(r * scale),
                        math.ceil(b * scale),
                    )
                )
                answers = read_image("rows", crop)
                try:
                    found.append(checked_table(answers, proposal, doc.pages[index]))
                except (ValueError, KeyError, TypeError, IndexError):
                    return []
            return found
