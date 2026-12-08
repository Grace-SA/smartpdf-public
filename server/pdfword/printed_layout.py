"""Build an editable page from checked reading regions and measured native baselines."""

from collections import defaultdict
from contextlib import closing
from copy import deepcopy
from difflib import SequenceMatcher
from io import BytesIO
from functools import lru_cache
from pathlib import Path
from statistics import median
import os
import re

from PIL import ImageFont

from docx.enum.text import WD_COLOR_INDEX
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor

from exporter import mark
from verified_prose import font_style
from verified_table import element

DIGITS = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹", "0123456789")


def folded(s):
    return "".join(s.translate(DIGITS).split())


def white(g):
    c = g["non_stroking_color"]
    return c in (1, (1,), (1, 1, 1))


def readable_style(g):
    try:
        return font_style(g)
    except ValueError:
        name = g["fontname"].split("+")[-1].lower()
        if g["text"] in {"■", "□", "▪", "•"} and "dingbat" in name:
            return ("Arial", round(g["size"] * 2) / 2, False, False, (0, 0, 0))
        if name.startswith(("melior", "symbol")):
            return (
                "Times New Roman",
                round(g["size"] * 2) / 2,
                "bold" in name,
                "italic" in name,
                (0, 0, 0),
            )
        return None


def physical_lines(chars):
    buckets = defaultdict(list)
    for c in chars:
        buckets[round(c["matrix"][5], 1)].append(c)
    rows = []
    for baseline, chars in sorted(buckets.items(), reverse=True):
        ink = [c for c in chars if c["text"].strip()]
        if not ink:
            continue
        rows.append(
            dict(
                base=baseline,
                chars=chars,
                fs=median(c["size"] for c in ink),
                left=min(c["x0"] for c in ink),
                right=max(c["x1"] for c in ink),
            )
        )
    consumed = set()
    for i, row in enumerate(rows):
        literal = "".join(c["text"] for c in row["chars"]).strip()
        if not literal.isdigit() or len(literal) > 3:
            continue
        for other in rows[i + 1 : i + 3]:
            if (
                row["fs"] <= 0.83 * other["fs"]
                and 0 < row["base"] - other["base"] <= 0.75 * other["fs"]
                and (
                    row["left"] <= other["right"] + other["fs"]
                    and row["right"] >= other["left"] - other["fs"]
                )
            ):
                other["chars"] += row["chars"]
                consumed.add(i)
                break
    lines = []
    for i, row in enumerate(rows):
        if i in consumed:
            continue
        cs = sorted(row["chars"], key=lambda c: c["x0"])
        while cs and not cs[0]["text"].strip():
            cs.pop(0)
        while cs and not cs[-1]["text"].strip():
            cs.pop()
        if not cs:
            continue
        segments = []
        prev = None

        def add(value, st, raised, left, right):
            if (
                segments
                and segments[-1][1:3] == [st, raised]
                and segments[-1][0].isspace() == value.isspace()
            ):
                segments[-1][0] += value
                segments[-1][4] = right
            else:
                segments.append([value, st, raised, left, right])

        for c in cs:
            st = readable_style(c)
            if st is None:
                return []
            value = c["text"]
            if (
                prev is not None
                and segments
                and not segments[-1][0].isspace()
                and value.strip()
            ):
                gap = c["x0"] - prev["x1"]
                if gap > max(1.2, 0.19 * min(c["size"], prev["size"])):
                    add(" ", segments[-1][1], False, prev["x1"], c["x0"])
            raised = (
                row["base"] + 1.5 <= c["matrix"][5] and c["size"] < 0.85 * row["fs"]
            )
            add(value, st, raised, c["x0"], c["x1"])
            prev = c
        widths = [
            (segments[k + 1][3] if k + 1 < len(segments) else seg[4]) - seg[3]
            for k, seg in enumerate(segments)
        ]
        lines.append(
            dict(
                x=cs[0]["x0"],
                right=cs[-1]["x1"],
                base=row["base"],
                size=row["fs"],
                runs=[tuple(seg[:3]) for seg in segments],
                widths=widths,
            )
        )
    return lines


def text_of(rows):
    return " ".join("".join(v[0] for v in line["runs"]) for line in rows)


