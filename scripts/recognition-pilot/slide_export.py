"""Write an editable slide from independently source-verified text and source rules."""

from math import cos, sin, radians
import numpy as np
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR
from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Pt

from slide_panels import runs


def restore_point(x, y, width, height, angle):
    rad = radians(angle)
    dx = x - width / 2
    dy = y - height / 2
    return width / 2 + dx * cos(rad) - dy * sin(rad), height / 2 + dx * sin(
        rad
    ) + dy * cos(rad)


def build_slide(image, points, angle, rows):
    prs = Presentation()
    w, h = points
    scale = image.width / w
    prs.slide_width, prs.slide_height = Pt(w), Pt(h)
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    mask = np.asarray(image) < 155
    for top, bot in runs(mask.sum(axis=1) > image.width * 0.6, 2):
        y = (top + bot - 1) / 2
        xs = np.flatnonzero(mask[round(y)])
        a, b = [
            restore_point(x / scale, y / scale, w, h, angle) for x in (xs[0], xs[-1])
        ]
        line = slide.shapes.add_connector(
            MSO_CONNECTOR.STRAIGHT, Pt(a[0]), Pt(a[1]), Pt(b[0]), Pt(b[1])
        )
        line.line.color.rgb = RGBColor(70, 70, 70)
        line.line.width = Pt((bot - top) / scale)
    for row in rows:
        x0, y0, x1, y1 = [v / scale for v in row["bbox"]]
        size = row["pixel_size"] / scale
        bw = x1 - x0 + size * 1.8
        bh = size * 1.8
        # Source ink lives below the top of the Office line box.
        cx, cy = restore_point(x0 + bw / 2, y0 - size * 0.27 + bh / 2, w, h, angle)
        shape = slide.shapes.add_textbox(
            Pt(cx - bw / 2), Pt(cy - bh / 2), Pt(bw), Pt(bh)
        )
        shape.rotation = angle
        body = shape.text_frame
        body.auto_size = MSO_AUTO_SIZE.NONE
        body.word_wrap = False
        body.vertical_anchor = MSO_ANCHOR.TOP
        body.margin_left = body.margin_right = body.margin_top = body.margin_bottom = 0
        p = body.paragraphs[0]
        p.space_before = p.space_after = Pt(0)
        run = p.add_run()
        run.text = row["text"]
        font = run.font
        font.name = "Noto Sans CJK SC"
        font.size = Pt(size)
        font.bold = row["weight"] >= 600
        font.color.rgb = RGBColor(20, 20, 20)
        props = run._r.get_or_add_rPr()
        for key in ("a:ea", "a:cs"):
            elem = OxmlElement(key)
            elem.set("typeface", "Noto Sans CJK SC")
            props.append(elem)
    return prs
