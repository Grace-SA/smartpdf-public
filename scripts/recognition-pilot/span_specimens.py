"""Authored merged-grid holdouts. Only the rendered page and crop leave the pilot."""

from PIL import Image, ImageDraw, ImageFont

SPAN_CASES = (
    "shipping-batches",
    "labor-hours",
    "warehouse-movement",
    "customs-ledger",
    "dispatch-totals",
)


def make_span_case(name):
    from specimens import SIZE, entry

    scenarios = {
        "shipping-batches": (
            (50, 235, 395, 555, 714),
            (67, 130, 194, 271, 353),
            [
                (0, 0, 2, 1, "Batch"),
                (0, 1, 1, 3, "Crate weights"),
                (1, 1, 1, 1, "North"),
                (1, 2, 1, 1, "West"),
                (1, 3, 1, 1, "Net"),
                (2, 0, 1, 1, "00928"),
                (2, 1, 1, 1, "81.05"),
                (2, 2, 1, 1, "7.09"),
                (2, 3, 1, 1, "-0.82"),
                (3, 0, 1, 1, "09280"),
                (3, 1, 1, 1, "18.50"),
                (3, 2, 1, 1, "9.70"),
                (3, 3, 1, 1, "+0.28"),
            ],
        ),
        "labor-hours": (
            (78, 255, 425, 683),
            (45, 120, 210, 291, 368, 447),
            [
                (0, 0, 1, 3, "Workshop hours"),
                (1, 0, 1, 1, "Team"),
                (1, 1, 1, 1, "Shift"),
                (1, 2, 1, 1, "Hours"),
                (2, 0, 2, 1, "Indigo"),
                (2, 1, 1, 1, "Early"),
                (2, 2, 1, 1, "06.18"),
                (3, 1, 1, 1, "Late"),
                (3, 2, 1, 1, "08.16"),
                (4, 0, 1, 2, "Balance"),
                (4, 2, 1, 1, "-1.98"),
            ],
        ),
        "dispatch-totals": (
            (43, 209, 408, 566, 724),
            (81, 152, 229, 303, 387),
            [
                (0, 0, 2, 1, "Load"),
                (0, 1, 1, 3, "Dispatch"),
                (1, 1, 1, 1, "Port"),
                (1, 2, 1, 1, "East"),
                (1, 3, 1, 1, "West"),
                (2, 0, 1, 1, "00724"),
                (2, 1, 1, 1, "West Bay"),
                (2, 2, 1, 1, "37.26"),
                (2, 3, 1, 1, "64.83"),
                (3, 0, 1, 1, "00427"),
                (3, 1, 1, 1, "North Bay"),
                (3, 2, 1, 1, "73.62"),
                (3, 3, 1, 1, "46.38"),
            ],
        ),
        "customs-ledger": (
            (68, 245, 416, 685),
            (63, 125, 203, 274, 345, 423),
            [
                (0, 0, 1, 2, "Depot list"),
                (0, 2, 2, 1, "Net"),
                (1, 0, 1, 1, "Ref"),
                (1, 1, 1, 1, "Item"),
                (2, 0, 1, 1, "00538"),
                (2, 1, 1, 1, "Paper"),
                (2, 2, 1, 1, "-31.48"),
                (3, 0, 1, 1, "00835"),
                (3, 1, 1, 1, "Clay"),
                (3, 2, 1, 1, "83.14"),
                (4, 0, 1, 2, "Total"),
                (4, 2, 1, 1, "51.66"),
            ],
        ),
        "warehouse-movement": (
            (32, 188, 370, 541, 727),
            (96, 164, 231, 302, 388),
            [
                (0, 0, 1, 2, "Stock card"),
                (0, 2, 1, 2, "Movement"),
                (1, 0, 1, 1, "Lot"),
                (1, 1, 1, 1, "Class"),
                (1, 2, 1, 1, "In"),
                (1, 3, 1, 1, "Out"),
                (2, 0, 1, 1, "00137"),
                (2, 1, 2, 1, "Glass"),
                (2, 2, 1, 1, "14.08"),
                (2, 3, 1, 1, "0.61"),
                (3, 0, 1, 1, "00317"),
                (3, 2, 1, 1, "41.80"),
                (3, 3, 1, 1, "6.10"),
            ],
        ),
    }
    xs, ys, cells = scenarios[name]
    image = Image.new("RGB", SIZE, "white")
    draw = ImageDraw.Draw(image)
    gold = []
    font = ImageFont.load_default(size=26)
    for r, c, rs, cs, text in cells:
        draw.rectangle((xs[c], ys[r], xs[c + cs], ys[r + rs]), outline="black", width=2)
        xy = xs[c] + 11, ys[r] + 13
        draw.text(xy, text, font=font, fill="black")
        gold.append(
            entry("cell", text, draw.textbbox(xy, text, font=font), r, c, rs, cs)
        )
    return image, gold
