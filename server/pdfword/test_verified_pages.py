from pathlib import Path
import os
import tempfile
import unittest
from unittest.mock import patch
from docx import Document
from docx.oxml.ns import qn
from reportlab.pdfgen.canvas import Canvas
from model import Rejected
from worker import convert


class VerifiedPagesTests(unittest.TestCase):
    def make_document(self, path, extra_text=False, artwork=False):
        canvas = Canvas(str(path), pagesize=(300, 260), invariant=1)
        canvas.drawString(28, 218, "Reference 0007002")
        canvas.showPage()
        for x in (25, 142, 263):
            canvas.line(x, 98, x, 186)
        for y in (98, 142, 186):
            canvas.line(25, y, 263, y)
        for y, row in [(164, ("Record", "Units")), (120, ("000872", "-12.40"))]:
            for x, text in zip((31, 148), row):
                canvas.drawString(x, y, text)
        if extra_text:
            canvas.drawString(30, 219, "A visible note must be retained")
        if artwork:
            canvas.circle(45, 225, 12, stroke=1)
        canvas.save()

    def test_prose_and_real_editable_grid_retain_order_and_values(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.dict(os.environ, PDFWORD_NATIVE_ENGINE="verified-prose"),
        ):
            pdf = Path(folder) / "input.pdf"
            dest = pdf.with_suffix(".docx")
            self.make_document(pdf)
            report = convert(pdf, dest)
            doc = Document(dest)
            self.assertEqual(
                (report["pages"], report["tables"], report["images"]), (2, 1, 0)
            )
            self.assertEqual(doc.paragraphs[0].text, "Reference 0007002")
            self.assertEqual(
                [[c.text for c in row.cells] for row in doc.tables[0].rows],
                [["Record", "Units"], ["000872", "-12.40"]],
            )
            self.assertEqual(
                [n.get(qn("w:name")) for n in doc.element.xpath(".//w:bookmarkStart")],
                ["smartpdf_page_1", "smartpdf_page_2"],
            )

    def test_printed_heading_is_editable_above_its_table(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.dict(os.environ, PDFWORD_NATIVE_ENGINE="verified-prose"),
        ):
            pdf = Path(folder) / "input.pdf"
            self.make_document(pdf, extra_text=True)
            dest = pdf.with_suffix(".docx")
            convert(pdf, dest)
            self.assertIn(
                "A visible note must be retained",
                [p.text for p in Document(dest).paragraphs],
            )

    def test_unhandled_content_does_not_yield_partial_earlier_pages(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.dict(os.environ, PDFWORD_NATIVE_ENGINE="verified-prose"),
        ):
            pdf = Path(folder) / "input.pdf"
            dest = pdf.with_suffix(".docx")
            self.make_document(pdf, artwork=True)
            with self.assertRaises(Rejected):
                convert(pdf, dest)
            self.assertFalse(dest.exists())
