from io import BytesIO
from unittest import TestCase
from docx import Document
from docx.oxml.ns import qn
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from PIL import Image
from lxml import etree

from exporter import mark
from printed_footnotes import bind_notes
from printed_layout import native_paragraph_regions
from review_sections import append_review_page
import test_printed_layout


class ReviewSectionTests(TestCase):
    def test_independent_images_and_repeated_printed_note_number(self):
        def page(label, color):
            doc, groups, size = test_printed_layout.PrintedPageTests().note_fixture()
            groups[-1][1][0].add_run(label)
            self.assertEqual(bind_notes(doc, groups, size), 1)
            mark(doc.paragraphs[0], 0)
            img = BytesIO()
            Image.new("RGB", (25, 5), color).save(img, "PNG")
            img.seek(0)
            doc.add_picture(img)
            return doc

        first = page(" first", "red")
        append_review_page(first, page(" second", "blue"), 1)
        buf = BytesIO()
        first.save(buf)
        result = Document(buf)
        refs = result.element.xpath(".//w:footnoteReference/@w:id")
        self.assertEqual(len(set(refs)), 2)
        target = result.part.part_related_by(RT.FOOTNOTES)
        for num, label in zip(refs, [" first", " second"], strict=True):
            entry = next(
                el for el in etree.fromstring(target.blob) if el.get(qn("w:id")) == num
            )
            self.assertIn(label, "".join(entry.itertext()))
        self.assertEqual(
            result.element.xpath(".//w:footnotePr/w:numStart/@w:val"), ["10", "10"]
        )
        self.assertEqual(
            result.element.xpath(".//w:footnotePr/w:numRestart/@w:val"),
            ["eachSect", "eachSect"],
        )
        pictures = result.element.xpath(".//a:blip/@r:embed")
        self.assertEqual(len({result.part.related_parts[r].blob for r in pictures}), 2)
        self.assertEqual(len(set(result.element.xpath(".//wp:docPr/@id"))), 2)
        self.assertEqual(
            result.element.xpath(".//w:bookmarkStart/@w:name"),
            ["smartpdf_page_1", "smartpdf_page_2"],
        )

    def test_superscript_belongs_to_heading_and_separate_columns_stay_separate(self):
        def prose(text, box):
            return dict(kind="prose", text=text, box=box)

        blocks = [
            prose("2", (110, 10, 115, 17)),
            prose("Source", (50, 12, 110, 24)),
            prose("Other column", (160, 12, 230, 24)),
            prose("next line", (160, 26, 230, 38)),
        ]
        out = native_paragraph_regions(blocks)
        self.assertEqual(
            [i["text"] for i in out], ["Source2", "Other column next line"]
        )
        self.assertEqual(blocks[0]["text"], "2")
