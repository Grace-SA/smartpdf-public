"""Corroborate regional cell boundaries using marked PDF content and the local layout."""

from collections import defaultdict


def descendants(nodes):
    pending = list(reversed(nodes))
    count = 0
    while pending:
        node = pending.pop()
        count += 1
        if count > 20000:
            raise ValueError("Tagged structure exceeds the inspection limit")
        yield node
        pending.extend(reversed(node.get("children", [])))


def assignments(table, proposal, page):
    left, top, right, bottom = proposal["bbox"]
    glyphs = defaultdict(list)
    for char in page.chars:
        if char.get("mcid") is not None and char["text"].strip():
            glyphs[char["mcid"]].append(char)
    marked_rows = []
    for row in descendants(table.get("children", [])):
        if row["type"] == "Table":
            raise ValueError("Nested tagged tables")
        if row["type"] != "TR":
            continue
        cells = row.get("children", [])
        if not cells or any(c["type"] not in ("TH", "TD") for c in cells):
            raise ValueError("Invalid tagged row")
        flags = set()
        for node in descendants(cells):
            for mcid in node.get("mcids", []):
                for char in glyphs[mcid]:
                    x = (char["x0"] + char["x1"]) / 2
                    y = (char["top"] + char["bottom"]) / 2
                    flags.add(left - 1 <= x <= right + 1 and top - 1 <= y <= bottom + 1)
        if len(flags) > 1 or not flags:
            raise ValueError("Ambiguous printed extent of tagged row")
        marked_rows.append(cells if True in flags else None)
    start = next((i for i, row in enumerate(marked_rows) if row), len(marked_rows))
    selected = [row for row in marked_rows if row]
    nr, nc = len(proposal["heights"]), len(proposal["widths"])
    if (
        len(selected) != nr
        or marked_rows[start : start + nr] != selected
        or not 2 <= nr <= 200
        or not 2 <= nc <= 64
    ):
        raise ValueError("Tagged and local row counts differ")
    owners = {}
    merges = {}
    claimed = set()
    marked_text = {}
    for i, row in enumerate(selected):
        j = 0
        for cell in row:
            while (i, j) in owners:
                j += 1
            attrs = cell.get("attributes", {})
            rs, cs = attrs.get("RowSpan", 1), attrs.get("ColSpan", 1)
            if (
                type(rs) is not int
                or type(cs) is not int
                or not (0 < rs <= nr - i and 0 < cs <= nc - j)
            ):
                raise ValueError("Invalid tagged cell span")
            for r in range(i, i + rs):
                for c in range(j, j + cs):
                    if (r, c) in owners:
                        raise ValueError("Tagged cells overlap")
                    owners[r, c] = (i, j)
            if rs * cs > 1:
                merges[i, j] = (rs, cs)
            ids = [idx for node in descendants([cell]) for idx in node.get("mcids", [])]
            if claimed.intersection(ids) or len(set(ids)) != len(ids):
                raise ValueError("Tagged content belongs to multiple cells")
            claimed.update(ids)
            marked_text[i, j] = "".join(g["text"] for idx in ids for g in glyphs[idx])
            j += cs
    if len(owners) != nr * nc:
        raise ValueError("Incomplete tagged grid")
    return owners, merges, marked_text


def source_candidate(proposal, page, compact):
    if not any(g.get("mcid") is not None for g in page.chars):
        raise ValueError("This region has no tagged content")
    tables = [n for n in descendants(page.structure_tree) if n["type"] == "Table"]
    if len(tables) != 1:
        raise ValueError("Cannot identify a unique tagged table")
    owners, merges, marked = assignments(tables[0], proposal, page)
    rows = [["" for _ in proposal["widths"]] for _ in proposal["heights"]]
    populated = set()
    for c in proposal["cells"]:
        if not c["text"].strip():
            continue
        r, j = owners[c["r"], c["c"]]
        literal = c["text"]
        if (r, j) in populated:
            raise ValueError("Multiple text runs in a single proposed cell")
        tag = compact(marked[r, j])
        if tag and tag not in compact(literal):
            raise ValueError("Tag text contradicts printed layout")
        rows[r][j] = literal
        populated.add((r, j))
    if any(text.strip() and owner not in populated for owner, text in marked.items()):
        raise ValueError("Printed cell missing from layout")
    return rows, merges, owners
