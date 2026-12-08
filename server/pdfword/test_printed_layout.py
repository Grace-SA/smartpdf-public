from types import SimpleNamespace
from unittest import TestCase
from docx import Document
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from PIL import Image
from printed_footnotes import bind_notes
from printed_layout import (
    add_run,
    frame,
    grid_geometry,
    render_paragraphs,
    visible_regions,
)
from section_review import write_page


class PrintedPageTests(TestCase):
    style = ("Arial", 10, False, False, (0, 0, 0))

    def note_fixture(self, number="10"):
        doc = Document()
        groups = []
        for y in [200, 680]:
            paragraph = frame(doc, 50, y, 420, 10, 12)
            if y == 200:
                paragraph.add_run("Body")
            add_run(paragraph, number if y == 680 else "10", self.style, raised=True)
            if y == 680:
                paragraph.add_run(" A source note")
            line = dict(base=792 - y, x=50, size=10)
            groups.append((dict(box=(50, y, 470, y + 12), lines=[line]), [paragraph]))
        page = SimpleNamespace(
            width=612,
            height=792,
            edges=[dict(orientation="h", x0=50, top=665, width=80)],
        )
        return doc, groups, page

    def test_matching_reference_binds_real_numbered_note(self):
        doc, groups, page = self.note_fixture()
        self.assertEqual(bind_notes(doc, groups, page), 1)
        self.assertEqual(doc.element.xpath(".//w:footnoteReference/@w:id"), ["10"])
        self.assertEqual(doc.element.xpath(".//w:footnotePr/w:numStart/@w:val"), ["10"])
        part = doc.part.part_related_by(RT.FOOTNOTES)
        self.assertEqual(
            part.element.xpath(
                "w:footnote[@w:id='10']//w:t/text()", namespaces=doc.element.nsmap
            ),
            [" A source note"],
        )
        self.assertFalse(any("source note" in p.text for p in doc.paragraphs))

    def test_missing_callout_or_separator_preserves_editable_paragraphs(self):
        for number, has_rule in [("11", True), ("10", False)]:
            doc, groups, page = self.note_fixture(number)
            if not has_rule:
                page.edges = []
            before = doc.element.xml
            self.assertEqual(bind_notes(doc, groups, page), 0)
            self.assertEqual(doc.element.xml, before)

    def test_only_disputed_words_marked_and_content_preserved(self):
        doc = Document()
        text = "Total 00140 Agência 24.90"
        line = dict(
            x=20,
            right=180,
            size=10,
            base=220,
            runs=[(text, self.style, False)],
            widths=[155],
        )
        self.assertTrue(
            render_paragraphs(
                doc, dict(lines=[line], disputed_spellings={"Agência"}), 300, 300
            )
        )
        p = doc.paragraphs[0]
        self.assertEqual(p.text, text)
        self.assertEqual(
            [r.text for r in p.runs if r.font.highlight_color], ["Agência"]
        )

    def test_single_column_grid_defers_to_existing_review(self):
        self.assertIsNone(grid_geometry({"rows": [["Value"], ["20"]]}, None))

    def test_unowned_character_disqualifies_positioned_page(self):
        page = SimpleNamespace(
            width=200,
            height=200,
            chars=[
                dict(
                    text="5",
                    non_stroking_color=(0,),
                    upright=True,
                    x0=100,
                    x1=110,
                    top=90,
                    bottom=100,
                )
            ],
        )
        self.assertIsNone(
            visible_regions(
                page,
                [dict(kind="prose", box=(0, 0, 30, 30), text="5")],
                Image.new("RGB", (200, 200), "white"),
                True,
            )
        )

    def test_partial_contains_exact_word_count_and_no_reference_or_extra_page(self):
        doc = Document()
        self.assertEqual(
            write_page(
                doc,
                0,
                [
                    dict(
                        kind="prose",
                        partial_overprint=True,
                        text="Invoice 0032 total 1.20",
                    )
                ],
                Image.new("RGB", (200, 200)),
                (200, 200),
            ),
            0,
        )
        self.assertIn("Only 4 editable words", doc.paragraphs[1].text)
        self.assertEqual(doc.paragraphs[2].text, "Invoice 0032 total 1.20")
        self.assertFalse(doc.element.xpath(".//a:blip | .//w:br[@w:type='page']"))

    def test_column_notes_link_only_unambiguous_pairs_and_keep_continuation(self):
        from printed_footnotes import column_note_plan, reflow_column_notes
        doc = Document()
        groups = []
        for x, y, size, text, number, first in [
            (40, 100, 10, "First callout", "1", False),
            (40, 530, 8, "First note", "1", True),
            (325, 110, 10, "Second callout", "2", False),
            (325, 525, 8, "Continued across columns", "", False),
            (325, 560, 8, "Second note", "2", True),
        ]:
            para = doc.add_paragraph()
            if not first:
                para.add_run(text)
            if number:
                add_run(para, number, self.style, raised=True)
            if first:
                para.add_run(text)
            groups.append((dict(box=(x, y, x + 210, y + 10),
                                lines=[dict(x=x, size=size)]), [para]))
        page = SimpleNamespace(width=610, height=790, edges=[
            dict(orientation="h", x0=x, top=510, width=55) for x in (40, 325)])
        self.assertIsNone(column_note_plan(groups[:-1], page))
        reflow_column_notes(doc, column_note_plan(groups, page))
        self.assertEqual(doc.element.xpath(".//w:footnoteReference/@w:id"), ["1", "2"])
        root = doc.part.part_related_by(RT.FOOTNOTES).element
        self.assertEqual(root.xpath("w:footnote[@w:id='1']//w:t/text()", namespaces=doc.element.nsmap),
                         ["First note", "Continued across columns"])

    def test_visual_note_requires_matching_raised_source_offset_and_number(self):
        from printed_layout import restore_note_marks
        def line(runs):
            return {"runs": runs, "widths": [12] * len(runs)}
        source = [line([("First", self.style, False), ("32", self.style, True),
                        (" clause and more.", self.style, False)])]
        for phrase, expected in [("First³² clause & more.", True),
                                 ("First³³ clause & more.", False),
                                 ("First clause³² & more.", False)]:
            result = [line([(phrase, self.style, False)])]
            self.assertEqual(restore_note_marks(source, result), expected)
            self.assertEqual([v for v, _, raised in result[0]["runs"] if raised],
                             ["32"] if expected else [])

    def test_image_only_regions_label_the_downloaded_page_as_partial(self):
        doc = Document()
        blocks = [dict(kind="prose", text="Example", box=(10, 10, 80, 30), review=False),
                  dict(kind="figure", box=(10, 55, 100, 80), review=True)]
        write_page(doc, 1, blocks, Image.new("RGB", (200, 200)), (200, 200),
                   start_page=False, image_only_regions=True)
        self.assertEqual(doc.paragraphs[0].text, "Page 2 · Partial transcription")
        self.assertIn("image-only", doc.paragraphs[1].text)