def native_paragraph_regions(blocks):
    """Group neighboring native lines where their printed margin and leading agree."""
    grouped = []
    previous = None
    for block in blocks:
        left, top, right, bottom = block["box"]
        joins = False
        if previous and previous["kind"] == block["kind"] == "prose":
            pl, pt, pr, pb = previous["box"]
            height = bottom - top
            # A raised mark can be returned as a line before its heading.
            raised = (
                grouped[-1]["text"] == previous["text"]
                and previous["text"].isdigit()
                and len(previous["text"]) <= 3
                and 0 < top - pt < height * 0.6
                and pb < bottom
                and abs(right - pl) <= height * 0.35
            )
            adjacent = (
                abs(left - pl) < 0.9
                and 0 <= top - pb <= height * 0.5
                and 0.65 <= (pb - pt) / max(1, height) <= 1.5
            )
            joins = raised or adjacent
        if joins:
            group = grouped[-1]
            l, t, r, b = group["box"]
            group["box"] = (min(l, left), min(t, top), max(r, right), max(b, bottom))
            group["text"] = (
                block["text"] + group["text"]
                if raised
                else group["text"] + " " + block["text"]
            )
        else:
            grouped.append(dict(block))
        previous = block
    return grouped


def visible_regions(page, blocks, image, trusted):
    """A native string can only populate an untrusted-font region if its literal
    characters are corroborated by the visual reading. Other regions use only
    words actually read from the printed image."""
    width, height = page.width, page.height
    original_text = [b for b in blocks if b["kind"] in ("prose", "heading", "table")]
    if not original_text:
        return None
    owned = [[] for _ in original_text]
    nonwhite = []
    sx, sy = image.width / width, image.height / height
    for c in page.chars:
        if not c["text"].strip():
            continue
        if white(c):
            l, t, r, b = (
                int(c["x0"] * sx),
                int(c["top"] * sy),
                int(c["x1"] * sx + 1),
                int(c["bottom"] * sy + 1),
            )
            if (
                r > l
                and b > t
                and image.crop((l, t, r, b)).convert("L").getextrema()[0] >= 250
            ):
                continue
            return None
        if not c["upright"] or not c["text"].isprintable():
            return None
        nonwhite.append(c)
    if not 1 <= len(nonwhite) <= 20000:
        return None
    for c in page.chars:
        if white(c):
            continue
        x = (c["x0"] + c["x1"]) / 2
        y = (c["top"] + c["bottom"]) / 2
        distances = []
        for i, reg in enumerate(original_text):
            l, t, r, b = reg["box"]
            dx = max(l - x, 0, x - r)
            dy = max(t - y, 0, y - b)
            if dx <= 3.5 and dy <= 3.5:
                distances.append((dx * dx + dy * dy, (r - l) * (b - t), i))
        if not distances:
            if c["text"].strip():
                return None
            continue
        owned[min(distances)[2]].append(c)
    planned = []
    for region, chars in zip(original_text, owned):
        if not chars:
            return None
        item = dict(region, chars=chars)
        if region["kind"] != "table":
            lines = physical_lines(chars)
            if not lines:
                return None
            literal = text_of(lines)
            if not trusted and folded(literal) != folded(region["text"]):
                # Preserve the visual reader's exact spelling and localize the
                # uncertainty; never copy a disputed native character.
                native_lines = lines
                lines = visual_line_breaks(lines, region["text"])
                if not lines:
                    return None
                native_words = literal.split()
                read_words = region["text"].split()
                matches = SequenceMatcher(
                    None, native_words, read_words, autojunk=False
                )
                item["disputed_spellings"] = {
                    word
                    for tag, _, _, start, end in matches.get_opcodes()
                    if tag != "equal"
                    for word in read_words[start:end]
                }
                item["adjusted"] = True
                item["verified_note_marks"] = restore_note_marks(native_lines, lines)
            # Keep a corroborated inter-word space where separately painted
            # PDF text objects abut (common in running headers).
            if (
                not trusted
                and not item.get("adjusted")
                and (
                    " ".join(text_of(lines).split()) != " ".join(region["text"].split())
                )
            ):
                starts = set()
                offset = 0
                for word in region["text"].split():
                    starts.add(offset)
                    offset += len(folded(word))
                offset = 0
                for line in lines:
                    previous_space = True
                    items = []
                    for value, style, raised in line["runs"]:
                        new = ""
                        for char in value:
                            if not char.isspace():
                                if offset in starts and not previous_space:
                                    new += " "
                                offset += 1
                            new += char
                            previous_space = char.isspace()
                        items.append((new, style, raised))
                    line["runs"] = items
            item["lines"] = lines
        planned.append(item)
    return planned


