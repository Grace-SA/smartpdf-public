from pathlib import Path
from tempfile import TemporaryDirectory
import sys, unittest

import pdfplumber
from reportlab.pdfgen.canvas import Canvas

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server/pdf-to-excel"))
from layout_code_pairs import recover


class DirectoryTests(unittest.TestCase):
    def expand(self, *, separate=False, hidden=False, wrong=False):
        with TemporaryDirectory() as td:
            src = Path(td) / "source.pdf"
            c = Canvas(str(src), pagesize=(500, 460))
            c.setFont("Helvetica", 10)
            for x, name in ((46, "Zone"), (252, "Item")):
                c.drawCentredString(x, 410, "ID")
                c.drawCentredString(x, 399, name)
            c.drawString(94, 404, "Zone name")
            c.drawString(314, 404, "Item name")
            values = [("ID Item", "Item name")]
            for i in range(12):
                y = 375 - i * 16
                c.drawCentredString(46, y, f"{i if separate else 1:03d}")
                c.drawString(94, y, "Harbor")
                c.drawCentredString(252, y, f"{i+41:03d}")
                c.drawString(314, y, "Part " + chr(65 + i))
                values.append((f"{i+41:03d}", "Part " + chr(65 + i)))
            if hidden:
                t = c.beginText(3, 3)
                t.setTextRenderMode(3)
                t.textOut("internal")
                c.drawText(t)
            c.save()
            if wrong:
                values[3] = ("000", "Different")
            original = dict(
                widths=[60, 100],
                heights=[15] * len(values),
                cells=[
                    dict(r=i, c=j, rs=1, cs=1, text=v)
                    for i, row in enumerate(values)
                    for j, v in enumerate(row)
                ],
            )
            with pdfplumber.open(src) as reader:
                result = recover(original, reader.pages[0], src)
            return result, original

    def test_restores_independent_identifier_pairs(self):
        result, _ = self.expand()
        self.assertEqual(len(result["widths"]), 4)
        self.assertEqual(
            [c["text"] for c in result["cells"][:8]],
            [
                "ID Zone",
                "Zone name",
                "ID Item",
                "Item name",
                "001",
                "Harbor",
                "041",
                "Part A",
            ],
        )

    def test_other_lists_unknown_ink_or_unmatched_cells_keep_the_model(self):
        for args in ({"separate": True}, {"hidden": True}, {"wrong": True}):
            result, model = self.expand(**args)
            self.assertIs(result, model)
