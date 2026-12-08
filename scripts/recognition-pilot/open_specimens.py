"""Authored borderless holdouts with literal identifiers, signs and repeated values."""

from PIL import Image, ImageDraw, ImageFont

OPEN_CASES = ("freight-reconciliation", "inventory-adjustment")


def make_open_case(name):
    from specimens import SIZE, entry

    if name == "freight-reconciliation":
        xs = (27, 144, 289, 415, 541, 654)
        ys = (57, 111, 169, 225, 290, 350)
        rows = [
            ("Dock", "Route", "Gross", "Tare", "Fee", "Unit"),
            ("00274", "East Bay", "71.60", "17.06", "-0.26", "kg"),
            ("00742", "North", "17.60", "07.16", "+0.62", "kg"),
            ("00427", "West", "61.70", "16.07", "-0.62", "kg"),
            ("00247", "East Bay", "76.10", "10.76", "+0.26", "kg"),
            ("00724", "South", "67.01", "16.70", "0.00", "kg"),
        ]
    elif name == "inventory-adjustment":
        xs = (55, 223, 429, 598)
        ys = (84, 146, 213, 286, 354)
        rows = [
            ("Batch", "Place", "Count", "Variance"),
            ("00061", "River Bend", "10.07", "-1.26"),
            ("00106", "Long Bay", "70.01", "0.00"),
            ("00610", "Long Bay", "17.00", "+1.62"),
            ("00160", "River Bend", "10.70", "-6.21"),
        ]
    else:
        raise ValueError("Unknown authored borderless fixture")
    image = Image.new("RGB", SIZE, "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=23)
    gold = []
    for i, (y, row) in enumerate(zip(ys, rows)):
        for j, (x, value) in enumerate(zip(xs, row)):
            draw.text((x, y), value, font=font, fill="black")
            gold.append(
                entry("cell", value, draw.textbbox((x, y), value, font=font), i, j)
            )
    return image, gold