def restore_note_marks(source, output):
    """Carry a raised number only at its exact aligned offset in the visual reading."""
    old = folded(text_of(source))
    new = folded(text_of(output))
    alignment = SequenceMatcher(None, old, new, autojunk=False).get_matching_blocks()
    native_marks = {}
    offset = 0
    for line in source:
        for value, style, raised in line["runs"]:
            token = folded(value)
            if raised and token:
                if not token.isascii() or not token.isdecimal() or len(token) > 3:
                    return False
                match = next((b + offset - a for a, b, length in alignment
                              if a <= offset and offset + len(token) <= a + length), None)
                if match is None:
                    return False
                native_marks[match] = (token, style)
            offset += len(token)
    pending = []
    offset = 0
    for line in output:
        value, style, _ = line["runs"][0]
        pieces = []
        for part in re.split(r"([⁰¹²³⁴⁵⁶⁷⁸⁹]+)", value):
            if not part:
                continue
            if part[0] in "⁰¹²³⁴⁵⁶⁷⁸⁹":
                confirmed = native_marks.pop(offset, None)
                if not confirmed or folded(part) != confirmed[0]:
                    return False
                pieces.append((confirmed[0], confirmed[1], True))
            else:
                pieces.append((part, style, False))
            offset += len(folded(part))
        pending.append(pieces)
    if native_marks:
        return False
    for line, pieces in zip(output, pending, strict=True):
        if len(pieces) > 1 or any(raised for _, _, raised in pieces):
            line["runs"] = pieces
            # Pixel widths of individual visual tokens have not been measured.
            line["widths"] = [None] * len(pieces)
    return True


def visual_line_breaks(lines, text):
    # Native coordinates supply only break hints. All emitted characters in
    # this branch come from the reading of the rendered page.
    source = [folded(text_of([l])) for l in lines]
    target = folded(text)
    raw = " ".join(text.split())
    positions = [i for i, c in enumerate(raw) if not c.isspace()]
    if not positions or len(positions) != len(target):
        return None
    old = "".join(source)
    alignment = SequenceMatcher(None, old, target, autojunk=False)
    if alignment.ratio() < 0.93:
        return None
    matches = alignment.get_matching_blocks()
    cursor = 0
    start = 0
    out = []
    for i, (line, ref) in enumerate(zip(lines, source)):
        cursor += len(ref)
        if i == len(lines) - 1:
            end = len(raw)
        else:
            points = [
                (
                    max(a - cursor, cursor - (a + n), 0),
                    max(b, min(b + n, b + cursor - a)),
                )
                for a, b, n in matches
                if n
            ]
            _, mapped = min(points)
            end = positions[mapped] if mapped < len(positions) else len(raw)
        value = raw[start:end].strip()
        if not value:
            start = end
            continue
        st = max(line["runs"], key=lambda run: len(run[0]))[1]
        out.append(
            dict(line, runs=[(value, st, False)], widths=[line["right"] - line["x"]])
        )
        start = end
    return out if folded(text_of(out)) == target else None


@lru_cache(maxsize=96)
def metric_face(root, name, size, bold, italic):
    family = {"Arial": "Sans", "Times New Roman": "Serif", "Courier New": "Mono"}.get(
        name
    )
    if family is None:
        return None
    variant = (
        "BoldItalic"
        if bold and italic
        else "Bold"
        if bold
        else "Italic"
        if italic
        else "Regular"
    )
    path = Path(root) / f"Liberation{family}-{variant}.ttf"
    return (
        ImageFont.truetype(
            str(path), round(size * 16), layout_engine=ImageFont.Layout.BASIC
        )
        if path.is_file()
        else None
    )


def add_run(p, text, style, raised=False, highlight=False, width=None):
    name, size, bold, italic, col = style
    run = p.add_run(text)
    run.font.name = name
    run.font.size = Pt(size)
    run.bold = bold
    run.italic = italic
    run.font.color.rgb = RGBColor(*col)
    if width is not None:
        font = metric_face(
            os.environ.get(
                "PDFWORD_SCAN_FONTS", "/usr/share/fonts/truetype/liberation"
            ),
            name,
            size,
            bold,
            italic,
        )
        advance = font.getlength(text) / 16 if font else 0
        if advance > 0 and width > 0:
            if text.isspace():
                delta = round(20 * (width - advance) / len(text))
                if abs(delta) <= 1440 and delta:
                    run._r.get_or_add_rPr().append(element("spacing", val=delta))
            else:
                scale = round(100 * width / advance)
                if 65 <= scale <= 165 and scale != 100:
                    run._r.get_or_add_rPr().append(element("w", val=scale))
    if raised:
        # Preserve the original glyph size and raise its baseline.
        run._r.get_or_add_rPr().append(
            element("position", val=max(2, round(size * 0.85)))
        )
    if highlight:
        run.font.highlight_color = WD_COLOR_INDEX.YELLOW
    return run


