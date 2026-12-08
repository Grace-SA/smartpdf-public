import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageDraw

from model import Rejected
from scan_reader import printed_mask, read_regions, regions
from scan_font import make_lines


class ScanReaderTests(unittest.TestCase):
    def test_dense_text_is_not_a_grid(self):
        mask = np.zeros((80, 120), dtype=bool)
        for x in range(6, 116, 8):
            mask[9:17, x : x + 4] = True
            mask[30:38, x : x + 4] = True
        boxes, horizontal, vertical = regions(mask)
        self.assertEqual(len(boxes), 2)
        self.assertEqual((horizontal, vertical), ([], []))

    def test_independent_readers_must_confirm_literal_and_style(self):
        image = Image.new("RGB", (100, 32), "white")
        box = [(5, 4, 40, 16)]
        first = {
            "uncertain": False,
            "lines": [{"text": "00017", "style": "mono-regular"}],
        }
        with patch.dict(os.environ, PDFWORD_AI_SOCKET="/private/test.sock"):
            for second in (
                {
                    "uncertain": False,
                    "lines": [{"text": "17", "style": "mono-regular"}],
                },
                {
                    "uncertain": False,
                    "lines": [{"text": "00017", "style": "mono-bold"}],
                },
                {"uncertain": True, "lines": first["lines"]},
            ):
                with (
                    self.subTest(second=second),
                    patch("scan_reader.read_image", return_value=[first, second]),
                ):
                    with self.assertRaises(Rejected):
                        read_regions(image, box, None)
            with patch("scan_reader.read_image", return_value=[first, first]):
                self.assertEqual(
                    read_regions(image, box, None), [("00017", "mono-regular")]
                )

    def test_long_line_must_pass_ink_check_at_measured_size(self):
        mask = np.zeros((30, 220), dtype=bool)
        reading = ("Reference 001491", "sans-regular")
        box = (0, 0, 208, 26)

        def fit(_mask, _box, text, style, size, root):
            if size == 14:
                return (1, {"text": text, "size": size})
            raise Rejected("Uncorroborated glyphs")

        with patch("scan_font.reference_font") as font:
            font.return_value.getlength.return_value = 2048
            font.return_value.getbbox.return_value = (0, 0, 2048, 240)
            with patch("scan_font.fitted_line", side_effect=fit):
                self.assertEqual(
                    make_lines(mask, [box], [reading]),
                    [{"text": reading[0], "size": 14}],
                )
            with (
                patch("scan_font.fitted_line", side_effect=Rejected("No size matches")),
                self.assertRaises(Rejected),
            ):
                make_lines(mask, [box], [reading])

    def test_cancellation_precedes_any_provider_call(self):
        with TemporaryDirectory() as folder:
            flag = Path(folder, "cancel")
            flag.touch()
            with patch("scan_reader.read_image") as reader, self.assertRaises(Rejected):
                read_regions(Image.new("RGB", (10, 10)), [(1, 1, 5, 5)], flag)
            reader.assert_not_called()

    def test_pale_or_coloured_print_is_never_silently_removed(self):
        for ink in ("#d2d2d2", "#2849ac"):
            with self.subTest(ink=ink):
                image = Image.new("RGB", (80, 80), "white")
                draw = ImageDraw.Draw(image)
                draw.rectangle((4, 8, 40, 15), fill="black")
                draw.rectangle((2, 40, 45, 45), fill=ink)
                with self.assertRaises(Rejected):
                    printed_mask(image)

    def test_only_a_separated_colour_margin_can_be_isolated(self):
        from scan_reader import colour_margin
        image = Image.new("RGB", (300, 400), "white")
        draw = ImageDraw.Draw(image)
        draw.rectangle((50, 130, 190, 145), fill="black")
        draw.rectangle((20, 371, 38, 392), fill="blue")
        band = colour_margin(image)
        self.assertIsNotNone(band)
        self.assertLess(band[1], 371)
        self.assertGreater(band[1], 145)
        draw.rectangle((30, 140, 100, 150), fill="blue")
        self.assertIsNone(colour_margin(image))

    def test_rotated_native_label_selects_structure_reader_after_native_rejection(self):
        from contextlib import closing
        import pypdfium2 as pdfium
        from reportlab.pdfgen.canvas import Canvas
        from scan_reader import needs_section_reading

        with TemporaryDirectory() as folder:
            src = Path(folder) / "text.pdf"
            c = Canvas(str(src), pagesize=(300, 400))
            for angle in (0, 90):
                c.translate(90, 100)
                c.rotate(angle)
                c.drawString(0, 0, "Gauge ID 00402")
                c.showPage()
            c.save()
            with pdfium.PdfDocument(src) as pdf:
                for index, expected in enumerate([False, True]):
                    with closing(pdf[index]) as page:
                        self.assertEqual(needs_section_reading(page), expected)
