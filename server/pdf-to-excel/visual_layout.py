"""Validate two visual table readings against printed rows and cell occupancy."""

import numpy as np


def intervals(bits):
    edges = np.diff(np.r_[0, bits, 0].astype(int))
    return list(
        zip(np.flatnonzero(edges == 1).tolist(), np.flatnonzero(edges == -1).tolist())
    )


def scan_plan(image):
    mask = np.asarray(image.convert("L")) < 160
    ruled = mask.sum(axis=1) > image.width * 0.65
    mask[ruled] = False
    bands = intervals(mask.any(axis=1))
    if not 2 <= len(bands) <= 120:
        raise ValueError("Unsupported scan line count")
    # Split strictly in an empty band, keeping whole printed lines together.
    cuts = (
        [0]
        + [(bands[i - 1][1] + bands[i][0]) // 2 for i in range(10, len(bands), 10)]
        + [image.height]
    )
    return (
        mask,
        bands,
        [image.crop((0, a, image.width, b)) for a, b in zip(cuts, cuts[1:])],
    )


def printed_grid(image, reading, size):
    """Certify unmerged table positions against continuous printed rules on both axes."""
    if reading.get("uncertain") is not False or reading.get("merges") != []:
        return None
    rows = reading["rows"]
    if not rows or not rows[0] or any(len(row) != len(rows[0]) for row in rows):
        return None
    ink = np.asarray(image.convert("L")) < 160
    h, w = ink.shape
    horizontal = intervals(ink.sum(axis=1) > w * 0.65)
    vertical = intervals(ink.sum(axis=0) > h * 0.65)
    if len(horizontal) != len(rows) + 1 or len(vertical) != len(rows[0]) + 1:
        return None
    xs = [(a + b - 1) // 2 for a, b in vertical]
    ys = [(a + b - 1) // 2 for a, b in horizontal]
    if not all(ink[y, xs[0] : xs[-1] + 1].all() for y in ys) or not all(
        ink[ys[0] : ys[-1] + 1, x].all() for x in xs
    ):
        return None

    def reaches_margin(mask, rules, first, last):
        # Rasterized line ends may extend through the outside border by their
        # own stroke width. Only ignore contiguous ink on a measured rule.
        for margin in (mask[:, :first][:, ::-1], mask[:, last:]):
            for y in np.flatnonzero(margin.any(axis=1)):
                band = next(((a, b) for a, b in rules if a <= y < b), None)
                if band is None:
                    return True
                ends = intervals(margin[y])
                if len(ends) != 1 or ends[0][0] != 0 or ends[0][1] > band[1] - band[0]:
                    return True
        return False

    if reaches_margin(
        ink, horizontal, vertical[0][0], vertical[-1][1]
    ) or reaches_margin(ink.T, vertical, horizontal[0][0], horizontal[-1][1]):
        return None
    content = ink.copy()
    for a, b in horizontal:
        content[a:b] = False
    for a, b in vertical:
        content[:, a:b] = False
    # Axes and page size share the same origin in cells_in_grid.
    origin_x, origin_y = xs[0], ys[0]
    xs = [x - origin_x for x in xs]
    ys = [y - origin_y for y in ys]
    return cells_in_grid(
        rows,
        [],
        content[origin_y:, origin_x:],
        xs,
        ys,
        (size[0] * xs[-1] / w, size[1] * ys[-1] / h),
    )


class AmbiguousGeometry(ValueError):
    pass


def assemble(answers, mask, bands, size):
    rows = []
    merges = []
    for answer in answers:
        if not isinstance(answer, dict) or answer.get("uncertain") is not False:
            raise ValueError("Uncertain visual reading")
        batch = answer["rows"]
        if len(batch) != min(10, len(bands) - len(rows)):
            raise AmbiguousGeometry("Printed row count mismatch")
        for r, c, rs, cs in answer["merges"]:
            if not (0 <= r < r + rs <= len(batch)):
                raise ValueError("Merge crosses strip boundary")
            merges.append((len(rows) + r, c, rs, cs))
        rows.extend(batch)
    nc = len(rows[0])
    if len(rows) != len(bands) or not 2 <= nc <= 32 or any(len(r) != nc for r in rows):
        raise ValueError("Inconsistent scan grid")
    # Use unmerged printed rows to measure full-height vertical gutters.
    body = mask.copy()
    owners = {}
    for r, c, rs, cs in merges:
        if not 0 <= c < c + cs <= nc or rs * cs < 2:
            raise ValueError("Invalid span")
        for i in range(r, r + rs):
            a, b = bands[i]
            body[a:b] = False
            for j in range(c, c + cs):
                if (i, j) in owners:
                    raise ValueError("Overlapping span")
                owners[i, j] = (r, c)
    projection = body.any(axis=0)
    gaps = [
        (b - a, (a + b) // 2)
        for a, b in intervals(~projection)
        if a and b < mask.shape[1]
    ]
    gaps.sort(reverse=True)
    if len(gaps) < nc - 1 or (
        len(gaps) >= nc and gaps[nc - 2][0] <= gaps[nc - 1][0] * 1.35
    ):
        raise AmbiguousGeometry("Ambiguous printed column boundaries")
    xs = [0, *sorted(x for _, x in gaps[: nc - 1]), mask.shape[1]]
    ys = [0, *[(a[1] + b[0]) // 2 for a, b in zip(bands, bands[1:])], mask.shape[0]]
    return cells_in_grid(rows, merges, mask, xs, ys, size)


def cells_in_grid(rows, merges, mask, xs, ys, size):
    owners = {}
    for r, c, rs, cs in merges:
        if (
            not (0 <= r < r + rs <= len(rows) and 0 <= c < c + cs < len(xs))
            or rs * cs < 2
        ):
            raise ValueError("Invalid span")
        for i in range(r, r + rs):
            for j in range(c, c + cs):
                if (i, j) in owners:
                    raise ValueError("Overlapping spans")
                owners[i, j] = (r, c)
    spans = {(r, c): (rs, cs) for r, c, rs, cs in merges}
    cells = []
    for i, row in enumerate(rows):
        for j, value in enumerate(row):
            if owners.get((i, j), (i, j)) != (i, j):
                if value:
                    raise ValueError("Covered cell has text")
                continue
            rs, cs = spans.get((i, j), (1, 1))
            if bool(mask[ys[i] : ys[i + rs], xs[j] : xs[j + cs]].any()) != bool(value):
                raise ValueError("Text occupancy differs from printed pixels")
            cells.append(dict(r=i, c=j, rs=rs, cs=cs, text=value))
    return dict(
        cells=cells,
        widths=[(b - a) * size[0] / xs[-1] for a, b in zip(xs, xs[1:])],
        heights=[(b - a) * size[1] / ys[-1] for a, b in zip(ys, ys[1:])],
        method="verified-ai",
    )
