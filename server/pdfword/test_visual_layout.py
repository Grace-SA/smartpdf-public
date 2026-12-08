from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw
from docx import Document
from reportlab.pdfgen.canvas import Canvas
from model import Rejected
import scan_reader
from visual_lines import read_layout, separated_rules
from prose_rules import convert_rules
from mixed_grid import convert_mixed_grid


class VisualLayoutTests(unittest.TestCase):
    def test_a_faint_second_line_cannot_disappear_as_paper_texture(self):
        im = Image.new("RGB", (240, 180), "white")
        draw = ImageDraw.Draw(im)
        draw.text((20, 20), "Printed", fill="black")
        draw.text((15, 95), "Credit 00104", fill=(211, 211, 211))
        answer = dict(
            unsupported=False,
            lines=[
                dict(role="body", box=[19, 20, 65, 35], text="Printed", uncertain=False)
            ],
        )
        with (
            patch("visual_lines.read", return_value=[answer, answer]),
            self.assertRaisesRegex(Rejected, "Faint"),
        ):
            read_layout(im, None)

    def test_multiline_grid_preserves_labels_values_and_separate_body(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            src, out = folder / "in.pdf", folder / "out.docx"

            def fixture(side_label):
                c = Canvas(str(src), pagesize=(320, 320))
                c.setFillGray(0)
                for x in (50, 150, 250):
                    c.rect(x - 0.25, 100, 0.5, 120, fill=True, stroke=False)
                for y in (100, 140, 180, 220):
                    c.rect(50, y - 0.25, 200, 0.5, fill=True, stroke=False)
                c.setFont("Helvetica-Bold", 12)
                c.drawString(50, 255, "Measured amounts")
                c.drawString(56, 201, "Account")
                c.drawString(156, 201, "Amount")
                c.setFont("Helvetica", 10)
                for x, y, txt in [
                    (56, 164, "Reserve"),
                    (56, 151, "fund"),
                    (156, 164, "00142"),
                    (56, 118, "Interest"),
                    (156, 118, "3.20"),
                    (50, 70, "End of report"),
                ]:
                    c.drawString(x, y, txt)
                if side_label:
                    c.drawString(5, 159, "Aside")
                c.save()

            fixture(False)
            result = convert_mixed_grid(src, out, folder, None)
            self.assertEqual(result["tables"], 1)
            doc = Document(out)
            self.assertEqual(
                [p.text for p in doc.paragraphs], ["Measured amounts", "End of report"]
            )
            self.assertTrue(doc.paragraphs[0].runs[0].bold)
            self.assertEqual(
                [[c.text for c in row.cells] for row in doc.tables[0].rows],
                [
                    ["Account", "Amount"],
                    ["Reserve\nfund", "00142"],
                    ["Interest", "3.20"],
                ],
            )
            out.unlink()
            fixture(True)
            with self.assertRaisesRegex(Rejected, "side column"):
                convert_mixed_grid(src, out, folder, None)
            self.assertFalse(out.exists())

    def test_blank_rule_records_can_differ_between_readers(self):
        im = Image.new("RGB", (250, 150), "white")
        draw = ImageDraw.Draw(im)
        draw.rectangle((20, 12, 210, 13), fill="black")
        draw.text((25, 40), "Native 0014", fill="black")
        clean, rules = separated_rules(im)
        box = [24, 40, 92, 56]
        line = dict(role="body", box=box, text="Native 0014", uncertain=False)
        border = dict(role="header", box=list(rules[0]), text="", uncertain=False)
        a = dict(lines=[border, line], unsupported=False)
        b = dict(lines=[line], unsupported=False)
        with patch("visual_lines.read", return_value=[a, b]):
            result = read_layout(im, None, clean, rules)
        self.assertEqual([(v[0], v[3]) for v in result], [("Native 0014", False)])
        draw.text((30, 98), "unaccounted", fill="black")
        clean, rules = separated_rules(im)
        with (
            patch("visual_lines.read", return_value=[a, b]),
            self.assertRaises(Rejected),
        ):
            read_layout(im, None, clean, rules)

    def test_disputed_punctuation_remains_identified_after_corroboration(self):
        im = Image.new("RGB", (200, 130), "white")
        ImageDraw.Draw(im).text((20, 20), "A, B", fill="black")
        sample = lambda t: dict(
            unsupported=False,
            lines=[dict(role="body", text=t, box=[18, 20, 45, 34], uncertain=False)],
        )
        with (
            patch("visual_lines.read", return_value=[sample("A. B"), sample("A, B")]),
            patch("scan_reader.read_regions", return_value=[("A, B", "serif-regular")]),
        ):
            result = read_layout(im, None)
        self.assertTrue(result[0][3])
        self.assertEqual(result[0][0], "A, B")

    def test_uncertain_graphics_cannot_be_dropped(self):
        with (
            patch(
                "visual_lines.read", return_value=[dict(unsupported=True, lines=[])] * 2
            ),
            self.assertRaises(Rejected),
        ):
            read_layout(Image.new("RGB", (200, 250), "white"), None)

    def test_rule_crossing_visible_text_is_not_removed(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            src = folder / "in.pdf"
            out = folder / "out.docx"
            c = Canvas(str(src), pagesize=(300, 240))
            c.setFont("Helvetica", 14)
            c.drawString(32, 160, "Printed 000148")
            c.setLineWidth(2)
            c.line(30, 165, 240, 165)
            c.save()
            self.assertIsNone(convert_rules(src, out, folder, None))
            self.assertFalse(out.exists())

    def test_native_printed_rule_remains_editable_in_word(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            src = folder / "in.pdf"
            out = folder / "out.docx"
            c = Canvas(str(src), pagesize=(300, 240))
            c.drawString(32, 160, "Printed 000148")
            c.setLineWidth(1)
            c.line(30, 190, 240, 190)
            c.save()
            result = convert_rules(src, out, folder, None)
            self.assertEqual(result["pages"], 1)
            doc = Document(out)
            self.assertEqual(doc.paragraphs[0].text, "Printed 000148")
            self.assertEqual(len(doc.element.xpath(".//*[local-name()='rect']")), 1)
