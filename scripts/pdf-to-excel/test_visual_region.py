import os
from contextlib import closing
import pypdfium2 as pdfium
from io import BytesIO
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server/pdf-to-excel"))
from extended_tables import clipped_rotations
from visual_region import (
    tagged_fallback,
    checked_table,
    leader_boundary,
    supported_pair,
)
from quantity_cells import mark_quantities
from conversion_errors import ReviewRequired
from visual_client import RecognitionUnavailable
from convert import convert
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.utils import ImageReader
from PIL import Image
from test_ordinary import draw_page


class VisualRegionTests(unittest.TestCase):
    def test_many_small_overlapping_vertical_words_are_checked_individually(self):
        data = BytesIO()
        canvas = Canvas(data, pagesize=(650, 180))
        for pair in range(30):
            for offset in (0, 2):
                canvas.saveState()
                canvas.translate(20 + 20 * pair + offset, 40 + offset)
                canvas.rotate(90)
                canvas.drawString(0, 0, "Visible")
                canvas.restoreState()
        canvas.save()
        with pdfium.PdfDocument(data.getvalue()) as doc, closing(doc[0]) as page:
            self.assertEqual(clipped_rotations(page), [])

    def test_independent_readings_require_literal_and_location_agreement(self):
        rows = [["Code", "Amount"], ["006", "4.26"]]
        reading = dict(rows=rows, merges=[], uncertain=False)
        glyphs = []
        for i, row in enumerate(rows):
            for j, text in enumerate(row):
                for k, ch in enumerate(text):
                    x = 2 + 40 * j + 2 * k
                    y = 2 + 10 * i
                    glyphs.append(
                        dict(
                            text=ch,
                            x0=x,
                            x1=x + 1,
                            top=y,
                            bottom=y + 7,
                            upright=True,
                            fontname="font",
                            size=7,
                            width=1,
                        )
                    )
        page = SimpleNamespace(chars=glyphs)
        t = dict(bbox=[0, 0, 80, 24], heights=[10, 14])
        result = checked_table([reading, reading], t, page)
        self.assertEqual(result["cells"][-1]["text"], "4.26")
        for last in [["006", "4.62"], ["4.26", "006"]]:
            wrong = dict(reading, rows=[rows[0], last])
            with self.assertRaises(ValueError):
                checked_table([wrong, wrong], t, page)

    def test_tagged_grid_requires_numeric_glyphs_and_visual_confirmation(self):
        values = [["Lot", "Qty"], ["001", "12"]]
        glyphs, tagged_rows, cells = [], [], []
        for i, row in enumerate(values):
            children = []
            for j, text in enumerate(row):
                ident = 2 * i + j
                children.append(dict(type="TD", mcids=[ident]))
                cells.append(dict(r=i, c=j, text=text))
                for k, ch in enumerate(text):
                    x, y = 3 + 40 * j + 2 * k, 3 + 10 * i
                    glyphs.append(
                        dict(
                            text=ch,
                            mcid=ident,
                            x0=x,
                            x1=x + 1,
                            top=y,
                            bottom=y + 6,
                            upright=True,
                            fontname="Test",
                            size=6,
                            width=1,
                        )
                    )
            tagged_rows.append(dict(type="TR", children=children))
        page = SimpleNamespace(
            chars=glyphs, structure_tree=[dict(type="Table", children=tagged_rows)]
        )
        proposal = dict(
            bbox=[0, 0, 80, 24], heights=[10, 14], widths=[40, 40], cells=cells
        )
        good = dict(uncertain=False, rows=values, merges=[])
        spacer = dict(good, rows=[values[0], ["", ""], values[1]])
        result = tagged_fallback([spacer, good], proposal, page, None)
        self.assertEqual(
            [c["text"] for c in result["cells"]], ["Lot", "Qty", "001", "12"]
        )
        typo = dict(good, rows=[values[0], ["001", "21"]])
        with patch("visual_client.examine_grid") as crops:
            with self.assertRaisesRegex(ValueError, "could not be confirmed"):
                tagged_fallback([typo, good], proposal, page, None)
            self.assertEqual(len(crops.call_args.args[1]["cells"]), 1)
        cells[-1]["text"] = "21"
        with self.assertRaisesRegex(ValueError, "contradicts"):
            tagged_fallback([typo, typo], proposal, page, None)

    def test_empty_rows_require_independent_layout_evidence(self):
        a = dict(rows=[["A", "B"], ["1", "2"]], uncertain=False, merges=[])
        b = dict(a, rows=[a["rows"][0], ["", ""], a["rows"][1]])
        self.assertEqual(supported_pair([a, b], 2)[0], a["rows"])
        with self.assertRaises(ValueError):
            supported_pair([a, b], 3)

    def test_encoded_leading_space_is_measured_in_the_source_font(self):
        prev = dict(x1=12, bottom=20)
        for gap, expected in [(0.1, "A. . ."), (3.9, "A . . .")]:
            dot = dict(
                text=" .",
                upright=True,
                fontname="font",
                size=10,
                x0=12 + gap,
                bottom=20,
            )
            self.assertEqual(
                leader_boundary(
                    "A . . .",
                    [("A", 0, 0, prev), (".", 0, 0, dot)],
                    {("font", 10): [4]},
                ),
                expected,
            )

    def test_only_clear_quantities_in_confirmed_columns_become_numeric(self):
        values = [
            "Amount",
            "2.50",
            "0.01",
            "001",
            "00000000000000009",
            "1234567890123456",
            "1.234",
            "03/04/26",
            "=1+2",
            "-0",
        ]
        cells = [dict(r=i, c=0, rs=1, cs=1, text=v) for i, v in enumerate(values)]
        mark_quantities([dict(method="ordinary", cells=cells)])
        self.assertEqual(
            [c.get("excelNumber") for c in cells], [None, 2.5, 0.01, *([None] * 7)]
        )

    def test_credit_message_survives_no_download_and_native_fallback(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(
            os.environ,
            PDF_EXCEL_RELEASE_PROFILE="extended",
            PDF_EXCEL_AI_SOCKET="/unused",
        ):
            msg = "The AI allowance or provider credit is unavailable. Local conversion is still available."
            for native in (False, True):
                src = Path(temp) / f"{native}.pdf"
                dest = src.with_suffix(".xlsx")
                c = Canvas(str(src), pagesize=(300, 120))
                if native:
                    draw_page(c)
                c.drawImage(
                    ImageReader(Image.new("RGB", (15, 15), "navy")), 10, 100, 6, 6
                )
                c.save()
                with patch(
                    "visual_client.read_scan", side_effect=RecognitionUnavailable(msg)
                ), patch(
                    "visual_client.examine_grid",
                    side_effect=RecognitionUnavailable(msg),
                ):
                    if native:
                        result = convert(src, dest, dict(cloudRecognition=True))
                        self.assertTrue(result["reviewRequired"])
                        self.assertIn(msg, result["warnings"])
                    else:
                        with self.assertRaisesRegex(ReviewRequired, "AI allowance"):
                            convert(src, dest, dict(cloudRecognition=True))
