"""Reassign complete words only inside a uniquely matching closed source grid."""

from collections import Counter
import math


def recover_partition(model, native):
    from layout_tables import overlap

    rows, cols = len(model.get("heights", [])), len(model.get("widths", []))
    box = model.get("bbox")
    if not 2 <= rows <= 300 or not 3 <= cols <= 40 or not valid_box(box):
        return model
    expected = words(model)
    if not expected:
        return model
    options = []
    for candidate in native:
        widths, heights = candidate.get("widths", []), candidate.get("heights", [])
        bounds = candidate.get("bbox")
        if (
            not candidate.get("closedGrid")
            or (len(heights), len(widths)) != (rows, cols)
            or not valid_box(bounds)
            or overlap(bounds, box) < 0.95
            or not all(
                isinstance(v, (int, float)) and math.isfinite(v) and v > 0
                for v in widths + heights
            )
            or abs(sum(widths) - (bounds[2] - bounds[0])) > 3
            or abs(sum(heights) - (bounds[3] - bounds[1])) > 3
        ):
            continue
        occupied = set()
        valid = True
        for cell in candidate.get("cells", []):
            indices = [cell.get(k) for k in ["r", "c", "rs", "cs"]]
            if not all(isinstance(i, int) for i in indices):
                valid = False
                break
            r, c, rs, cs = indices
            if not (0 <= r < r + rs <= rows and 0 <= c < c + cs <= cols):
                valid = False
                break
            area = {(y, x) for y in range(r, r + rs) for x in range(c, c + cs)}
            if occupied & area:
                valid = False
                break
            occupied.update(area)
        if (
            valid
            and len(occupied) == rows * cols
            and words(candidate) == expected
            and row_words(candidate) == row_words(model)
            and protected_cells(candidate) == protected_cells(model)
        ):
            options.append(candidate)
    return options[0] if len(options) == 1 else model


def valid_box(box):
    return bool(
        box
        and len(box) == 4
        and all(isinstance(v, (int, float)) and math.isfinite(v) for v in box)
        and box[0] < box[2]
        and box[1] < box[3]
    )


def words(table):
    # Preserve whole tokens, signs, separators, case and multiplicity. Equal
    # character bags alone could silently turn 12 into 21 or No into On.
    return Counter(
        token for cell in table.get("cells", []) for token in cell["text"].split()
    )


def row_words(table):
    # This path repairs column ownership. It must never turn a valid logical
    # record into a different row merely because their token bags match.
    result = {}
    for cell in table.get("cells", []):
        result.setdefault(cell["r"], Counter()).update(cell["text"].split())
    return {row: tokens for row, tokens in result.items() if tokens}


def protected_cells(table):
    # Existing header labels and horizontal group spans have already been
    # verified by the header pipeline. A broad physical rectangle must not
    # flatten those independent logical headings.
    return sorted(
        (c["r"], c["c"], c["rs"], c["cs"], tuple(c["text"].split()))
        for c in table["cells"]
        if (c["r"] == 0 and c["text"].strip()) or c["cs"] > 1
    )


def split_parallel_headers(item, page):
    """Split repeated side-by-side headers only when each side owns its row rules."""
    from copy import deepcopy
    from collections import defaultdict
    from layout_tables import model_box, local_box, physical_page

    data = item["data"]
    nc = data["num_cols"]
    nr = data["num_rows"]
    if nc % 2 or not 4 <= nc <= 24 or not 3 <= nr <= 80:
        return [item]
    mid = nc // 2
    cells = data["table_cells"]
    if len(cells) != nr * nc or any(
        c["row_span"] != 1
        or c["col_span"] != 1
        or not c.get("bbox")
        or not c["text"].strip()
        for c in cells
    ):
        return [item]
    by_index = {
        (c["start_row_offset_idx"], c["start_col_offset_idx"]): c for c in cells
    }
    if set(by_index) != {(r, c) for r in range(nr) for c in range(nc)}:
        return [item]
    names = [by_index[0, c]["text"].strip() for c in range(nc)]
    if names[:mid] != names[mid:] or len(set(names[:mid])) != mid:
        return [item]
    if any(not by_index[0, c]["column_header"] for c in range(nc)):
        return [item]
    groups = defaultdict(list)
    frame = model_box(item["prov"][0]["bbox"], page)
    edges = getattr(physical_page(page), "edges", ())
    for e in edges:
        if e.get("orientation") == "h" and frame[1] - 3 <= e["top"] <= frame[3] + 3:
            groups[round(e["x0"], 1), round(e["x1"], 1)].append(e["top"])
    parts = []
    for start in (0, mid):
        members = [by_index[r, c] for r in range(nr) for c in range(start, start + mid)]
        bounds = [model_box(c["bbox"], page) for c in members]
        lower = []
        for (left, right), lines in groups.items():
            if (
                min(b[0] for b in bounds) < left - 0.5
                or max(b[2] for b in bounds) > right + 0.5
            ):
                continue
            # Each row must lie fully above its own closing rule. A repeated label
            # over two subgroups of one table shares row boundaries and is retained.
            ends = []
            for r in range(nr):
                row = bounds[r * mid : (r + 1) * mid]
                bottom = max(b[3] for b in row)
                ceiling = (
                    min(b[1] for b in bounds[(r + 1) * mid : (r + 2) * mid])
                    if r + 1 < nr
                    else bottom + 12
                )
                between = {
                    round(y, 1) for y in lines if bottom - 0.5 <= y <= ceiling + 0.5
                }
                if len(between) != 1:
                    break
                ends.append(between.pop())
            if len(ends) == nr:
                lower.append((left, right, ends))
        if len(lower) != 1:
            return [item]
        left, right, ends = lower[0]
        parts.append((left, right, ends, members, min(b[1] for b in bounds)))
    if parts[0][1] + 2 >= parts[1][0] or abs(parts[0][2][-1] - parts[1][2][-1]) < 4:
        return [item]
    if not any(abs(a - b) > 3 for a, b in zip(parts[0][2][1:-1], parts[1][2][1:-1])):
        return [item]
    result = []
    for i, (left, right, ends, members, top) in enumerate(parts):
        part = deepcopy(item)
        pcells = deepcopy(members)
        for cell in pcells:
            cell["start_col_offset_idx"] -= i * mid
            cell["end_col_offset_idx"] -= i * mid
        part["data"].update(num_cols=mid, table_cells=pcells)
        part["parallel_header_top"] = min(v[4] for v in parts)
        part["prov"][0]["bbox"] = local_box([left, top - 1, right, ends[-1]], page)
        result.append(part)
    return result
