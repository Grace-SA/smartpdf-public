import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server/pdf-to-excel"))
from physical_proof import terminal_grid_bottom


class DetachedRuleTests(unittest.TestCase):
    def test_uniform_empty_terminal_strip(self):
        spines = [[(10, 60), (60, 99)] for _ in range(6)]
        self.assertEqual(terminal_grid_bottom(spines, 100, 82, []), 99)
        self.assertEqual(terminal_grid_bottom(spines[:-1] + [[]], 100, 82, []), 100)
        self.assertEqual(
            terminal_grid_bottom(spines[:-1] + [[(10, 98)]], 100, 82, []), 100
        )
        self.assertEqual(terminal_grid_bottom(spines, 105, 82, []), 105)
        crossing = [{"top": 96, "bottom": 99.4, "text": "3"}]
        self.assertEqual(terminal_grid_bottom(spines, 100, 82, crossing), 100)

    def test_only_column_preserving_text_can_cross_a_certified_border(self):
        from physical_proof import restore_column_text

        def cell(r, text):
            return dict(r=r, c=0, rs=1, cs=1, text=text)

        model = {"cells": [cell(0, "Job"), cell(1, "one Job two")]}
        self.assertEqual(
            restore_column_text(model, [cell(0, "Job one"), cell(1, "Job two")])[
                "cells"
            ][0]["text"],
            "Job one",
        )
        self.assertIsNone(
            restore_column_text(model, [cell(0, "Job 1"), cell(1, "Job two")])
        )
        self.assertIsNone(
            restore_column_text(
                model, [dict(cell(0, "Job one"), rs=2), cell(1, "Job two")]
            )
        )
        self.assertIsNone(
            restore_column_text(
                model, [cell(0, "Job one"), cell(1, "Job two"), cell(2, "unmatched")]
            )
        )

    def test_polyline_roundoff_needs_a_matching_straight_source_segment(self):
        from layout_tables import axis_aligned_edge

        key = (20, 20 + 1.0e-12, 50, 120)
        curve = dict(
            object_type="curve_edge",
            x0=key[0],
            x1=key[1],
            top=key[2],
            bottom=key[3],
            orientation=None,
        )
        self.assertIsNone(axis_aligned_edge(curve, set())["orientation"])
        self.assertEqual(axis_aligned_edge(curve, {key})["orientation"], "v")
        tilted = dict(curve, x1=20.001)
        self.assertIsNone(
            axis_aligned_edge(tilted, {(20, 20.001, 50, 120)})["orientation"]
        )
