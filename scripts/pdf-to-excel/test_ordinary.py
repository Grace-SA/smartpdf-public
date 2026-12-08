"""Regression tests for the separately enabled, local-only ordinary table profile."""

from contextlib import closing
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from openpyxl import load_workbook
from reportlab.pdfgen.canvas import Canvas

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server/pdf-to-excel"))
from convert import convert, ReviewRequired


def draw_page(canvas):
    for x in (20, 150, 280):
        canvas.line(x, 20, x, 80)
    for y in (20, 50, 80):
        canvas.line(20, y, 280, y)
    for x, y, value in [
        (25, 60, "Printed ID"),
        (155, 60, "Note"),
        (25, 30, "000000000123456789"),
        (155, 30, "=A1+1"),
    ]:
        canvas.drawString(x, y, value)


class OrdinaryReleaseTests(unittest.TestCase):
    def setUp(self):
        td = TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.pdf = Path(td.name) / "input.pdf"
        self.xlsx = Path(td.name) / "output.xlsx"
        env = patch.dict(os.environ, PDF_EXCEL_RELEASE_PROFILE="ordinary")
        env.start()
        self.addCleanup(env.stop)

    def test_text_values_remain_editable_literals(self):
        c = Canvas(str(self.pdf), pagesize=(300, 100))
        draw_page(c)
        c.save()
        result = convert(self.pdf, self.xlsx, {})
        self.assertEqual(result["missingPages"], [])
        with closing(load_workbook(self.xlsx)) as book:
            self.assertEqual(book.active["A2"].value, "000000000123456789")
            self.assertEqual(book.active["B2"].value, "=A1+1")
            self.assertEqual(book.active["B2"].data_type, "s")

    def test_partially_hidden_digit_is_not_returned(self):
        c = Canvas(str(self.pdf), pagesize=(300, 100))
        draw_page(c)
        c.setFillColorRGB(1, 1, 1)
        c.rect(25, 29, 15, 12, fill=1, stroke=0)
        c.save()
        with self.assertRaises(ReviewRequired):
            convert(self.pdf, self.xlsx, {})
        self.assertFalse(self.xlsx.exists())

    def test_incorrect_unicode_map_with_identical_visible_digits_requires_review(self):
        from pypdf import PdfWriter
        from pypdf.generic import DecodedStreamObject, NameObject

        c = Canvas(str(self.pdf), pagesize=(300, 100))
        draw_page(c)
        c.save()
        writer = PdfWriter(clone_from=str(self.pdf))
        font = next(iter(writer.pages[0]["/Resources"]["/Font"].values())).get_object()
        mapping = DecodedStreamObject()
        mapping.set_data(
            b"/CIDInit /ProcSet findresource begin 12 dict begin begincmap "
            b"/CMapType 2 def 1 begincodespacerange <00> <ff> endcodespacerange "
            b"3 beginbfrange <00> <30> <0000> <31> <31> <0037> "
            b"<32> <ff> <0032> endbfrange endcmap end end"
        )
        font[NameObject("/ToUnicode")] = writer._add_object(mapping)
        altered = self.pdf.with_name("disputed.pdf")
        writer.write(altered)
        with self.assertRaises(ReviewRequired):
            convert(altered, self.xlsx, {})
        self.assertFalse(self.xlsx.exists())

    def test_selection_is_atomic_and_page_range_is_respected(self):
        c = Canvas(str(self.pdf), pagesize=(300, 100))
        draw_page(c)
        c.showPage()
        c.drawString(20, 70, "Separate narrative")
        c.save()
        with self.assertRaises(ReviewRequired):
            convert(self.pdf, self.xlsx, {})
        self.assertFalse(self.xlsx.exists())
        self.assertEqual(convert(self.pdf, self.xlsx, {"pages": "1"})["tables"], 1)
