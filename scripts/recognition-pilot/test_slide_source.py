from pathlib import Path
import tempfile
import unittest

from PIL import Image, ImageDraw
from slide_text import face, match_glyphs
from slide_panels import segments
from slide_export import restore_point


class SlideSourceTests(unittest.TestCase):
    def test_pinned_source_rejects_unrelated_bytes(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "zh-table-skew.pdf").write_bytes(b"unapproved")
            with self.assertRaisesRegex(ValueError, "identity mismatch"):
                segments("zh-table-skew", folder)

    def test_independent_font_source_detects_digit_sign_and_spacing(self):
        path = (
            Path(__file__).resolve().parents[2] / "vendor-fonts/NotoSansSC-variable.ttf"
        )
        text = "批号：-801.26"
        image = Image.new("L", (360, 70), 255)
        ImageDraw.Draw(image).text((6, 2), text, font=face(str(path), 31, 400), fill=20)
        box = image.point(lambda v: 255 if v < 155 else 0).getbbox()
        source = image.crop(box)
        matched = match_glyphs(source, text, path)
        self.assertGreater(matched[0], 0.98)
        for other in ("批号：-801.28", "批号：801.26", "批号： -801.26"):
            with self.subTest(other=other):
                evidence = match_glyphs(source, other, path)
                self.assertFalse(
                    evidence and evidence[0] >= 0.86 and evidence[1] >= 0.67
                )

    def test_deskew_coordinates_round_trip(self):
        x, y = restore_point(101, 213, 600, 800, 2.2)
        xx, yy = restore_point(x, y, 600, 800, -2.2)
        self.assertAlmostEqual(xx, 101)
        self.assertAlmostEqual(yy, 213)