def frame(doc, x, y, width, size, advance):
    p = doc.add_paragraph()
    fmt = p.paragraph_format
    fmt.space_before = fmt.space_after = Pt(0)
    fmt.line_spacing = Pt(advance)
    fmt.keep_with_next = fmt.keep_together = fmt.widow_control = False
    p._p.get_or_add_pPr().append(
        element(
            "framePr",
            wrap="none",
            hAnchor="page",
            vAnchor="page",
            x=round(20 * x),
            y=round(20 * y),
            w=round(20 * width),
            hRule="auto",
            hSpace=0,
            vSpace=0,
        )
    )
    return p


def render_paragraphs(doc, block, width, height):
    lines = block["lines"]
    i = 0
    while i < len(lines):
        start = lines[i]
        x = start["x"]
        size = start["size"]
        advance = (
            (start["base"] - lines[i + 1]["base"]) if i + 1 < len(lines) else size * 1.2
        )
        if not size * 0.9 <= advance <= size * 1.6:
            advance = size * 1.2
        j = i + 1
        while (
            j < len(lines)
            and abs(lines[j]["x"] - x) < 0.35
            and abs(lines[j]["size"] - size) < 0.35
            and abs(lines[j - 1]["base"] - lines[j]["base"] - advance) < 0.3
        ):
            j += 1
        y = height - start["base"] - advance + size * 0.23
        if y < 0:
            return False
        # The measured break fixes each printed line; extra width lets Word
        # retain the break under platform font substitution.
        p = frame(doc, x, y, max(12, width - x), size, advance)
        for n, line in enumerate(lines[i:j]):
            if n:
                p.add_run().add_break()
            for (literal, style, raised), measured in zip(
                line["runs"], line["widths"], strict=True
            ):
                run = add_run(p, literal, style, raised, width=measured)
                uncertain = block.get("disputed_spellings", set())
                if uncertain.intersection(literal.split()):
                    # Compute stretch once from the measured line. Preserve that
                    # stretch across the splits used to mark disputed words.
                    props = deepcopy(run._r.rPr)
                    first = True
                    for piece in re.findall(r"\s+|\S+", literal):
                        if first:
                            run.text = piece
                            first = False
                        else:
                            run = p.add_run(piece)
                            run._r.insert(0, deepcopy(props))
                        if piece in uncertain:
                            run.font.highlight_color = WD_COLOR_INDEX.YELLOW
        i = j
    return True


def set_picture_position(run, x, y):
    inline = run._r.xpath(".//wp:inline")[0]
    inline.tag = qn("wp:anchor")
    for attr, value in dict(
        distT=0,
        distB=0,
        distL=0,
        distR=0,
        simplePos=0,
        relativeHeight=0,
        behindDoc=1,
        locked=0,
        layoutInCell=1,
        allowOverlap=1,
    ).items():
        inline.set(attr, str(value))
    pos = OxmlElement("wp:simplePos")
    pos.set("x", "0")
    pos.set("y", "0")
    inline.insert(0, pos)
    for n, (axis, value) in enumerate((("H", x), ("V", y)), 1):
        anchor = OxmlElement("wp:position" + axis)
        anchor.set("relativeFrom", "page")
        offset = OxmlElement("wp:posOffset")
        offset.text = str(round(value * 12700))
        anchor.append(offset)
        inline.insert(n, anchor)
    extent = inline.find(qn("wp:extent"))
    extent.addnext(OxmlElement("wp:wrapNone"))


