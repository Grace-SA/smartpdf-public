"""Regression checks for local review files, consent and concurrent spending limits."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from PIL import Image
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas
from openpyxl import load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server/pdf-to-excel"))
from convert import convert, ConversionError
from recognition_broker import UNIT, open_ledger, reserve, Unavailable
from test_ordinary import draw_page


class ExtendedReleaseTest(unittest.TestCase):
    def test_offline_tables_on_page_with_separate_image(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(
            os.environ, PDF_EXCEL_RELEASE_PROFILE="extended"
        ):
            pdf = Path(folder) / "native.pdf"
            xlsx = pdf.with_suffix(".xlsx")
            c = Canvas(str(pdf), pagesize=(300, 120))
            draw_page(c)
            c.drawImage(ImageReader(Image.new("RGB", (3, 3), "navy")), 10, 100, 6, 6)
            c.save()
            with patch(
                "visual_client.read_image", side_effect=AssertionError("No consent")
            ):
                result = convert(pdf, xlsx, {"ocr": False})
            self.assertTrue(result["reviewRequired"])
            self.assertFalse(result["cloudUsed"])
            with closing(load_workbook(xlsx)) as b:
                self.assertEqual(b.sheetnames[0], "Review notes")
                self.assertEqual(b.worksheets[1]["A2"].value, "000000000123456789")
                self.assertEqual(b.worksheets[1]["B2"].data_type, "s")
            with self.assertRaises(ConversionError):
                convert(pdf, xlsx, {"cloudRecognition": "yes"})

    def test_simultaneous_reservations_and_blocked_provider(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(
            os.environ, SMARTPDF_CREDIT_CUTOFF="2099-01-01T00:00:00+00:00"
        ):
            path = Path(folder) / "charges"
            with closing(open_ledger(path)) as db, db:
                db.execute(
                    "INSERT INTO requests VALUES(?,?,?,?,?)",
                    ("old", "earlier", "test", 159 * UNIT, "reported"),
                )

            def attempt(_):
                with closing(open_ledger(path)) as db:
                    try:
                        return bool(reserve(db, "gpt-6.2-astra", "current", 160 * UNIT))
                    except Unavailable:
                        return False

            with ThreadPoolExecutor(2) as pool:
                self.assertEqual(sum(pool.map(attempt, range(2))), 1)
            with closing(open_ledger(path)) as db, db:
                db.execute("UPDATE requests SET state='blocked' WHERE id='old'")
            self.assertFalse(attempt(None))
