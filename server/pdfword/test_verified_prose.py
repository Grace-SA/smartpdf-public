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

    def test_numbered_heading_retains_its_measured_tab_and_digits(self):
        with self.document() as (canvas, pdf, dest):
            canvas.setFont("Helvetica", 12)
            canvas.drawString(32, 210, "2.")
            canvas.drawString(72, 210, "Accounts 00041")
            canvas.save()
            convert(pdf, dest)
            paragraph = Document(dest).paragraphs[0]
            self.assertEqual(paragraph.text, "2.\tAccounts 00041")
            self.assertAlmostEqual(paragraph.paragraph_format.tab_stops[0].position.pt, 72)

    def test_printed_tracking_spaces_and_tight_baseline_advance(self):
        with self.document() as (canvas, pdf, dest):
            lines = canvas.beginText(28, 220)
            lines.setFont("Helvetica", 12)
            lines.setLeading(13)
            lines.setCharSpace(-0.2)
            lines.textLine("Packing reference  000129")
            lines.textLine("Item reference  000247")
            canvas.drawText(lines)
            canvas.save()
            convert(pdf, dest)
            paragraphs = Document(dest).paragraphs
            self.assertEqual(
                [p.text for p in paragraphs],
                ["Packing reference  000129", "Item reference  000247"],
            )
            self.assertEqual(paragraphs[1].paragraph_format.line_spacing.pt, 13)
            for paragraph in paragraphs:
                self.assertEqual(
                    paragraph._p.xpath(".//w:spacing[@w:val]")[0].get(qn("w:val")),
                    "-4",
                )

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
