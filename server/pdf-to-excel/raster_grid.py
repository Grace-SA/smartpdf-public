"""Validate editable cells against a single upright ruled scan without using an answer key."""

from itertools import groupby

from PIL import Image, ImageOps


def coordinates(mask, horizontal):
    view = mask if horizontal else mask.transpose(Image.Transpose.TRANSPOSE)
    rows = []
    for y in range(view.height):
        line = view.crop((0, y, view.width, y + 1)).tobytes()
        if max(map(len, line.split(b"\x00"))) >= max(40, view.width // 12):
            rows.append(y)
    lines = []
    for _, group in groupby(enumerate(rows), lambda pair: pair[1] - pair[0]):
        band = [p for _, p in group]
        if len(band) > 5:
            return []
        lines.append((band[0] + band[-1]) // 2)
    return lines


def wall(mask, horizontal, at, lo, hi):
    if hi - lo < 16:
        raise ValueError("Grid too narrow")
    region = (
        (lo + 4, at - 2, hi - 3, at + 3)
        if horizontal
        else (at - 2, lo + 4, at + 3, hi - 3)
    )
    crop = mask.crop(region)
    if not horizontal:
        crop = crop.transpose(Image.Transpose.TRANSPOSE)
    bands = [crop.crop((0, i, crop.width, i + 1)).tobytes() for i in range(crop.height)]
    coverage = max(sum(bool(v) for v in band) / crop.width for band in bands)
    if coverage >= 0.98:
        return True
    # A word in a merged cell can cross a hypothetical divider. Its isolated
    # ink cannot connect the two grid intersections.
    isolated = all(not any(band[:5] + band[-5:]) for band in bands)
    longest = max(len(run) for band in bands for run in band.split(b"\x00"))
    isolated_ink = longest <= 4 or (longest <= crop.width / 3 and len(set(bands)) > 2)
    if coverage <= 0.03 or (isolated and isolated_ink):
        return False
    raise ValueError("Broken or ambiguous grid line")


def raster_grid(image, scale):
    if image.width * image.height > 4_000_000:
        raise ValueError("Image exceeds grid pilot size")
    mask = ImageOps.grayscale(image).point(lambda v: 255 if v < 160 else 0)
    xs, ys = coordinates(mask, False), coordinates(mask, True)
    if not 3 <= len(xs) <= 31 or not 3 <= len(ys) <= 101:
        raise ValueError("No single supported grid")
    outer = mask.copy()
    outer.paste(0, (max(0, xs[0] - 3), max(0, ys[0] - 3), xs[-1] + 4, ys[-1] + 4))
    if outer.getbbox():
        raise ValueError("Additional content outside grid")
    rows, cols = len(ys) - 1, len(xs) - 1
    hs = [[wall(mask, True, y, l, r) for l, r in zip(xs, xs[1:])] for y in ys]
    vs = [[wall(mask, False, x, t, b) for x in xs] for t, b in zip(ys, ys[1:])]
    if not all(hs[0] + hs[-1]) or not all(line[0] and line[-1] for line in vs):
        raise ValueError("Unclosed table")
    unseen = {(i, j) for i in range(rows) for j in range(cols)}
    result = {}
    while unseen:
        start = min(unseen)
        group, stack = {start}, [start]
        unseen.remove(start)
        while stack:
            i, j = stack.pop()
            for neighbor, closed in [
                ((i - 1, j), hs[i][j]),
                ((i + 1, j), hs[i + 1][j]),
                ((i, j - 1), vs[i][j]),
                ((i, j + 1), vs[i][j + 1]),
            ]:
                if not closed and neighbor in unseen:
                    unseen.remove(neighbor)
                    stack.append(neighbor)
                    group.add(neighbor)
        top, left = start
        bottom, right = max(i for i, _ in group) + 1, max(j for _, j in group) + 1
        if group != {(i, j) for i in range(top, bottom) for j in range(left, right)}:
            raise ValueError("Nonrectangular cell")
        if any(
            hs[i][j] for i in range(top + 1, bottom) for j in range(left, right)
        ) or any(vs[i][j] for i in range(top, bottom) for j in range(left + 1, right)):
            raise ValueError("Partial internal divider")
        l, t, r, b = xs[left] + 4, ys[top] + 4, xs[right] - 3, ys[bottom] - 3
        box = mask.crop((l, t, r, b)).getbbox()
        if not box:
            box = (0, 0, 0, 0)
        box = [l + box[0], t + box[1], l + box[2], t + box[3]]
        result[(top, left)] = dict(
            box=box,
            row=top,
            col=left,
            rowspan=bottom - top,
            colspan=right - left,
            kind="cell",
        )
    cells = [
        dict(r=i, c=j, rs=v["rowspan"], cs=v["colspan"], text="")
        for (i, j), v in sorted(result.items())
    ]
    return dict(
        cells=cells,
        widths=[(b - a) / scale for a, b in zip(xs, xs[1:])],
        heights=[(b - a) / scale for a, b in zip(ys, ys[1:])],
        bbox=[xs[0] / scale, ys[0] / scale, xs[-1] / scale, ys[-1] / scale],
        method="printed-grid",
    )
