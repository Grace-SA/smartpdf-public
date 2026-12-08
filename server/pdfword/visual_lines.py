"""Build labeled, editable review paragraphs from two independent readings of a page."""

from functools import lru_cache
from pathlib import Path
import math
import os

from docx import Document
from docx.shared import Pt
from docx.enum.text import WD_COLOR_INDEX
from fontTools.ttLib import TTFont
import numpy as np
from PIL import ImageFilter, ImageFont

from exporter import mark
from model import Rejected
from verified_table import element
from visual_client import read_image


ROLES = {"body", "heading", "margin", "header", "footer"}


def check_cancel(cancel):
    if cancel and cancel.exists():
        raise Rejected("Conversion cancelled.")


def checked_box(line, size, *, border=False):
    values = line.get("box")
    if (
        not isinstance(values, list)
        or len(values) != 4
        or any(type(v) is not int for v in values)
    ):
        raise Rejected("The printed line boundaries could not be verified.")
    x, y, right, bottom = values
    if not (
        0 <= x < right <= size[0]
        and 0 <= y < bottom <= size[1]
        and (border or bottom - y <= size[1] / 8)
    ):
        raise Rejected("The printed line extends beyond its supported bounds.")
    return tuple(values)


def read(mode, image, count, cancel):
    check_cancel(cancel)
    pair = read_image(mode, image, count, socket_path=os.environ["PDFWORD_AI_SOCKET"])
    if len(pair) != 2 or any(not isinstance(result, dict) for result in pair):
        raise Rejected("Both independent page readings are required.")
    return pair


def valid_text(text):
    return (
        isinstance(text, str)
        and text.strip()
        and len(text) <= 700
        and text.isprintable()
        and "[unreadable]" not in text.lower()
    )


def is_measured_rule(line, size, rules):
    if (
        not isinstance(line, dict)
        or line.get("text") != ""
        or line.get("uncertain") is not False
    ):
        return False
    x, y, r, bottom = checked_box(line, size, border=True)

    def match(target):
        return any(
            max(abs(actual - expected) for actual, expected in zip(target, rule)) <= 4
            for rule in rules
        )

    return match((x, y, r, bottom)) or all(
        match(edge)
        for edge in (
            (x, y, r, y),
            (x, bottom, r, bottom),
            (x, y, x, bottom),
            (r, y, r, bottom),
        )
    )


