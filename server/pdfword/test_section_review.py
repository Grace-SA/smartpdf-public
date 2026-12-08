from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import os

from docx import Document
from docx.oxml.ns import qn
from PIL import Image
from pypdf import PdfReader, PdfWriter
from pypdf.generic import NameObject
from reportlab.pdfgen.canvas import Canvas

from model import Rejected
from section_review import review_document, validated, visual_sections, write_page


class SectionReviewTests(TestCase):
    def test_invalid_geometry_and_empty_tables_cannot_count_as_editable(self):
        size = (220, 320)
        for box in ([-1, 20, 40, 50], [10, 30, 5, 90], [10, 30, 40, 1200]):
            self.assertEqual(
                validated(
                    dict(blocks=[dict(kind="prose", text="71.20", rows=[], box=box)]),
                    size,
                ),
                [],
            )
        self.assertEqual(
            validated(
                dict(
                    blocks=[
                        dict(
                            kind="table", text="", rows=[["", ""]], box=[10, 20, 50, 90]
                        )
                    ]
                ),
                size,
            ),
            [],
        )
        self.assertEqual(
            validated(
                dict(
                    blocks=[
                        dict(kind="heading", text="", rows=[], box=[10, 20, 50, 90])
                    ]
                ),
                size,
            ),
            [],
        )
        with self.assertRaises(Rejected):
            write_page(
                Document(),
                0,
                [dict(kind="figure", review=True, box=(1, 1, 10, 10))],
                Image.new("RGB", size),
                size,
            )

    def test_local_pages_keep_actual_characters_and_printed_rules_without_provider(
        self,
    ):
        with TemporaryDirectory() as td:
            src, out = Path(td) / "in.pdf", Path(td) / "out.docx"
            canvas = Canvas(str(src), pagesize=(300, 320))
            for line in ["Ticket 001407", "Decimal 3.20"]:
                canvas.line(40, 230, 225, 230)
                canvas.drawString(40, 200, line)
                canvas.showPage()
            canvas.save()
            with patch(
                "visual_client.read_image",
                side_effect=AssertionError("unexpected external read"),
            ):
                result = review_document(src, out, None)
            self.assertEqual((result["images"], result["pages"]), (2, 2))
            doc = Document(out)
            self.assertEqual(len(doc.inline_shapes), 0)
            self.assertEqual(len(doc.element.xpath(".//wp:anchor")), 2)
            self.assertEqual(len(doc.sections), 2)
            self.assertNotIn(
                "Printed reference", " ".join(p.text for p in doc.paragraphs)
            )
            lines = [p.text for p in doc.paragraphs]
            self.assertIn("Ticket 001407", lines)
            self.assertIn("Decimal 3.20", lines)
            self.assertEqual(
                [n.get(qn("w:name")) for n in doc.element.xpath(".//w:bookmarkStart")],
                ["smartpdf_page_1", "smartpdf_page_2"],
            )

    def test_rectangular_occlusion_cannot_reveal_hidden_text(self):
        with TemporaryDirectory() as td:
            src, out = Path(td) / "in.pdf", Path(td) / "out.docx"
            canvas = Canvas(str(src), pagesize=(300, 320))
            canvas.drawString(40, 200, "Covered number 001040")
            canvas.rect(35, 195, 185, 22, fill=True)
            canvas.save()
            with self.assertRaises(Rejected):
                review_document(src, out, None)
            self.assertFalse(out.exists())

    def test_link_action_is_rejected_before_cloud_read(self):
        with TemporaryDirectory() as td:
            path = Path(td)
            c = Canvas(str(path / "original.pdf"), pagesize=(300, 320))
            c.drawString(30, 200, "See footnote")
            c.linkURL("https://example.org", (30, 190, 100, 207))
            c.save()
            w = PdfWriter(clone_from=path / "original.pdf")
            w.pages[0]["/Annots"][0].get_object()["/A"][NameObject("/S")] = NameObject(
                "/Launch"
            )
            w.write(path / "interactive.pdf")
            with (
                patch(
                    "visual_client.read_image",
                    side_effect=AssertionError("unexpected read"),
                ),
                self.assertRaises(Rejected),
            ):
                review_document(
                    path / "interactive.pdf", path / "out.docx", None, cloud=True
                )

    def test_unconfirmed_text_is_located_on_the_reference(self):
        import pdfplumber

        with TemporaryDirectory() as td:
            src = Path(td) / "test.pdf"
            c = Canvas(str(src), pagesize=(300, 320))
            c.drawString(30, 200, "Ticket 0042")
            c.save()
            invent = dict(
                kind="prose",
                text="A completely different statement",
                rows=[],
                box=[80, 320, 550, 450],
            )
            with (
                pdfplumber.open(src) as pdf,
                patch.dict(os.environ, PDFWORD_AI_SOCKET="test"),
                patch(
                    "visual_client.read_image",
                    return_value=[None, dict(blocks=[invent])],
                ),
            ):
                blocks = visual_sections(
                    pdf.pages[0], Image.new("RGB", (300, 320)), None
                )
            self.assertTrue(all(b["kind"] == "figure" for b in blocks))

    def test_unreadable_middle_page_keeps_neighbours_without_cloud(self):
        with TemporaryDirectory() as td:
            src, out = Path(td) / "in.pdf", Path(td) / "out.docx"
            c = Canvas(str(src), pagesize=(300, 320))
            for i in range(3):
                if i == 1:
                    c.translate(150, 80)
                    c.rotate(90)
                c.drawString(40, 80, f"Section {i + 1}")
                c.showPage()
            c.save()
            with patch("visual_client.read_image", side_effect=AssertionError):
                report = review_document(src, out, None)
            paragraphs = [p.text for p in Document(out).paragraphs]
            self.assertIn("Page 2 · Not transcribed", paragraphs)
            self.assertIn("Section 1", paragraphs)
            self.assertIn("Section 3", paragraphs)
            self.assertNotIn("Section 2", paragraphs)
            self.assertTrue(any(w.startswith("Incomplete source pages: 2.") for w in report["warnings"]))

    def test_rotated_axis_and_covered_label_do_not_disclose_hidden_print(self):
        with TemporaryDirectory() as td:
            src, out = Path(td) / "mixed.pdf", Path(td) / "out.docx"
            c = Canvas(str(src), pagesize=(400, 600))
            c.drawString(30, 520, "Original document 00172")
            c.drawString(30, 470, "Protected old label")
            c.rect(28, 466, 190, 19, fill=1, stroke=0)
            c.saveState()
            c.translate(290, 170)
            c.rotate(90)
            c.drawString(0, 0, "Axis 3")
            c.restoreState()
            c.line(30, 300, 240, 300)
            c.drawString(30, 90, "Verified reading 19.80")
            c.save()
            with patch("visual_client.read_image", side_effect=AssertionError):
                result = review_document(src, out, None)
            paragraphs = [p.text for p in Document(out).paragraphs]
            self.assertIn("Original document 00172", paragraphs)
            self.assertIn("Verified reading 19.80", paragraphs)
            self.assertNotIn("Protected", " ".join(paragraphs))
            self.assertTrue(any("Incomplete transcription." in w for w in result["warnings"]))

    def test_excerpt_groups_wrapped_prose_and_preserves_boundaries(self):
        from section_review import excerpt_paragraphs

        def line(y, text, kind="prose"):
            return dict(box=(20, y, 160, y + 10), kind=kind, text=text)
        rows = [line(20, "An editable paragraph"), line(32, "continues on this line."),
                line(44, "1. Separate entry"), line(56, "", "figure"), line(68, "Another entry")]
        self.assertEqual(excerpt_paragraphs(rows), [
            "An editable paragraph continues on this line.", "1. Separate entry", "Another entry"])
        self.assertEqual(excerpt_paragraphs([rows[0], line(32, "2. Next item")]),
                         ["An editable paragraph", "2. Next item"])
