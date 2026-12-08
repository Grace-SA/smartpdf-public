"""Recover row/column ownership of visually corroborated checkbox labels."""
from itertools import groupby

import numpy as np


def square_position(image, box, size):
    """Find an isolated printed square outline near the predicted start of a label."""
    sx, sy = image.width / size[0], image.height / size[1]
    left, top, right, bottom = box
    h = (bottom - top) * sy
    if not 6 <= h <= 80:
        return None
    x = max(0, round(left * sx - 0.3 * h))
    y = max(0, round(top * sy - 0.3 * h))
    crop = image.crop((x, y, min(image.width, round(min(right * sx, left * sx + 1.6 * h))),
                       min(image.height, round(bottom * sy + 0.3 * h)))).convert("L")
    ink = np.asarray(crop) < 160
    columns = np.flatnonzero(ink.any(axis=0))
    for span in np.split(columns, np.flatnonzero(np.diff(columns) > 1) + 1):
        if not len(span):
            continue
        band = ink[:, span]
        ys = np.flatnonzero(band.any(axis=1))
        rect = band[ys[0]:ys[-1] + 1]
        rh, rw = rect.shape
        if not (0.45*h <= rh <= 1.45*h and 0.8*rh <= rw <= 1.2*rh
                and abs(x + span[0] - left*sx) <= 0.35*h):
            continue
        # All four edges and an empty interior distinguish the unchecked box
        # from a filled control, a letter stem, or a mark selected by the user.
        if (rect.any(axis=1).all() and rect.sum(axis=0)[:max(1,rw//4)].max() >= 0.84*rh
                and rect.sum(axis=0)[-max(1,rw//4):].max() >= 0.84*rh
                and rect.sum(axis=1)[:max(1,rh//4)].max() >= 0.84*rw
                and rect.sum(axis=1)[-max(1,rh//4):].max() >= 0.84*rw
                and not rect[rh//3:rh-rh//3, rw//3:rw-rw//3].any()):
            return (x + span[0]) / sx, (y + ys[0]) / sy, rh / sy
    return None


def rectangular_runs(rows, positions):
    """Split at headings, missing slots, large vertical gaps, or shifted columns."""
    run = []
    for row in rows:
        if run and (len(row) != len(run[-1]) or any(
            abs(positions[i][0] - positions[j][0]) >= 0.4 * positions[i][2]
            or not 0 < positions[j][1] - positions[i][1] <= 3 * positions[i][2]
            for i, j in zip(run[-1], row)
        )):
            if len(run) >= 2:
                yield run
            run = []
        if len(row) >= 2:
            run.append(row)
    if len(run) >= 2:
        yield run


def locate_square(box, marks):
    """Associate a label only with a unique outline on its printed line."""
    left, top, right, bottom = box
    center = (top + bottom) / 2
    candidates = [
        mark for mark in marks
        if abs(center - (mark[1] + mark[2] / 2)) <= 0.7 * mark[2]
        and -0.7 * mark[2] <= left - mark[0] <= 2.2 * mark[2]
        and right > mark[0] + mark[2]
    ]
    return candidates[0] if len(candidates) == 1 else None


def individual_options(blocks, marks):
    """Resolve a reader's single row or column of labels using the printed marks."""
    expanded = []
    for b in blocks:
        text = b.get("text", "")
        if b["kind"] != "prose" or not text.startswith("☐ ") or text.count("☐") < 2:
            expanded.append(b)
            continue
        labels = ["☐ " + part.strip() for part in text.split("☐")[1:]]
        left, top, right, bottom = b["box"]
        inside = [(x,y,h) for x,y,h in marks
                  if left - 2.2*h <= x <= right - h and top - 0.7*h < y+h/2 < bottom + 0.3*h]
        vertical = sorted((m for m in inside if -0.7*m[2] <= left-m[0] <= 2.2*m[2]),
                          key=lambda m: m[1])
        horizontal = sorted((m for m in inside if abs((top+bottom)/2-m[1]-m[2]/2) <= 0.7*m[2]),
                            key=lambda m: m[0])
        axis = [line for line in (vertical,horizontal) if len(line)==len(labels)]
        if len(axis) != 1 or any(label == "☐ " for label in labels):
            expanded.append(b)
            continue
        line = axis[0]
        for i, (label, (x,y,h)) in enumerate(zip(labels,line)):
            end = min(right,line[i+1][0]) if line is horizontal and i+1<len(line) else right
            expanded.append(dict(b, text=label, box=(x,y,end,y+h), review=True, option_source=b))
    return expanded


def checkbox_grids(blocks, other, image, size):
    """Match both readers to the same physical outline before grouping labels."""
    def option(block):
        return block["kind"] == "prose" and block["text"].startswith("☐ ")

    if sum(b["text"].count("☐") for b in blocks if option(b)) < 4:
        return blocks
    sx, sy = image.width / size[0], image.height / size[1]
    marks = [(x / sx, y / sy, h / sy) for x, y, h in printed_squares(image)]
    # Keep the original reading until a complete group is corroborated.
    original = blocks
    blocks = individual_options(blocks, marks)
    other = individual_options(other, marks)
    corroborated = {}
    for b in other:
        if option(b):
            mark = locate_square(b["box"], marks)
            if mark:
                corroborated.setdefault(mark, []).append(b["text"])
    options = {}
    for i, b in enumerate(blocks):
        if option(b):
            mark = locate_square(b["box"], marks)
            if mark:
                options[i] = mark
    replacements = {}
    for eligible, indices in groupby(range(len(blocks)), key=options.__contains__):
        if not eligible:
            continue
        rows = []
        for i in sorted(indices, key=lambda i: options[i][1]):
            x, y, h = options[i]
            if not rows or abs(y - options[rows[-1][0]][1]) > 0.4*h:
                rows.append([])
            rows[-1].append(i)
        for row in rows:
            row.sort(key=lambda i: options[i][0])
        for run in rectangular_runs(rows, options):
            ids = [i for row in run for i in row]
            if (max(ids) - min(ids) + 1 != len(ids)
                    or any(corroborated.get(options[i]) != [blocks[i]["text"]] for i in ids)):
                continue
            start, stop = min(ids), max(ids) + 1
            def splits_reading(i):
                return (0 < i < len(blocks) and blocks[i].get("option_source") is not None
                        and blocks[i].get("option_source") is blocks[i-1].get("option_source"))
            if splits_reading(start) or splits_reading(stop):
                continue
            # A missing reader box must not turn a three-column form into a
            # plausible two-column table with the remaining options detached.
            lefts = [options[i][0] for i in run[0]]
            row_heads = [options[row[0]] for row in run]
            first = row_heads[0]
            extra = [x for x, y, h in marks
                     if abs(y-first[1]) < 0.4*h and abs(h-first[2]) < 0.3*h
                     and not any(abs(x-left) < 0.4*h for left in lefts)]
            if any(all(any(abs(mx-x) < 0.4*h and abs(my-y) < 0.4*h
                           and abs(mh-h) < 0.3*h for mx,my,mh in marks)
                       for _,y,h in row_heads) for x in extra):
                continue
            # A label extending into the neighboring control has ambiguous ownership.
            if any(blocks[i]["box"][2] > blocks[j]["box"][0]
                   for row in run for i, j in zip(row, row[1:])):
                continue
            boxes = [blocks[i]["box"] for i in ids]
            grid = dict(
                kind="table",
                box=(min(b[0] for b in boxes), min(b[1] for b in boxes),
                     max(b[2] for b in boxes), max(b[3] for b in boxes)),
                rows=[[blocks[i]["text"] for i in row] for row in run],
                text="", review=True, checkbox_grid=True,
            )
            replacements[min(ids)] = (len(ids), grid)
    if not replacements:
        return original
    out = []
    i = 0
    while i < len(blocks):
        count, block = replacements.get(i, (1, blocks[i]))
        source = block.get("option_source")
        if source is not None:
            block = source
            while i+count < len(blocks) and blocks[i+count].get("option_source") is source:
                count += 1
        out.append(block)
        i += count
    return out


def printed_squares(image):
    """Measure candidate empty controls directly from the page raster."""
    ink = np.asarray(image.convert("L")) < 160
    starts = ink.copy()
    starts[:, 1:] &= ~ink[:, :-1]
    starts[1:, :] &= ~ink[:-1, :]
    # The top edge must extend for at least six pixels.
    yy, xx = np.nonzero(starts[:, :-5] & ink[:, 5:])
    if len(xx) > 25000:
        return []
    found = []
    for y, x in zip(yy, xx):
        segment = ink[y, x:x+52]
        gap = np.flatnonzero(~segment)
        if not len(gap) or not 7 <= gap[0] <= 48:
            continue
        edge = int(gap[0])
        if y + edge > image.height or x + edge > image.width:
            continue
        if ink[y+edge//2, x+edge//2] or not ink[y+edge//2, x:x+3].any():
            continue
        mark = square_position(image, (x,y,x+edge+3,y+edge), image.size)
        if not mark:
            continue
        if not any(abs(mark[0]-x) + abs(mark[1]-y) < 0.4*h for x,y,h in found):
            found.append(mark)
            if len(found) > 256:
                return []
    return found


def printed_option_matrix(image):
    """Route an image-only form by repeated empty square outlines on two axes."""
    rows = []
    for mark in printed_squares(image):
        left, top, height = mark
        if not rows or abs(top - rows[-1][0][1]) > 0.4*height:
            rows.append([])
        row = rows[-1]
        if not any(abs(left-prev[0]) <= height for prev in row):
            row.append(mark)
        if len(row) < 2:
            continue
        for earlier in reversed(rows[:-1]):
            if top - earlier[0][1] > 6*height:
                break
            if (len(earlier) >= 2 and sum(any(abs(a[0]-b[0]) < 0.4*height
                                                for b in earlier) for a in row) >= 2):
                return True
    return False
