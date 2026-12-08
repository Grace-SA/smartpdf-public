"""Keep useful source tables available as explicitly labelled review workbooks."""

from contextlib import closing
from bisect import bisect_right
from collections import defaultdict
from itertools import accumulate
import os
from pathlib import Path
import math

import pdfplumber
import pypdfium2 as pdfium
from openpyxl import load_workbook
from openpyxl.styles import Font
from ordinary_tables import Unverified, selected_tables, visible_print, OutsideScope


def permitted_text(page, native, reference):
    if (
        page.annots
        or reference.get("/Annots")
        or not page.chars
        or native.get_rotation()
    ):
        return False
    try:
        visible_print(native, detached_images=True)
        return True
    except ValueError:
        return False


def vertical_reading(page, item):
    """Read rotated native glyphs in the direction printed inside each cell."""
    xs = list(accumulate(item["widths"], initial=item["bbox"][0]))
    ys = list(accumulate(item["heights"], initial=item["bbox"][1]))
    owners = {}
    for k, cell in enumerate(item["cells"]):
        for row in range(cell["r"], cell["r"] + cell["rs"]):
            for col in range(cell["c"], cell["c"] + cell["cs"]):
                owners[row, col] = k
    groups = defaultdict(lambda: defaultdict(list))
    upright = set()
    for glyph in page.chars:
        x = (glyph["x0"] + glyph["x1"]) / 2
        y = (glyph["top"] + glyph["bottom"]) / 2
        k = owners.get((bisect_right(ys, y) - 1, bisect_right(xs, x) - 1))
        if k is None:
            continue
        a, b, c, d, baseline, origin = glyph["matrix"]
        if abs(b) < 0.01 or abs(a) > 0.01:
            if glyph["text"].strip():
                upright.add(k)
        else:
            direction = 1 if b > 0 else -1
            groups[k][(direction, round(baseline, 1))].append(
                (direction * origin, glyph["text"])
            )
    for k, lines in groups.items():
        cell = item["cells"][k]
        if k not in upright and len({direction for direction, _ in lines}) == 1:
            cell["text"] = "\n".join(
                "".join(c for _, c in sorted(chars, key=lambda v: v[0])).strip()
                for _, chars in sorted(lines.items())
            )
        cell["review"] = (
            "Rotated text. Compare the complete label and adjacent cell boundaries with the source."
        )


def review_workbook(source, output, selected, reader, layout, consent):
    from convert import (
        MAX_CELLS,
        ReviewRequired,
        ConversionError,
        table_from_pdf,
        write_workbook,
        native_tables,
    )
    from visual_client import examine_grid, read_scan, RecognitionUnavailable

    tables = []
    notes = []
    skipped = []
    spent_cells = 0
    cloud_used = False
    cloud_attempted = False
    cloud_available = consent
    with pdfplumber.open(source) as doc, pdfium.PdfDocument(source) as printed:
        for index in selected:
            number = index + 1
            disputed = False
            try:
                ordinary = selected_tables(
                    source, [index], MAX_CELLS - spent_cells, reader
                )
            except Unverified:
                ordinary = []
                disputed = True
            except OutsideScope:
                ordinary = []
            if ordinary:
                tables.extend(ordinary)
                spent_cells += sum(
                    len(t["widths"]) * len(t["heights"]) for t in ordinary
                )
                continue
            pg = doc.pages[index]
            try:
                with closing(printed[index]) as native:
                    w, h = native.get_size()
                    if w <= 0 or h <= 0 or w * h > 2_500_000 or len(pg.chars) > 60000:
                        raise ValueError("Page exceeds extended recognition limits.")
                    has_text = not disputed and permitted_text(
                        pg, native, reader.pages[index]
                    )
                    can_align = not native.get_rotation() and all(
                        abs(a - b) < 0.05
                        for a, b in zip(native.get_bbox(), (0, 0, pg.width, pg.height))
                    )
                    grids = pg.find_tables() if can_align else []
                    found = []
                    for grid in grids:
                        try:
                            item = table_from_pdf(grid, True, include_single_row=True)
                        except ConversionError:
                            notes.append(
                                f"Page {number} contains a grid whose cells overlap. Check the original for omitted content."
                            )
                            continue
                        if not item or not item["closedGrid"]:
                            continue
                        if has_text:
                            vertical_reading(pg, item)
                        if not has_text:
                            for cell in item["cells"]:
                                cell["text"] = ""
                        if cloud_available:
                            try:
                                cloud_attempted = True
                                cloud_used |= examine_grid(native, item, has_text)
                            except RecognitionUnavailable:
                                cloud_available = False
                                notes.append(
                                    "Cloud recognition stopped. The remaining visible native tables are marked for review."
                                )
                        if any(c["text"].strip() for c in item["cells"]):
                            found.append(item)
                    if not found and cloud_available:
                        try:
                            cloud_attempted = True
                            item = read_scan(native)
                            cloud_used = True
                            if item:
                                found.append(item)
                        except RecognitionUnavailable:
                            cloud_available = False
                            notes.append("Cloud recognition is currently unavailable.")
                    if not found and has_text and not grids:
                        try:
                            found = native_tables(pg)
                        except ConversionError:
                            found = []
                    if not found:
                        skipped.append(number)
                    for n, item in enumerate(found, 1):
                        spent_cells += len(item["heights"]) * len(item["widths"])
                        if spent_cells > MAX_CELLS:
                            raise ReviewRequired(
                                "Choose fewer pages. The selected tables exceed the workbook limit."
                            )
                        item.update(page=number, index=n)
                        tables.append(item)
            finally:
                pg.close()
    if not tables:
        raise ReviewRequired(
            "No readable table could be reconstructed. Try a clearer copy or select pages containing a table."
        )
    warning = "Review copy. Check extracted values, vertical headers and merged cells against the original PDF."
    if skipped:
        notes.append(
            "No table could be reconstructed on selected pages "
            + ", ".join(map(str, skipped))
            + "."
        )
    notes = list(dict.fromkeys([warning, *notes]))
    preview = write_workbook(tables, output, layout)
    book = load_workbook(output)
    try:
        for sheet in book:
            sheet.title = "Review " + sheet.title[:24]
        for row in preview:
            row["sheet"] = "Review " + row["sheet"][:24]
        sheet = book.create_sheet("Review notes", 0)
        sheet.column_dimensions["A"].width = 105
        for note in notes:
            sheet.append([note])
        sheet["A1"].font = Font(bold=True, color="9B4100")
        dest = Path(output).with_suffix(".review.xlsx")
        book.save(dest)
        os.replace(dest, output)
    finally:
        book.close()
    return dict(
        pages=len(selected),
        tables=len(tables),
        forms=0,
        sheets=len(book.sheetnames),
        preview=preview,
        warnings=notes,
        missingPages=skipped,
        ocrPages=[],
        reviewRequired=True,
        cloudUsed=cloud_used,
        cloudAttempted=cloud_attempted,
    )
