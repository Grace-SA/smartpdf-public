from copy import deepcopy
from pathlib import Path
import sys
import tempfile
import unittest

import pdfplumber
from reportlab.pdfgen.canvas import Canvas

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server/pdf-to-excel"))
from convert import native_tables
from physical_proof import recover


class PhysicalProofTests(unittest.TestCase):
    def test_closed_physical_grid_requires_agreement_at_every_coordinate(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "ledger.pdf"
            c = Canvas(str(path), pagesize=(300, 340))
            xs = (18, 90, 165, 239)
            ys = tuple(range(28, 229, 20))
            for x in xs:
                c.line(x, 340 - ys[0], x, 340 - ys[-1])
            for y in ys:
                c.line(xs[0], 340 - y, xs[-1], 340 - y)
            c.setFont("Helvetica", 8)
            for i, y in enumerate(ys[:-1]):
                for j, x in enumerate(xs[:-1]):
                    c.drawString(x + 4, 340 - y - 12, f"0{i:02d}{j}")
            c.save()
            with pdfplumber.open(path) as doc:
                page = doc.pages[0]
                physical = native_tables(page)[0]
                model = dict(physical, heights=[*physical["heights"], 4])
                proof = recover(model, [physical], page, path)
                self.assertEqual(proof["cells"], physical["cells"])
                for mode in (
                    "changed_number",
                    "missing_border",
                    "width",
                    "duplicate",
                    "already_same",
                ):
                    with self.subTest(mode=mode):
                        candidate = deepcopy(physical)
                        test_model = deepcopy(model)
                        options = [candidate]
                        if mode == "changed_number":
                            candidate["cells"][4]["text"] = "0018"
                        elif mode == "missing_border":
                            candidate["widths"][0] += 4
                            candidate["widths"][1] -= 4
                        elif mode == "width":
                            test_model["bbox"] = [0, 0, 250, 229]
                        elif mode == "duplicate":
                            options.append(deepcopy(candidate))
                        else:
                            test_model = physical
                        self.assertIsNone(recover(test_model, options, page, path))
