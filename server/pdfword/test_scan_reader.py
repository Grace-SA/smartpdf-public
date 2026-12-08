import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageDraw

from model import Rejected
from scan_reader import printed_mask, read_regions, regions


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
