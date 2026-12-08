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


def checkbox_grids(blocks, other, image, size):
    """Replace only a complete rectangular run with one editable Word table."""
    options = {}
    for i, b in enumerate(blocks):
        if b["kind"] != "prose" or not b["text"].startswith("☐ "):
            continue
        box = b["box"]
        tolerance = (box[3] - box[1]) * 0.35
        matches = [a for a in other if a["kind"] == "prose" and a["text"] == b["text"]
                   and all(abs(a["box"][j] - box[j]) <= tolerance for j in (0,1,3))]
        if len(matches) == 1:
            mark = square_position(image, box, size)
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
            if max(ids) - min(ids) + 1 != len(ids):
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
    out = []
    i = 0
    while i < len(blocks):
        count, block = replacements.get(i, (1, blocks[i]))
        out.append(block)
        i += count
    return out