def residue_images(native, original, size):
    """Retain only visible, non-text ink. Do not reveal artwork hidden behind text."""
    import pypdfium2 as pdfium
    from PIL import Image
    import numpy as np

    raw = pdfium.raw
    objects = list(native.get_objects())
    if any(
        o.type not in (raw.FPDF_PAGEOBJ_TEXT, raw.FPDF_PAGEOBJ_PATH) for o in objects
    ):
        return None
    texts = [o for o in objects if o.type == raw.FPDF_PAGEOBJ_TEXT]
    changed = []
    try:
        for o in texts:
            if not raw.FPDFPageObj_SetIsActive(o, False):
                return None
            changed.append(o)
        with closing(
            native.render(scale=original.width / size[0], draw_annots=True)
        ) as bmp:
            blank = bmp.to_pil().convert("RGB")
    finally:
        for o in changed:
            raw.FPDFPageObj_SetIsActive(o, True)
    if blank.size != original.size:
        return None
    src = np.asarray(original)
    art = np.asarray(blank)
    keep = (np.min(art, axis=2) < 245) & (
        np.abs(src.astype("int16") - art).max(axis=2) < 3
    )
    clean = np.full_like(src, 255)
    clean[keep] = src[keep]
    rows = np.flatnonzero(keep.any(axis=1))
    parts = []
    for band in np.split(rows, np.flatnonzero(np.diff(rows) > 1) + 1):
        if not len(band):
            continue
        y = int(band[0])
        end = int(band[-1]) + 1
        xs = np.flatnonzero(keep[y:end].any(axis=0))
        for span in np.split(xs, np.flatnonzero(np.diff(xs) > 6) + 1):
            if not len(span):
                continue
            x = int(span[0])
            r = int(span[-1]) + 1
            if (end - y) * (r - x) > original.width * original.height * 0.3:
                return None
            parts.append((x, y, Image.fromarray(clean[y:end, x:r])))
    return parts if len(parts) <= 128 else None


def grid_geometry(block, page):
    rows = block["rows"]
    if not rows or len(rows[0]) < 2:
        return None
    l, t, r, b = block["box"]
    n = len(rows[0])
    vertical = [
        e
        for e in page.edges
        if e["orientation"] == "v"
        and l < e["x0"] < r
        and e["top"] < b
        and e["bottom"] > t
    ]
    xs = sorted({round(e["x0"], 1) for e in vertical})
    ys = sorted({round(y, 1) for e in vertical for y in (e["top"], e["bottom"])})
    # A decorative bottom border can extend every vertical rule beyond
    # the last data row. Remove only edge bands with no source characters.
    while len(ys) > len(rows) + 1:
        if any(
            l <= (c["x0"] + c["x1"]) / 2 <= r
            and ys[-2] <= (c["top"] + c["bottom"]) / 2 <= ys[-1]
            and c["text"].strip()
            for c in page.chars
        ):
            break
        ys.pop()
    if len(xs) != n - 1 or len(ys) != len(rows) + 1:
        return None
    horizontal = [
        e
        for e in page.edges
        if e["orientation"] == "h"
        and abs(e["top"] - ys[0]) < 1
        and e["x0"] <= xs[0]
        and e["x1"] >= xs[-1]
    ]
    if not horizontal:
        return None
    edge = max(horizontal, key=lambda e: e["width"])
    xs = [edge["x0"]] + xs + [edge["x1"]]
    return (xs, ys) if all(j - i > 8 for i, j in zip(xs, xs[1:])) else None


def leader_literal(text):
    return re.sub(r"[.·]{2,}$", "", folded(text))


