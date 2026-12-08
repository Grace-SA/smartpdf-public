from copy import deepcopy
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from PIL import ImageDraw
from open_specimens import OPEN_CASES, make_open_case
from open_table import regions, verified_cells


class BorderlessScanTests(TestCase):
    def test_source_rows_columns_and_independent_ocr(self):
        for scenario in OPEN_CASES:
            image, gold = make_open_case(scenario)
            proposal = dict(objects=gold, uncertain=False)
            readings = [
                SimpleNamespace(returncode=0, stdout=c["text"].encode()) for c in gold
            ]
            with patch("open_table.subprocess.run", side_effect=readings):
                cells = verified_cells(image, [proposal, proposal])
            self.assertEqual(
                [(x["row"], x["col"], x["text"]) for x in cells],
                [(x["row"], x["col"], x["text"]) for x in gold],
            )
            wrong = deepcopy(proposal)
            wrong["objects"][-1]["col"] -= 1
            self.assertIsNone(verified_cells(image, [wrong, wrong]))
            wrong = deepcopy(proposal)
            wrong["objects"][0]["text"] = "Dock7"
            with patch("open_table.subprocess.run", return_value=readings[0]):
                self.assertIsNone(verified_cells(image, [wrong, wrong]))

    def test_missing_field_or_extra_ink_refuses(self):
        image, gold = make_open_case(OPEN_CASES[0])
        ImageDraw.Draw(image).rectangle(gold[-1]["box"], fill="white")
        with self.assertRaises(ValueError):
            regions(image)
        page, _ = make_open_case(OPEN_CASES[1])
        page.putpixel((2, 2), (0, 0, 0))
        with self.assertRaises(ValueError):
            regions(page)
