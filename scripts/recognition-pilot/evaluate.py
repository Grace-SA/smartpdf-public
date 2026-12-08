"""Score synthetic pages independently, then export only verified page objects."""

import argparse
import json
import os

from docx import Document
from openpyxl import Workbook, load_workbook
from openpyxl.utils import get_column_letter
from pptx import Presentation
from pptx.util import Inches

from local_scan import corroborate_numbers, recognize
from provider import PROTOCOL, RATES, STATE, ledger, project_key, run_trial
from specimens import CASES, SIZE, make_case
from slide_table import add_table

FIELDS = ("kind", "text", "row", "col", "rowspan", "colspan")


def score(value, gold):
    if not isinstance(value, dict) or value.get("uncertain") is not False:
        return False
    items = value.get("objects")
    if not isinstance(items, list) or len(items) != len(gold):
        return False
    for answer, truth in zip(items, gold):
        if not isinstance(answer, dict) or answer.keys() != truth.keys():
            return False
        if any(
            type(answer[k]) is not type(truth[k]) or answer[k] != truth[k]
            for k in FIELDS
        ):
            return False
        box = answer["box"]
        if (
            not isinstance(box, list)
            or len(box) != 4
            or any(type(v) is not int for v in box)
        ):
            return False
        x, y, right, bottom = box
        if not (0 <= x < right <= SIZE[0] and 0 <= y < bottom <= SIZE[1]):
            return False
        if max(abs(a - b) for a, b in zip(box, truth["box"])) > 8:
            return False
    return True


def export(value, gold, folder, image):
    if not score(value, gold):
        raise ValueError("Independent content or layout mismatch")
    return write_office(value["objects"], folder, image)


def write_office(items, folder, image):
    """Serialize already verified objects and reopen the files to check their values."""
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    lines = [item for item in items if item["kind"] == "line"]
    cells = [item for item in items if item["kind"] == "cell"]
    word = Document()
    book = Workbook()
    sheet = book.active
    deck = Presentation()
    deck.slide_width, deck.slide_height = Inches(12), Inches(8)
    slide = deck.slides.add_slide(deck.slide_layouts[6])

    def add_textbox(item):
        x, y, right, bottom = item["box"]
        shape = slide.shapes.add_textbox(
            *(Inches(n / 64) for n in (x, y, right - x, bottom - y))
        )
        shape.text = item["text"]

    for i, item in enumerate(lines, 1):
        add_textbox(item)
        word.add_paragraph(item["text"])
        sheet.cell(i, 1, item["text"]).data_type = "s"
    slide_table = None
    if cells:
        num_rows = max(c["row"] + c["rowspan"] for c in cells)
        num_cols = max(c["col"] + c["colspan"] for c in cells)
        slide_table = add_table(slide, image, cells, num_rows, num_cols)
        table = word.add_table(rows=num_rows, cols=num_cols)
        for c in cells:
            row, col = c["row"], c["col"]
            cell = table.cell(row, col)
            r2, c2 = row + c["rowspan"] - 1, col + c["colspan"] - 1
            offset = len(lines) + 1
            if (r2, c2) != (row, col):
                cell = cell.merge(table.cell(r2, c2))
                sheet.merge_cells(
                    start_row=offset + row,
                    start_column=col + 1,
                    end_row=offset + r2,
                    end_column=c2 + 1,
                )
            cell.text = c["text"]
            sheet.cell(offset + row, col + 1, c["text"]).data_type = "s"
    text_items = lines if slide_table is not None else items
    if slide_table is None:
        for item in cells:
            add_textbox(item)
    word.save(folder / "page.docx")
    book.save(folder / "page.xlsx")
    deck.save(folder / "page.pptx")
    saved_word = Document(folder / "page.docx")
    saved_sheet = load_workbook(folder / "page.xlsx").active
    saved_slide = Presentation(folder / "page.pptx").slides[0]
    if [p.text for p in saved_word.paragraphs] != [c["text"] for c in lines]:
        raise ValueError("Saved Word prose mismatch")
    for item in cells:
        row, col = item["row"], item["col"]
        if saved_word.tables[0].cell(row, col).text != item["text"]:
            raise ValueError("Saved Word table mismatch")
        coord = get_column_letter(col + 1) + str(len(lines) + 1 + row)
        if (
            saved_sheet[coord].value != item["text"]
            or saved_sheet[coord].data_type != "s"
        ):
            raise ValueError("Saved Excel literal mismatch")
    if slide_table is not None:
        recovered = next(s.table for s in saved_slide.shapes if s.has_table)
        for item in cells:
            anchor = recovered.cell(item["row"], item["col"])
            if (anchor.text, anchor.span_height, anchor.span_width) != (
                item["text"],
                item["rowspan"],
                item["colspan"],
            ):
                raise ValueError("Saved slide table cell or merge mismatch")
    if [shape.text for shape in saved_slide.shapes if shape.has_text_frame] != [
        c["text"] for c in text_items
    ]:
        raise ValueError("Saved PowerPoint objects mismatch")
    return {
        "slide_native_table": slide_table is not None,
        "slide_textboxes": len(text_items),
    }


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--model", choices=tuple(RATES))
    cli.add_argument("--case", choices=CASES, default="scan")
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument("--live-synthetic", action="store_true")
    mode.add_argument(
        "--rescore", action="store_true", help="Check a saved synthetic answer offline"
    )
    cli.add_argument("--local", action="store_true", help="Measure local OCR")
    cli.add_argument(
        "--compare-all",
        action="store_true",
        help="Also measure cloud on a synthetic case accepted locally",
    )
    args = cli.parse_args()
    os.umask(0o077)
    image, gold = make_case(args.case)
    local = None
    if args.live_synthetic or args.local:
        local, reason = recognize(image)
    if args.rescore:
        if not args.model:
            cli.error("Select the measured model")
        measured = STATE / PROTOCOL / args.model / args.case
        info = json.loads((measured / "metrics.json").read_text())
        saved = measured / "objects.json"
        value = json.loads(saved.read_text()) if saved.exists() else None
        label = PROTOCOL + "-verified/" + args.model
    elif args.live_synthetic and (local is None or args.compare_all):
        if not args.model:
            cli.error("Select a model for the live trial")
        key = project_key()
        db = ledger(STATE)
        try:
            value, info = run_trial(args.model, args.case, db, key)
        finally:
            db.close()
        info["local_outcome"] = reason
        info["local_gold_match"] = score(local, gold)
        label = PROTOCOL + "/" + args.model
    elif args.live_synthetic or args.local:
        value = local
        info = {"provider": "local", "api_calls": 0, "local_outcome": reason}
        label = "local"
    else:
        value = {"objects": gold, "uncertain": False}
        info = {"provider": "offline-oracle", "api_calls": 0}
        label = "offline"
    gold_match = score(value, gold)
    info["strict_reference_match"] = gold_match
    if label == "offline":
        passed = gold_match
    else:
        corroborated = (
            corroborate_numbers(image, value["objects"]) if gold_match else None
        )
        info["pixel_numeric_match"] = corroborated
        passed = gold_match and corroborated
    destination = STATE / label / args.case
    destination.mkdir(mode=0o700, parents=True, exist_ok=True)
    if value is not None:
        (destination / "objects.json").write_text(json.dumps(value, ensure_ascii=False))
    if passed:
        info.update(export(value, gold, destination, image))
    info.update(fixture=args.case, passed=passed)
    (destination / "metrics.json").write_text(json.dumps(info, indent=2))
    print(json.dumps(info))


if __name__ == "__main__":
    main()
