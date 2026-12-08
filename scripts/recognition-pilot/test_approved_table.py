import unittest
import numpy as np
from approved_table import read_table
from scan_tiles import assemble, located_table, AmbiguousGeometry


class IndependentTableTests(unittest.TestCase):
    def test_native_uses_literal_source_and_every_word_once(self):
        words = [
            (1, 1, 4, 3, "ID"),
            (11, 1, 15, 3, "Fee"),
            (1, 6, 4, 8, "0004"),
            (11, 6, 15, 8, "-1.20"),
        ]

        def read(rows):
            return read_table(
                dict(uncertain=False, rows=rows, merges=[]), words, (20, 10)
            )

        self.assertEqual(
            [c["text"] for c in read(["0|1", "2|3"])["cells"]],
            ["ID", "Fee", "0004", "-1.20"],
        )
        for rows in (["0|1", "2|2"], ["0|1", "|3"], ["0|1", "3|2"], ["0|1", "2|30"]):
            with self.assertRaises(ValueError):
                read(rows)

    def test_visual_geometry_requires_source_ink_and_consistent_centers(self):
        mask = np.zeros((50, 72), dtype=bool)
        for y in [8, 22, 37]:
            for x in [6, 32, 57]:
                mask[y : y + 4, x : x + 9] = True
        text = [["ID", "Rate", "Value"], ["001", "3.6", "18"], ["009", "4.1", "21"]]
        answer = dict(uncertain=False, rows=text, merges=[])
        geometry = dict(uncertain=False, x=[10, 36, 60], y=[9, 23, 39])
        table = located_table(geometry, answer, mask, (72, 50))
        self.assertEqual(table["cells"][3]["text"], "001")
        with self.assertRaises(ValueError):
            located_table(dict(geometry, y=[9, 15, 39]), answer, mask, (72, 50))
        with self.assertRaises(ValueError):
            located_table(
                geometry,
                dict(answer, rows=[text[0], ["", "3.6", "18"], text[2]]),
                mask,
                (72, 50),
            )
        with self.assertRaises(AmbiguousGeometry):
            assemble([answer], mask, [(8, 12), (16, 19), (22, 26), (37, 41)], (72, 50))
