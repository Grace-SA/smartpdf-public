from copy import deepcopy
import unittest
from unittest.mock import patch
from PIL import ImageDraw

from span_grid import regions, verified_cells
from span_specimens import SPAN_CASES
from specimens import make_case


class ScanSpanTests(unittest.TestCase):
    def test_placement_determined_by_ink(self):
        for name in SPAN_CASES:
            image, gold = make_case(name)
            physical = regions(image)
            self.assertEqual(len(gold), len(physical))
            for obj in gold:
                cell = physical[obj["row"], obj["col"]]
                self.assertEqual(
                    (cell["rowspan"], cell["colspan"]), (obj["rowspan"], obj["colspan"])
                )
            ans = dict(uncertain=False, objects=gold)
            different = deepcopy(ans)
            different["objects"].reverse()
            different["objects"][0]["row"] = 81
            with patch("span_grid.corroborate_numbers", return_value=True):
                result = verified_cells(image, [ans, different])
            self.assertEqual([x["text"] for x in result], [x["text"] for x in gold])

    def test_bad_amount_disagreement_or_partial_line_refuses(self):
        im, gold = make_case("shipping-batches")
        ans = dict(uncertain=False, objects=gold)
        wrong = deepcopy(ans)
        wrong["objects"][-1]["text"] = "-999.51"
        self.assertIsNone(verified_cells(im, [ans, wrong]))
        with patch("span_grid.corroborate_numbers", return_value=False):
            self.assertIsNone(verified_cells(im, [ans, ans]))
        broken = im.copy()
        ImageDraw.Draw(broken).rectangle((390, 220, 400, 243), fill="white")
        with self.assertRaises(ValueError):
            regions(broken)
        im.putpixel((1, 1), (0, 0, 0))
        self.assertIsNone(verified_cells(im, [ans, ans]))