def floating_table(doc, block, page):
    from docx.enum.table import WD_ROW_HEIGHT_RULE

    cols, ys = grid_geometry(block, page)
    rows = block["rows"]
    tab = doc.add_table(len(rows), len(cols) - 1)
    tab.autofit = False
    pr = tab._tbl.tblPr
    pr.insert(
        0,
        element(
            "tblpPr",
            vertAnchor="page",
            horzAnchor="page",
            tblpX=round(cols[0] * 20),
            tblpY=round(ys[0] * 20),
            leftFromText=0,
            rightFromText=0,
            topFromText=0,
            bottomFromText=0,
        ),
    )
    for j, col in enumerate(tab.columns):
        col.width = Pt(cols[j + 1] - cols[j])
        for cell in col.cells:
            cell.width = col.width
    pad = element("tblCellMar")
    for edge in ("top", "left", "right", "bottom"):
        pad.append(element(edge, w=0, type="dxa"))
    pr.append(pad)
    for i, row in enumerate(rows):
        tab.rows[i].height = Pt(ys[i + 1] - ys[i])
        tab.rows[i].height_rule = WD_ROW_HEIGHT_RULE.EXACTLY
        for j, value in enumerate(row):
            cell = tab.cell(i, j)
            chars = [
                c
                for c in block["chars"]
                if cols[j] <= (c["x0"] + c["x1"]) / 2 < cols[j + 1]
                and ys[i] <= (c["top"] + c["bottom"]) / 2 < ys[i + 1]
            ]
            lines = physical_lines(chars)
            if leader_literal(text_of(lines)) != leader_literal(value):
                # Use model text for a disputed cell; retain enough space for
                # wrapping instead of clipping it to a measured row.
                tab.rows[i].height_rule = WD_ROW_HEIGHT_RULE.AT_LEAST
                pp = cell.paragraphs[0]
                sz = min((c["size"] for c in chars), default=8)
                pp.paragraph_format.space_after = Pt(0)
                pp.paragraph_format.line_spacing = Pt(sz * 1.05)
                add_run(
                    pp, value, ("Arial", sz, False, False, (0, 0, 0)), highlight=True
                )
                continue
            last = ys[i]
            for k, line in enumerate(lines):
                pp = cell.paragraphs[0] if not k else cell.add_paragraph()
                fmt = pp.paragraph_format
                fmt.space_after = Pt(0)
                fmt.widow_control = False
                bottom = page.height - line["base"] + line["size"] * 0.23
                advance = max(1, bottom - last)
                spacing = min(advance, line["size"] * 1.15)
                fmt.space_before = Pt(advance - spacing)
                fmt.line_spacing = Pt(spacing)
                fmt.left_indent = Pt(max(0, line["x"] - cols[j]))
                last = bottom
                for (literal, style, raised), measured in zip(
                    line["runs"], line["widths"], strict=True
                ):
                    add_run(pp, literal, style, raised, width=measured)
    return tab


def placed_page(doc, blocks, page, native, image, index, trusted, signature_boxes):
    if index or len(doc.paragraphs) or not blocks:
        return None
    size = (page.width, page.height)
    specs = visible_regions(page, blocks, image, trusted)
    if not specs or any(
        b["kind"] == "table" and grid_geometry(b, page) is None for b in specs
    ):
        return None
    pieces = residue_images(native, image, size)
    if pieces is None:
        return None
    sx = image.width / size[0]
    sy = image.height / size[1]
    for l, t, r, b in signature_boxes:
        box = (int(l * sx), int(t * sy), int(r * sx + 0.999), int(b * sy + 0.999))
        pieces.append((box[0], box[1], image.crop(box)))
    sec = doc.sections[0]
    sec.page_width = Pt(size[0])
    sec.page_height = Pt(size[1])
    sec.top_margin = sec.bottom_margin = sec.left_margin = sec.right_margin = Pt(0)
    sec.header_distance = sec.footer_distance = Pt(0)
    groups = []
    for spec in specs:
        count = len(doc.paragraphs)
        if spec["kind"] == "table":
            floating_table(doc, spec, page)
        elif not render_paragraphs(doc, spec, *size):
            raise ValueError("Unsupported text position")
        else:
            groups.append((spec, doc.paragraphs[count:]))
    if not any(s["kind"] == "table" for s in specs):
        from printed_footnotes import column_note_plan, reflow_column_notes

        plan = column_note_plan(groups, page)
        if plan:
            reflow_column_notes(doc, plan)
            mark(doc.paragraphs[0], index)
            if all(part.height <= 3 * sy and part.width >= 12 * part.height
                   for _, _, part in pieces) and not signature_boxes:
                # The residue consists only of printed separator lines. Word
                # draws its own footnote separators as the notes reflow.
                doc.add_paragraph("Reflowed source columns · editable numbered notes")
                return 0, 0
            doc.add_page_break()
            doc.add_paragraph("Printed reference · compare columns and numbered notes")
            buf = BytesIO()
            image.save(buf, "PNG")
            buf.seek(0)
            doc.add_picture(buf, width=Pt(size[0] - 96))
            return 0, 1
    if trusted and not any(s["kind"] == "table" for s in specs):
        from printed_footnotes import bind_notes

        bind_notes(doc, groups, page)
    anchor = doc.add_paragraph()
    anchor.paragraph_format.space_after = Pt(0)
    anchor.paragraph_format.line_spacing = Pt(1)
    mark(doc.paragraphs[0], index)
    for x, y, part in pieces:
        buf = BytesIO()
        part.save(buf, "PNG")
        buf.seek(0)
        run = anchor.add_run()
        run.add_picture(buf, width=Pt(part.width / sx), height=Pt(part.height / sy))
        set_picture_position(run, x / sx, y / sy)
    return (sum(b["kind"] == "table" for b in specs), len(pieces))
