"""A two-tier header must have physical and textual evidence for its outside span."""

from io import BytesIO
from pathlib import Path
import sys
import unittest

import pdfplumber
from reportlab.pdfgen.canvas import Canvas

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server/pdf-to-excel"))
from layout_native_rowspans import recover_band_headers
from layout_tables import local_box


class BandHeaders(unittest.TestCase):
    def run_fixture(self, guard=None):
        buf = BytesIO()
        canvas = Canvas(buf, pagesize=(250, 200))
        for start, end in ((10, 60), (60, 140), (140, 220)):
            canvas.rect(start, 178, end - start, 1, fill=1, stroke=0)
        for start, end in ((10, 60), (60, 100), (100, 140), (140, 180), (180, 220)):
            canvas.rect(start, 150, end - start, 1, fill=1, stroke=0)
        if guard == "divider":
            canvas.line(10, 165, 60, 165)
        canvas.setFont("Helvetica", 10)
        tokens = [
            (0, 0, 1, "All", 35, 168),
            (0, 1, 2, "First", 100, 168),
            (0, 3, 2, "Second", 180, 168),
            (1, 1, 1, "North", 80, 154),
            (1, 2, 1, "East", 120, 154),
            (1, 3, 1, "West", 160, 154),
            (1, 4, 1, "South", 200, 154),
        ]
        if guard != "single":
            tokens.append(
                (1, 0, 1, "groups" if guard != "independent" else "Units", 35, 154)
            )
        for _, _, _, text, x, y in tokens:
            canvas.drawCentredString(x, y, text)
        if guard == "extra":
            canvas.drawString(11, 160, "*")
        canvas.save()
        with pdfplumber.open(BytesIO(buf.getvalue())) as doc:
            page = doc.pages[0]
            words = {w["text"]: w for w in page.extract_words()}
            cells = []
            for row, col, span, text, _, _ in tokens:
                w = words[text]
                cells.append(
                    dict(
                        start_row_offset_idx=row,
                        end_row_offset_idx=row + 1,
                        start_col_offset_idx=col,
                        end_col_offset_idx=col + span,
                        row_span=1,
                        col_span=span,
                        text=text,
                        bbox=local_box([w["x0"], w["top"], w["x1"], w["bottom"]], page),
                        column_header=True,
                    )
                )
            item = dict(data=dict(num_cols=5, table_cells=cells))
            result = recover_band_headers(item, page)
            self.assertTrue(all(c["row_span"] == 1 for c in cells))
            return [
                (c["row_span"], c["text"])
                for c in result["data"]["table_cells"]
                if c["start_col_offset_idx"] == 0
            ]

    def test_physically_confirmed_wrap_and_standalone_stub(self):
        self.assertEqual(self.run_fixture(), [(2, "All\ngroups")])
        self.assertEqual(self.run_fixture("single"), [(2, "All")])

    def test_guarded_inputs_remain_separate(self):
        for guard in ("divider", "independent", "extra"):
            with self.subTest(guard=guard):
                self.assertTrue(all(rs == 1 for rs, _ in self.run_fixture(guard)))
