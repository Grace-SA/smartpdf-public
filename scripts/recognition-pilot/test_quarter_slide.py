from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from PIL import Image, ImageDraw
from pptx import Presentation
from pptx.util import Pt
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.utils import ImageReader
from quarter_slide import turn_verified_slide


class QuarterScanTests(unittest.TestCase):
    def test_exact_turn_keeps_editable_shapes_and_rejects_changed_pixels(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "source.pdf"
            dst = root / "turn.pdf"
            p = root / "source.pptx"
            out = root / "out.pptx"

            def write(path, img):
                c = Canvas(str(path), pagesize=img.size, invariant=1)
                c.drawImage(ImageReader(img), 0, 0, *img.size)
                c.save()

            im = Image.new("RGB", (160, 240), "white")
            ImageDraw.Draw(im).text((11, 67), "1076", fill="black")
            turn = im.transpose(Image.Transpose.ROTATE_270)
            write(src, im)
            write(dst, turn)
            prs = Presentation()
            prs.slide_width = Pt(160)
            prs.slide_height = Pt(240)
            tb = prs.slides.add_slide(prs.slide_layouts[6]).shapes.add_textbox(
                Pt(11), Pt(67), Pt(45), Pt(18)
            )
            tb.text = "1076"
            prs.save(p)
            args = (
                src,
                p,
                dst,
                out,
                sha256(src.read_bytes()).hexdigest(),
                sha256(p.read_bytes()).hexdigest(),
            )
            self.assertEqual(turn_verified_slide(*args), 90)
            saved = Presentation(out)
            self.assertEqual(saved.slides[0].shapes[0].text, "1076")
            self.assertEqual(saved.slide_width.pt, 240)
            turn.putpixel((0, 0), (0, 0, 0))
            write(dst, turn)
            with self.assertRaises(ValueError):
                turn_verified_slide(*args)