def exclude_paper_edge(marks):
    """Ignore a narrow scan boundary only when it extends along the entire paper edge."""
    height, width = marks.shape
    for side in (marks, marks[:, ::-1]):
        strip = side[:, : max(1, width // 32)]
        ys, xs = np.nonzero(strip)
        if len(ys) < height // 2:
            continue
        bands = np.array_split(np.arange(height), 8)
        samples = [
            xs[(ys >= band[0]) & (ys <= band[-1])] for band in bands if len(band)
        ]
        if len(samples) != 8 or any(len(s) < height / 32 for s in samples):
            continue
        midpoints = [float(np.median(s)) for s in samples]
        centers = [float(band.mean()) for band in bands]
        slope, intercept = np.polyfit(centers, midpoints, 1)
        if (
            abs(slope) > 0.02
            or np.max(np.abs(slope * np.array(centers) + intercept - midpoints)) > 2
        ):
            continue
        near = np.abs(xs - (ys * slope + intercept)) <= 3
        if len(np.unique(ys[near])) > 0.65 * height:
            strip[ys[near], xs[near]] = False


def read_layout(image, cancel, ink_image=None, rules=()):
    first, second = read("word-layout", image, 0, cancel)
    if any(
        result.get("unsupported") is not False
        or not isinstance(result.get("lines"), list)
        for result in (first, second)
    ):
        raise Rejected(
            "The page contains artwork, a complex table or marks that need separate review."
        )
    if any(len(answer["lines"]) > 180 for answer in (first, second)):
        raise Rejected("The page exceeds the supported number of regions.")
    left, right = (
        [
            line
            for line in answer["lines"]
            if not is_measured_rule(line, image.size, rules)
        ]
        for answer in (first, second)
    )
    if not 1 <= len(left) == len(right) <= 160:
        raise Rejected("The readers could not confirm the number of printed lines.")
    gray = (image if ink_image is None else ink_image).convert("L")
    mask = np.asarray(gray) < 160
    covered = np.zeros(mask.shape, dtype=bool)
    result = []
    line_boxes = []
    disputed = []
    for a, b in zip(left, right):
        if (
            not isinstance(a, dict)
            or not isinstance(b, dict)
            or a.get("role") not in ROLES
            or a["role"] != b.get("role")
        ):
            raise Rejected("The readers could not confirm the layout or reading order.")
        boxes = [checked_box(line, image.size) for line in (a, b)]
        if max(abs(u - v) for u, v in zip(*boxes)) > 6:
            raise Rejected("The readers could not locate the same printed line.")
        x, y, r, bottom = (round((u + v) / 2) for u, v in zip(*boxes))
        line_boxes.append((x, y, r, bottom))
        region = mask[y:bottom, x:r]
        yy, xx = np.nonzero(region)
        if not len(xx) or region.mean() > 0.75:
            raise Rejected("The proposed line has insufficient printed text evidence.")
        box = (
            x + int(xx.min()),
            y + int(yy.min()),
            x + int(xx.max()) + 1,
            y + int(yy.max()) + 1,
        )
        # A second line cannot claim the same substantial block of printed ink.
        exact = covered[y:bottom, x:r]
        if np.count_nonzero(exact & region) > 0.35 * len(xx):
            raise Rejected("The printed regions overlap.")
        exact[:] = True
        text = a.get("text")
        needs_check = False
        if (
            a.get("uncertain") is not False
            or b.get("uncertain") is not False
            or text != b.get("text")
            or not valid_text(text)
        ):
            needs_check = True
            disputed.append(
                (
                    len(result),
                    (
                        max(0, x - 4),
                        max(0, y - 3),
                        min(image.width, r + 4),
                        min(image.height, bottom + 3),
                    ),
                )
            )
            if len(disputed) > 8:
                raise Rejected("Several printed lines require manual review.")
        result.append((text, a["role"], box, needs_check))
    padded = covered.copy()
    for x, y, r, bt in line_boxes:
        padded[max(0, y - 4) : bt + 4, max(0, x - 4) : r + 4] = True
    if np.any(mask & ~padded):
        raise Rejected("Some printed marks fall outside the transcribed regions.")
    # Paper grain can contain isolated darker pixels. Look for groups of
    # lighter strokes that still stand out against the nearby paper.
    background = np.asarray(gray.filter(ImageFilter.GaussianBlur(4)), dtype=np.int16)
    pale_marks = ((background - np.asarray(gray)) >= 18) & ~padded
    for x, y, r, bottom in rules:
        # Antialiasing can extend two pixels beyond the measured black core.
        pale_marks[max(0, y - 2) : bottom + 2, max(0, x - 2) : r + 2] = False
    exclude_paper_edge(pale_marks)
    if pale_marks.any():
        from PIL import Image

        local_density = np.asarray(
            Image.fromarray(pale_marks.astype(np.uint8) * 255).filter(
                ImageFilter.BoxBlur(6)
            )
        )
        if local_density.max() >= 30:  # At least 20 contrasting pixels in a 13x13 area.
            raise Rejected("Faint printed marks need separate review.")
    if disputed:
        from scan_reader import read_regions

        reread = read_regions(
            image, [box for _, box in disputed], cancel, printed_prose=True
        )
        for (index, _), (literal, _) in zip(disputed, reread, strict=True):
            _, role, location, needs_check = result[index]
            result[index] = (literal, role, location, needs_check)
    if not result:
        raise Rejected("No verifiable editable lines were found.")
    return result


@lru_cache(maxsize=8)
def reference(path):
    with TTFont(path) as face:
        supported = frozenset(face.getBestCmap() or {})
    return ImageFont.truetype(path, 192), supported


def write_layout(image, page_size, output, cancel, *, preserve_rules=False):
    rgb = np.asarray(image.convert("RGB"), dtype=np.int16)
    if (rgb.max(axis=2) - rgb.min(axis=2) > 14).any():
        raise Rejected("Colour or annotations require separate review.")
    rects = []
    ink_image = None
    if preserve_rules:
        ink_image, rects = separated_rules(image)
        # Intersecting interior strokes can be an actual data grid. Its cells
        # need a table reader; a set of positioned paragraphs would lose them.
        horiz = [r for r in rects if r[2] - r[0] > r[3] - r[1]]
        vert = [r for r in rects if r[2] - r[0] < r[3] - r[1]]
        if any(
            v[0] + 5 < h[2] and v[2] - 5 > h[0] and v[1] + 5 < h[1] < v[3] - 5
            for h in horiz
            for v in vert
        ):
            raise Rejected("Interior grid lines require an editable table.")
    lines = read_layout(image, cancel, ink_image, rects)
    doc = Document()
    for key, rel in list(doc.part.package.rels.items()):
        if rel.reltype.endswith("/thumbnail"):
            del doc.part.package.rels[key]
    doc.core_properties.author = doc.core_properties.last_modified_by = "Smart PDF"
    doc.core_properties.title = "AI transcription review copy"
    page = doc.sections[0]
    width, height = page_size
    page.page_width, page.page_height = Pt(width), Pt(height)
    page.top_margin = page.left_margin = page.right_margin = page.bottom_margin = Pt(0)
    fx, fy = image.width / width, image.height / height
    root = Path(
        os.environ.get("PDFWORD_SCAN_FONTS", "/usr/share/fonts/truetype/liberation")
    )
    for text, role, (left, top, right, bottom), needs_check in lines:
        check_cancel(cancel)
        heading = role in {"header", "heading"}
        path = root / (
            "LiberationSans-Bold.ttf" if heading else "LiberationSerif-Regular.ttf"
        )
        font, supported = reference(str(path))
        if any(ord(ch) not in supported for ch in text):
            raise Rejected(
                "An editable typeface for this script could not be verified."
            )
        l, t, r, b = font.getbbox(text, anchor="ls")
        size = round(2 * (bottom - top) / fy * 192 / max(1, b - t)) / 2
        natural = font.getlength(text) * size / 192
        if natural <= 0 or not 5 <= size <= 70:
            raise Rejected("A printed line has unsupported typography.")
        stretch = round(100 * (right - left) / fx / natural)
        x = left / fx - l * size / 192
        y = top / fy - t * size / 192 - size * 0.97
        if min(x, y) < 0 or not 50 <= stretch <= 150:
            raise Rejected("The transcribed line could not fit its printed region.")
        para = doc.add_paragraph()
        fmt = para.paragraph_format
        fmt.space_after = fmt.space_before = Pt(0)
        fmt.line_spacing = Pt(size * 1.2)
        fmt.widow_control = False
        para._p.get_or_add_pPr().append(
            element(
                "framePr",
                wrap="none",
                hAnchor="page",
                vAnchor="page",
                x=round(x * 20),
                y=round(y * 20),
                w=math.floor((width - x) * 20),
                hRule="auto",
                hSpace=0,
                vSpace=0,
            )
        )
        run = para.add_run(text)
        run.font.name = "Arial" if heading else "Times New Roman"
        run.font.size = Pt(size)
        run.bold = heading
        if needs_check:
            run.font.highlight_color = WD_COLOR_INDEX.YELLOW
        run._element.get_or_add_rPr().append(element("w", val=stretch))
    if rects:
        from prose_rules import add_rule

        for l, t, r, b in rects:
            add_rule(
                doc.paragraphs[0].add_run(),
                (l / fx, t / fy, (r - l) / fx, (b - t) / fy),
            )
    mark(doc.paragraphs[0], 0)
    doc.save(output)
    if [p.text for p in Document(output).paragraphs] != [line[0] for line in lines]:
        raise Rejected("The editable paragraphs did not retain every confirmed line.")


def separated_rules(image):
    """Extract long, continuous strokes; unresolved printed ink stays in the recognition image."""
    from PIL import Image

    grey = np.asarray(image.convert("L"))
    mask = grey < 172
    boxes = []
    for axis, rows in enumerate((mask, mask.T)):
        threshold = max(40, math.ceil(rows.shape[1] * (0.06 if axis else 0.15)))
        streaks = []
        for row_id in np.flatnonzero(rows.sum(axis=1) >= threshold):
            inds = np.flatnonzero(rows[row_id])
            for part in np.split(inds, np.flatnonzero(np.diff(inds) > 1) + 1):
                if len(part) >= threshold:
                    streaks.append((int(row_id), int(part[0]), int(part[-1]) + 1))
        groups = []
        for y, l, r in streaks:
            found = next(
                (
                    g
                    for g in reversed(groups)
                    if y == g[3] and abs(l - g[0]) <= 3 and abs(r - g[2]) <= 3
                ),
                None,
            )
            if found:
                found[0] = min(found[0], l)
                found[2] = max(found[2], r)
                found[3] = y + 1
            else:
                groups.append([l, y, r, y + 1])
        for l, t, r, b in groups:
            if b - t > max(7, rows.shape[1] * 0.005):
                raise Rejected("A wide printed band needs separate review.")
            if axis and r - l < rows.shape[1] * 0.15:
                # Short side edges are eligible only if they join two measured
                # horizontal rules at their ends.
                if not all(
                    any(
                        abs(y - hy) <= 4 and min(abs(t - hx), abs(b - hr)) <= 4
                        for hx, hy, hr, _ in boxes
                    )
                    for y in (l, r)
                ):
                    continue
            boxes.append((l, t, r, b) if axis == 0 else (t, l, b, r))
    if len(boxes) > 20:
        raise Rejected("A complex ruled page needs table review.")
    cleared = np.array(image.convert("RGB"), copy=True)
    for l, t, r, b in boxes:
        cleared[t:b, l:r] = 255
    return Image.fromarray(cleared), boxes
