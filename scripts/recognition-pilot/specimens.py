"""Original synthetic fixtures. The network-facing CLI accepts only these fixture IDs."""

from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from open_specimens import OPEN_CASES, make_open_case
from ledger_specimens import LEDGERS, pilot_image
from span_specimens import SPAN_CASES, make_span_case

SIZE = (768, 512)
CASES = (
    "scan",
    "merged-table",
    "mixed",
    "chinese-table",
    "row-span",
    "mixed-pdf",
    "faint-bilingual",
    "skewed-ledger",
    "small-decimals",
    *LEDGERS,
    *SPAN_CASES,
    *OPEN_CASES,
)


def entry(kind, text, box, row=-1, col=-1, rowspan=1, colspan=1):
    return dict(
        kind=kind,
        text=text,
        box=list(box),
        row=row,
        col=col,
        rowspan=rowspan,
        colspan=colspan,
    )


def make_case(name):
    if name not in CASES:
        raise ValueError("Unknown synthetic fixture")
    if name in OPEN_CASES:
        return make_open_case(name)
    if name in SPAN_CASES:
        return make_span_case(name)
    if name in LEDGERS:
        return pilot_image(name, SIZE)
    image = Image.new("RGB", SIZE, "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=28)
    if name in ("chinese-table", "faint-bilingual"):
        font = ImageFont.truetype(
            str(
                Path(__file__).resolve().parents[2]
                / "vendor-fonts/NotoSansSC-variable.ttf"
            ),
            size=31,
        )
    gold = []

    def write(text, x, y, row=-1, col=-1, colspan=1, rowspan=1):
        kind = "cell" if row >= 0 else "line"
        box = draw.textbbox((x, y), text, font=font)
        draw.text((x, y), text, fill="black", font=font)
        gold.append(entry(kind, text, box, row, col, colspan=colspan, rowspan=rowspan))

    if name in ("scan", "mixed"):
        write("Shipment record 0417", 56, 32)
    if name in ("faint-bilingual", "skewed-ledger", "small-decimals"):
        font = (
            ImageFont.load_default(size=19 if name == "small-decimals" else 25)
            if name != "faint-bilingual"
            else font.font_variant(size=25)
        )
        rows = [
            ("Account", "Debit", "Credit"),
            ("00101", "-17.04", "0.00"),
            ("00016", "-0.71", "1,910.20"),
            ("01910", "-17.40", "0.07"),
            ("01001", "-1.74", "19.02"),
        ]
        if name == "faint-bilingual":
            rows[0] = ("品号 Code", "扣款 AUD", "余额")
            rows[2] = ("乙-00016", "-0.71", "1,910.20")
        if name == "small-decimals":
            rows[1] = ("00881", "-0.001", "1.010")
            rows[2] = ("00818", "-0.010", "1.001")
        for i in range(6):
            draw.line((48, 72 + i * 60, 701, 72 + i * 60), fill="black", width=1)
        for x in (48, 264, 480, 701):
            draw.line((x, 72, x, 372), fill="black", width=1)
        for i, row in enumerate(rows):
            for j, text in enumerate(row):
                write(text, (62, 278, 494)[j], 86 + i * 60, i, j)
        if name == "faint-bilingual":
            image = image.point(lambda v: round(156 + v * 0.36))
        if name == "skewed-ledger":
            from math import cos, sin, radians, floor, ceil

            angle = radians(2)
            image = image.rotate(
                2, resample=Image.Resampling.BICUBIC, fillcolor="white"
            )
            cx, cy = SIZE[0] / 2, SIZE[1] / 2
            for obj in gold:
                l, t, r, b = obj["box"]
                corners = [
                    (
                        cx + cos(angle) * (x - cx) + sin(angle) * (y - cy),
                        cy - sin(angle) * (x - cx) + cos(angle) * (y - cy),
                    )
                    for x in (l, r)
                    for y in (t, b)
                ]
                obj["box"] = [
                    floor(min(x for x, y in corners)),
                    floor(min(y for x, y in corners)),
                    ceil(max(x for x, y in corners)),
                    ceil(max(y for x, y in corners)),
                ]
    elif name == "chinese-table":
        for y in (80, 154, 228, 302):
            draw.line((35, y, 730, y), fill="black", width=2)
        for x in (35, 260, 490, 730):
            draw.line((x, 80, x, 302), fill="black", width=2)
        for row, values in enumerate(
            [
                ("编号", "产品", "金额"),
                ("00719", "零件乙", "-38.70"),
                ("00104", "铜管", "210.00"),
            ]
        ):
            for col, text in enumerate(values):
                write(text, (52, 280, 510)[col], 91 + 74 * row, row, col)
    elif name == "row-span":
        for x in (48, 300, 710):
            draw.line((x, 70, x, 310), fill="black", width=2)
        for y, left in ((70, 48), (150, 48), (230, 300), (310, 48)):
            draw.line((left, y, 710, y), fill="black", width=2)
        write("Lot", 65, 90, 0, 0)
        write("Signed amounts", 320, 90, 0, 1)
        write("00701", 65, 184, 1, 0, rowspan=2)
        write("-0.40", 320, 172, 1, 1)
        write("10.04", 320, 252, 2, 1)
    elif name == "scan":
        write("Amount due: -350.09 AUD", 56, 106)
        write("Reference: 00123", 56, 176)
    else:
        y = 120
        for n in range(4):
            draw.line((48, y + n * 78, 704, y + n * 78), fill="black", width=2)
        for x, top in ((48, y), (368, y + 78), (704, y)):
            draw.line((x, top, x, y + 234), fill="black", width=2)
        write("Invoice details", 64, y + 20, 0, 0, 2)
        write("Reference", 64, y + 98, 1, 0)
        write("Amount", 384, y + 98, 1, 1)
        write("00123", 64, y + 176, 2, 0)
        write("-350.09", 384, y + 176, 2, 1)
    if name == "mixed-pdf":
        # A selectable PDF heading above an image-only grid. Rasterize the
        # complete PDF exactly as an image-input fallback would.
        from reportlab.pdfgen.canvas import Canvas
        from reportlab.lib.utils import ImageReader
        import pypdfium2 as pdfium

        buffer = BytesIO()
        pdf = Canvas(buffer, pagesize=SIZE, invariant=1)
        pdf.drawImage(ImageReader(image), 0, 0, *SIZE)
        pdf.setFont("Helvetica", 28)
        pdf.drawString(48, 452, "Service note 0701")
        pdf.save()
        with pdfium.PdfDocument(buffer.getvalue()) as document:
            page = document[0]
            textpage = page.get_textpage()
            assert textpage.get_text_range() == "Service note 0701"
            rectangles = [
                textpage.get_charbox(i) for i in range(textpage.count_chars())
            ]
            box = [
                int(min(b[0] for b in rectangles)),
                int(SIZE[1] - max(b[3] for b in rectangles)),
                int(max(b[2] for b in rectangles)),
                int(SIZE[1] - min(b[1] for b in rectangles)),
            ]
            gold.insert(0, entry("line", "Service note 0701", box))
            image = page.render(scale=1).to_pil().convert("RGB")
    return image, gold


def png(image):
    data = BytesIO()
    image.save(data, "PNG")
    return data.getvalue()
