import copy
import os
import unittest
from pathlib import Path
from unittest.mock import patch

from ledger_specimens import LEDGERS, original
from source_grid import align
from specimens import make_case


class SourceGridTests(unittest.TestCase):
    def setUp(self):
        case = "portrait-stock"
        self.raster = original(case)
        self.rows = [list(row) for row in LEDGERS[case][-1]]
        _, gold = make_case(case)
        self.readings = [
            dict(uncertain=False, objects=copy.deepcopy(gold)) for _ in range(2)
        ]
        self.font = patch.dict(
            os.environ,
            PDFWORD_GRID_FONT=str(
                Path(__file__).resolve().parents[2]
                / "vendor-fonts/NotoSansSC-variable.ttf"
            ),
        )
        self.font.start()
        self.addCleanup(self.font.stop)

    def test_complete_grid_and_numeric_corroboration(self):
        with patch("source_grid.corroborate_numbers", return_value=True) as numeric:
            result = align(self.raster, self.rows, self.readings)
            self.assertEqual(
                (result["rows"], result["cols"], len(result["cells"])), (3, 3, 9)
            )
            self.assertEqual(numeric.call_count, 1)
        with patch("source_grid.corroborate_numbers", return_value=False):
            self.assertIsNone(align(self.raster, self.rows, self.readings))

    def test_reject_wrong_structure_digits_position_or_local_text(self):
        for key, value in (
            ("text", "48"),
            ("row", 2),
            ("box", [1, 1, 2, 2]),
            ("rowspan", 2),
        ):
            data = copy.deepcopy(self.readings)
            data[1]["objects"][3][key] = value
            self.assertIsNone(align(self.raster, self.rows, data))
        self.rows[2][0] = "03208"
        self.assertIsNone(align(self.raster, self.rows, self.readings))

    def test_reject_extra_page_content_and_missing_second_reading(self):
        self.assertIsNone(align(self.raster, self.rows, self.readings[:1]))
        img = self.raster.copy()
        img.putpixel((2, 2), (0, 0, 0))
        self.assertIsNone(align(img, self.rows, self.readings))
