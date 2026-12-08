"""Option geometry uses two independent label readings and actual printed ink."""
import unittest

from PIL import Image, ImageDraw
from checkbox_grid import checkbox_grids, printed_option_matrix


class CheckboxGridTests(unittest.TestCase):
    def setUp(self):
        self.size = (330, 160)
        self.image = Image.new("RGB", self.size, "white")
        draw = ImageDraw.Draw(self.image)
        self.blocks = []
        for x, names in [(12, ("Elm", "Ash", "Oak")), (128, ("Pine", "Yew", "Fir"))]:
            for row, name in enumerate(names):
                y = 14 + row * 16
                draw.rectangle((x, y, x+9, y+9), outline="black")
                self.blocks.append(dict(kind="prose", text="☐ "+name, box=(x, y, x+68, y+11), review=True))
        self.other = [dict(b) for b in reversed(self.blocks)]

    def grid(self):
        return checkbox_grids(self.blocks, self.other, self.image, self.size)

    def test_column_major_regions_become_a_row_major_editable_grid(self):
        values = self.grid()
        self.assertEqual(len(values), 1)
        self.assertEqual(values[0]["rows"], [
            ["☐ Elm", "☐ Pine"], ["☐ Ash", "☐ Yew"], ["☐ Oak", "☐ Fir"]])
        self.assertTrue(values[0]["review"])

    def test_blank_scan_and_disagreed_positions_do_not_create_cells(self):
        original = self.image
        self.image = Image.new("RGB", self.size, "white")
        self.assertEqual(self.grid(), self.blocks)
        self.image = original
        self.other = [dict(b, box=(2, 2, 50, 14)) for b in self.other]
        self.assertEqual(self.grid(), self.blocks)

    def test_checked_marks_are_not_turned_into_empty_controls(self):
        draw = ImageDraw.Draw(self.image)
        for b in self.blocks:
            x, y, _, _ = b["box"]
            draw.line((x+1, y+1, x+8, y+8), fill="black")
        self.assertEqual(self.grid(), self.blocks)


    def test_scan_routing_requires_printed_boxes_in_two_rows_and_columns(self):
        self.assertTrue(printed_option_matrix(self.image))
        self.assertFalse(printed_option_matrix(self.image.crop((0, 0, 100, 160))))
        self.assertFalse(printed_option_matrix(self.image.crop((0, 0, 330, 28))))

    def test_column_blocks_and_individual_labels_agree_at_printed_positions(self):
        grouped = [dict(kind="prose", text="☐ Elm\n☐ Ash\n☐ Oak", box=(14,13,81,57)),
                   dict(kind="prose", text="☐ Pine\n☐ Yew\n☐ Fir", box=(131,13,198,57))]
        for first, second in ((self.blocks, grouped), (grouped, self.blocks)):
            result = checkbox_grids(first, second, self.image, self.size)
            self.assertEqual(result[0]["rows"], [
                ["☐ Elm", "☐ Pine"], ["☐ Ash", "☐ Yew"], ["☐ Oak", "☐ Fir"]])

    def test_an_unread_third_column_cannot_make_a_smaller_table(self):
        draw = ImageDraw.Draw(self.image)
        for y in (14, 30, 46):
            draw.rectangle((235, y, 244, y+9), outline="black")
        self.assertEqual(self.grid(), self.blocks)
