"""Frozen, original, raster-only documents for source-position tests.

Only scenario IDs can select input. Cloud requests receive page pixels and a crop.
The independent cell labels, source grid coordinates and rendering metrics stay local.
"""

from functools import lru_cache
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageChops

# Page size, column borders, row borders, face size, text offsets, source values.
LEDGERS = {
    "portrait-stock": (
        (570, 745),
        (45, 190, 385, 525),
        (83, 119, 165, 215),
        13,
        (8, 25),
        (
            ("批号", "纸张", "总价"),
            ("00048", "白色纸张", "-48.76"),
            ("03207", "绿色纸张", "156.09"),
        ),
    ),
    "landscape-stock": (
        (720, 520),
        (90, 235, 462, 635),
        (155, 203, 255, 310),
        16,
        (11, 34),
        (
            ("编号", "商品", "金额"),
            ("00236", "蓝色表格", "-804.63"),
            ("09128", "红色纸张", "209.78"),
        ),
    ),
    "small-stock": (
        (585, 780),
        (38, 172, 350, 540),
        (270, 310, 350, 390),
        11,
        (16, 26),
        (
            ("Code", "Description", "Balance"),
            ("00461", "Blue stock", "-46.87"),
            ("07235", "Red stock", "493.01"),
        ),
    ),
    "transit-count": (
        (620, 790),
        (55, 168, 334, 462, 570),
        (112, 159, 211, 260),
        14,
        (9, 28),
        (
            ("Code", "Route", "Count", "Change"),
            ("00109", "North", "106", "-0.86"),
            ("00816", "South", "801", "+9.08"),
        ),
    ),
    "material-list": (
        (645, 810),
        (60, 215, 425, 590),
        (218, 264, 311, 357, 403),
        15,
        (8, 29),
        (
            ("编号", "材料", "重量"),
            ("00602", "蓝色纸张", "9.008"),
            ("00620", "白色包装", "0.908"),
            ("06002", "红色纸张", "90.08"),
        ),
    ),
    "service-ledger": (
        (660, 510),
        (42, 183, 413, 608),
        (135, 190, 242, 294),
        17,
        (14, 32),
        (
            ("Entry", "Service", "Balance"),
            ("00917", "Air freight", "-917.06"),
            ("09170", "Port fee", "170.90"),
        ),
    ),
}


@lru_cache(maxsize=1)
def original(name):
    import pypdfium2 as pdfium
    from reportlab.pdfgen.canvas import Canvas
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.lib.utils import ImageReader

    page, xs, ys, size, offset, rows = LEDGERS[name]
    w, h = page
    face = Path(__file__).resolve().parents[2] / "vendor-fonts/NotoSansSC-variable.ttf"
    pdfmetrics.registerFont(TTFont("LedgerSourceFace", str(face)))
    source = BytesIO()
    c = Canvas(source, pagesize=page, invariant=1)
    for x in xs:
        c.line(x, h - ys[0], x, h - ys[-1])
    for y in ys:
        c.line(xs[0], h - y, xs[-1], h - y)
    c.setFont("LedgerSourceFace", size)
    for i, row in enumerate(rows):
        for j, value in enumerate(row):
            c.drawString(xs[j] + offset[0], h - ys[i] - offset[1], value)
    c.showPage()
    c.save()
    with pdfium.PdfDocument(source.getvalue()) as vector:
        first = vector[0].render(scale=2).to_pil().convert("RGB")
    # Match the actual scan route, including the second rendering pass.
    scan = BytesIO()
    c = Canvas(scan, pagesize=page, invariant=1)
    c.drawImage(ImageReader(first), 0, 0, *page)
    c.save()
    with pdfium.PdfDocument(scan.getvalue()) as document:
        assert document[0].get_textpage().count_chars() == 0
        return document[0].render(scale=2).to_pil().convert("RGB")


def pilot_image(name, size):
    from specimens import entry

    page, xs, ys, _, _, rows = LEDGERS[name]
    source = original(name)
    image, left, top, px, py, scale = frame_image(source, size)
    items = []
    for i, row in enumerate(rows):
        for j, text in enumerate(row):
            x0, y0 = 2 * xs[j] + 3, 2 * ys[i] + 3
            cell = source.crop((x0, y0, 2 * xs[j + 1] - 2, 2 * ys[i + 1] - 2)).convert(
                "L"
            )
            ink = cell.point(lambda v: 255 if v < 190 else 0).getbbox()
            x, y, right, bottom = ink
            box = (
                round(px + (x + x0 - left) * scale),
                round(py + (y + y0 - top) * scale),
                round(px + (right + x0 - left) * scale),
                round(py + (bottom + y0 - top) * scale),
            )
            items.append(entry("cell", text, box, i, j))
    return image, items


def frame_image(source, size):
    # Bound the complete ink, including the frame. The margins carry no content.
    bounds = ImageChops.invert(source.convert("L")).getbbox()
    left, top = max(0, bounds[0] - 12), max(0, bounds[1] - 12)
    view = source.crop(
        (
            left,
            top,
            min(source.width, bounds[2] + 12),
            min(source.height, bounds[3] + 12),
        )
    )
    scale = min((size[0] - 32) / view.width, (size[1] - 32) / view.height)
    view = view.resize(
        (round(view.width * scale), round(view.height * scale)),
        Image.Resampling.LANCZOS,
    )
    px, py = (size[0] - view.width) // 2, (size[1] - view.height) // 2
    image = Image.new("RGB", size, "white")
    image.paste(view, (px, py))
    return image, left, top, px, py, scale
