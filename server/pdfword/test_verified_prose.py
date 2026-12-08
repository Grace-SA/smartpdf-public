"""Opt-in selectable prose, with editable text, native font evidence and source-page markers."""

from contextlib import contextmanager
from os import environ
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from docx import Document
from docx.oxml.ns import qn
from reportlab.pdfgen.canvas import Canvas

from model import Rejected
from worker import convert


class VerifiedProseTests(unittest.TestCase):
    @contextmanager
    def document(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(
            environ, PDFWORD_NATIVE_ENGINE="verified-prose"
        ):
            pdf = Path(folder) / "input.pdf"
            yield Canvas(str(pdf), pagesize=(360, 280)), pdf, pdf.with_suffix(".docx")

    def test_number_literals_emphasis_and_page_markers(self):
        with self.document() as (canvas, pdf, dest):
            for page in range(2):
                canvas.setFont("Helvetica-Bold", 14)
                canvas.drawString(30, 210, f"Stock note {page + 1}")
                canvas.setFont("Helvetica", 11)
                canvas.drawString(30, 178, "Shipment 0000017 at -18.14")
                canvas.showPage()
            canvas.save()
            result = convert(pdf, dest)
            self.assertEqual(result["pages"], 2)
            doc = Document(dest)
            self.assertEqual(
                [p.text for p in doc.paragraphs if p.text],
                [
                    "Stock note 1",
                    "Shipment 0000017 at -18.14",
                    "Stock note 2",
                    "Shipment 0000017 at -18.14",
                ],
            )
            self.assertTrue(doc.paragraphs[0].runs[0].bold)
            self.assertEqual(
                [m.get(qn("w:name")) for m in doc.element.xpath(".//w:bookmarkStart")],
                ["smartpdf_page_1", "smartpdf_page_2"],
            )
            with ZipFile(dest) as archive:
                self.assertFalse(any("thumbnail" in n for n in archive.namelist()))

    def test_separate_columns_require_review_and_leave_no_output(self):
        with self.document() as (canvas, pdf, dest):
            canvas.drawString(30, 250, "Left side")
            canvas.drawString(190, 250, "Right side")
            canvas.save()
            with self.assertRaisesRegex(Rejected, "separate columns"):
                convert(pdf, dest)
            self.assertFalse(dest.exists())

    def test_cancellation_leaves_no_partial_document(self):
        with self.document() as (canvas, pdf, dest):
            canvas.drawString(30, 250, "Return 000712")
            canvas.save()
            cancelled = dest.with_name("cancel")
            cancelled.touch()
            with self.assertRaisesRegex(Rejected, "cancelled"):
                convert(pdf, dest, cancel=cancelled)
            self.assertFalse(dest.exists())
