import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw

try:
    from grid_ocr_process import grid_edges, recognize, verify_cell
except ModuleNotFoundError as exc:
    if exc.name != "numpy":
        raise
    grid_edges = None


@unittest.skipIf(grid_edges is None, "optional grid interpreter requires numpy")
class VerifiedGridTests(unittest.TestCase):
    def grid(self):
        im = Image.new("L", (240, 160), 255)
        draw = ImageDraw.Draw(im)
        for x in (30, 90, 150, 210):
            draw.line((x, 32, x, 128), fill=0)
        for y in (32, 64, 96, 128):
            draw.line((30, y, 210, y), fill=0)
        return im

    def test_uncropped_grid_and_broken_borders(self):
        im = self.grid()
        self.assertEqual(grid_edges(im), ([30, 90, 150, 210], [32, 64, 96, 128]))
        ImageDraw.Draw(im).line((90, 34, 90, 61), fill=255)
        self.assertIsNone(grid_edges(im))

    def test_extra_ink_in_margin_and_coloured_graphics_decline(self):
        im = self.grid()
        im.putpixel((7, 14), 222)
        self.assertIsNone(grid_edges(im))
        rgb = self.grid().convert("RGB")
        rgb.putpixel((56, 44), (200, 50, 60))
        self.assertIsNone(recognize(rgb, 120, 80))

    def test_original_digits_and_opaque_marks(self):
        im = Image.new("L", (28, 20), 255)
        ImageDraw.Draw(im).rectangle((4, 3, 15, 11), fill=0)
        header = "level\tleft\ttop\twidth\theight\tconf\ttext\n"

        def reply(confidence, value, width=24):
            data = f"5\t15\t15\t{width}\t18\t{confidence}\t{value}\n"
            return patch(
                "grid_ocr_process.subprocess.run",
                return_value=subprocess.CompletedProcess(
                    [], 0, (header + data).encode()
                ),
            )

        with reply(95, "00123"):
            self.assertTrue(verify_cell(im, "00123"))
        for confidence, value, width in [
            (50, "00123", 24),
            ("nan", "00123", 24),
            (95, "123", 24),
            (95, "00123", 4),
        ]:
            with reply(confidence, value, width):
                self.assertFalse(verify_cell(im, "00123"))
        self.assertFalse(verify_cell(im, ""))
        im.putpixel((25, 18), 220)
        with reply(95, "00123"):
            self.assertFalse(verify_cell(im, "00123"))
        self.assertTrue(verify_cell(Image.new("L", im.size, 255), ""))

    def test_measured_face_preserves_glyph_inset_baseline_and_size(self):
        import os
        from PIL import ImageFont
        from grid_ocr_process import cell_typography

        path = Path(__file__).resolve().parents[2] / "vendor-fonts/NotoSansSC-variable.ttf"
        face = ImageFont.truetype(str(path), 32)
        im = Image.new("L", (180, 90), 255)
        ImageDraw.Draw(im).text((15, 52), "中文", anchor="ls", font=face, fill=0)
        with patch.dict(os.environ, PDFWORD_GRID_FONT=str(path)):
            style = cell_typography(im, "中文")
        self.assertAlmostEqual(style["size"], 16, delta=0.5)
        self.assertAlmostEqual(style["ink_left"], 9, delta=1)
        self.assertAlmostEqual(style["ink_baseline"], 27.5, delta=1)
        self.assertIn(style["ink_stretch"], range(95, 106))

    def test_rendered_source_overlap_rejects_extra_symbols_and_wrong_glyphs(self):
        from importlib.util import find_spec
        from pathlib import Path
        import os
        from PIL import ImageFont
        from grid_ocr_process import matches_source_glyphs

        if not find_spec("cv2"):
            self.skipTest("optional grid interpreter requires OpenCV")
        font = (
            Path(__file__).resolve().parents[2] / "vendor-fonts/NotoSansSC-variable.ttf"
        )
        face = ImageFont.truetype(str(font), 64)
        face.set_variation_by_axes([100])
        canvas = Image.new("L", (200, 95), 255)
        ImageDraw.Draw(canvas).text((5, 0), "中文", fill=0, font=face)
        with patch.dict(os.environ, PDFWORD_GRID_FONT=str(font)):
            self.assertTrue(matches_source_glyphs(canvas, "中文"))
            self.assertFalse(matches_source_glyphs(canvas, "中又"))
            ImageDraw.Draw(canvas).rectangle((153, 81, 157, 86), fill=0)
            self.assertFalse(matches_source_glyphs(canvas, "中文"))


class EditableGridPositionTests(unittest.TestCase):
    def test_grid_owns_its_page_and_retains_editable_cells(self):
        from docx import Document
        from docx.oxml.ns import qn
        from exporter import export_word
        from layout import link_tables
        from model import Rejected, validate

        pages = []
        for i in range(2):
            block = dict(id=f"grid-{i}", kind="table", source="verified-grid",
                         bbox=[40, 70, 190, 110], rows=1, cols=1, widths=[150],
                         row_heights=[40], cells=[dict(row=0, col=0, rowspan=1,
                         colspan=1, text="00123", size=12, ink_left=8, ink_baseline=24,
                         ink_stretch=94)])
            pages.append(dict(index=i, width=300, height=400, blocks=[block]))
        model = dict(schema=2, pages=pages, warnings=[])
        link_tables(pages)
        with tempfile.TemporaryDirectory() as d:
            output = Path(d)/"grid.docx"
            export_word(model, output, d)
            word = Document(output)
            self.assertEqual(len(word.tables), 2)
            self.assertEqual(len(word.sections), 2)
            for section, table in zip(word.sections, word.tables):
                self.assertEqual((section.left_margin.pt, section.top_margin.pt), (40, 70))
                self.assertEqual(table.columns[0].width.pt, 150)
                self.assertEqual(table.cell(0, 0).text, "00123")
                self.assertEqual(table.rows[0].height.pt, 40)
                fmt = table.cell(0, 0).paragraphs[0]
                self.assertEqual(fmt.paragraph_format.left_indent.pt, 8)
                self.assertEqual(fmt.runs[0]._r.xpath("./w:rPr/w:w")[0].get(qn("w:val")), "94")
        block["cells"][0]["ink_baseline"] = 90
        with self.assertRaises(Rejected):
            validate(model)
