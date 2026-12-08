"""Side-by-side tables can share the same labels while their physical rows differ."""

from copy import deepcopy
from io import BytesIO
from pathlib import Path
import sys
import unittest

import pdfplumber
from reportlab.pdfgen.canvas import Canvas

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server/pdf-to-excel"))
from layout_tables import local_box, source_cell_text
from layout_partition import split_parallel_headers


class ParallelHeaders(unittest.TestCase):
    def fixture(self, kind):
        buf = BytesIO()
        canvas = Canvas(buf, pagesize=(370, 230))
        cells = []
        for side in (0, 1):
            x = 12 + side * 172
            ends = (
                [38, 59, 86, 122]
                if side == 0 or kind == "shared"
                else [38, 72, 99, 150]
            )
            for j, end in enumerate(ends):
                begin = 18 if j == 0 else ends[j - 1]
                if j == len(ends) - 1:
                    begin = end - 21
                for c, text in enumerate(
                    ("Item", "Value") if j == 0 else (f"item{side}{j}", f"{side}{j}")
                ):
                    canvas.setFont("Helvetica", 9)
                    canvas.drawString(x + 4 + c * 70, 230 - begin - 12, text)
                    cells.append(
                        (
                            j,
                            2 * side + c,
                            text,
                            x + 4 + c * 70,
                            begin + 3,
                            x + 65 + c * 70,
                            begin + 14,
                        )
                    )
                if kind != "missing" or j != 2 or side == 0:
                    canvas.line(x, 230 - end, x + 145, 230 - end)
        canvas.save()
        with pdfplumber.open(BytesIO(buf.getvalue())) as doc:
            page = doc.pages[0]
            data = [
                dict(
                    start_row_offset_idx=j,
                    end_row_offset_idx=j + 1,
                    start_col_offset_idx=c,
                    end_col_offset_idx=c + 1,
                    text=t,
                    row_span=1,
                    col_span=1,
                    column_header=j == 0,
                    bbox=local_box([l, top, r, b], page),
                )
                for j, c, t, l, top, r, b in cells
            ]
            if kind == "different":
                data[8]["text"] = "Other"
            item = dict(
                data=dict(num_rows=4, num_cols=4, table_cells=data),
                prov=[dict(bbox=local_box([10, 15, 332, 152], page))],
            )
            before = deepcopy(item)
            result = split_parallel_headers(item, page)
            self.assertEqual(before, item)
            return result

    def test_source_rules_confirm_two_distinct_tables(self):
        items = self.fixture("split")
        self.assertEqual(len(items), 2)
        self.assertEqual([i["data"]["num_cols"] for i in items], [2, 2])
        self.assertEqual(
            [i["data"]["table_cells"][2]["text"] for i in items], ["item01", "item11"]
        )
        self.assertEqual(
            items[0]["parallel_header_top"], items[1]["parallel_header_top"]
        )

    def test_split_needs_independent_physical_rows_and_same_headers(self):
        for kind in ("shared", "missing", "different"):
            with self.subTest(kind=kind):
                self.assertEqual(len(self.fixture(kind)), 1)

    def test_horizontal_bar_only_when_the_original_cell_contains_the_single_glyph(self):
        from types import SimpleNamespace

        def glyph(text, x):
            return dict(
                text=text,
                top=20,
                bottom=29,
                x0=x,
                x1=x + 8,
                doctop=20,
                upright=True,
                size=9,
            )

        from unittest.mock import patch

        for value, expected in [("―", "―"), ("−", "−"), ("7", "-")]:
            page = SimpleNamespace(height=100, width=100, chars=[glyph(value, 11)])
            with patch("pdfplumber.utils.extract_text", return_value=value):
                self.assertEqual(
                    source_cell_text("-", local_box([9, 18, 23, 32], page), page),
                    expected,
                )
