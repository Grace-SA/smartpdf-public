"""Synthetic source-position checks for a table with literal identifiers."""

from pathlib import Path
import tempfile
import unittest
from docx import Document
from docx.oxml.ns import qn
from model import Rejected
from verified_table import write_verified_table


class VerifiedTableTests(unittest.TestCase):
    def test_cells_stay_editable_and_keep_their_literals(self):
        with tempfile.TemporaryDirectory() as t:
            path = Path(t) / "out.docx"
            values = ["Code", "Amount", "000405", "-4.20"]
            cells = [
                dict(
                    text=value,
                    family="Arial",
                    bold=i < 2,
                    size=12,
                    x=32 + 94 * (i % 2),
                    baseline=55 + 34 * (i // 2),
                )
                for i, value in enumerate(values)
            ]
            write_verified_table(
                280, 200, [24, 118, 214], [35, 69, 103], cells, 1, path
            )
            doc = Document(path)
            self.assertEqual(
                [c.text for row in doc.tables[0].rows for c in row.cells], values
            )
            self.assertEqual(
                doc.element.xpath(".//w:bookmarkStart")[0].get(qn("w:name")),
                "smartpdf_page_1",
            )
            self.assertEqual(len(doc.inline_shapes), 0)
            cells[-1]["x"] = 32
            refused = Path(t) / "refused.docx"
            with self.assertRaisesRegex(Rejected, "outside"):
                write_verified_table(
                    280, 200, [24, 118, 214], [35, 69, 103], cells, 1, refused
                )
            self.assertFalse(refused.exists())
