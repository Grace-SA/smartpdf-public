"""Transmit only displayed pixels to the separate, opt-in recognition service."""

import base64
from contextlib import closing
from io import BytesIO
import json
import math
import os
import socket

from PIL import Image, ImageDraw
from visual_layout import assemble, printed_grid, scan_plan


class RecognitionUnavailable(ValueError):
    pass


def read_image(mode, image, count=0, *, socket_path=None):
    raw = BytesIO()
    image.save(raw, format="PNG")
    if raw.tell() > 3_000_000:
        raise RecognitionUnavailable("Image exceeds the visual recognition limit.")
    msg = dict(mode=mode, count=count, image=base64.b64encode(raw.getvalue()).decode())
    try:
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(105)
            client.connect(socket_path or os.environ["PDF_EXCEL_AI_SOCKET"])
            client.sendall(json.dumps(msg).encode() + b"\n")
            with client.makefile("rb") as stream:
                reply = json.loads(stream.readline(750_001))
        if reply.get("reason") == "credit":
            raise RecognitionUnavailable(
                "The AI allowance or provider credit is unavailable. Local conversion is still available."
            )
        if not isinstance(reply.get("answers"), list) or len(reply["answers"]) != 2:
            raise ValueError("Recognition was unavailable")
        return reply["answers"]
    except RecognitionUnavailable:
        raise
    except (ValueError, OSError, KeyError) as error:
        raise RecognitionUnavailable(
            "Cloud recognition is unavailable. Local conversion is still available."
        ) from error


def rendered(native, maximum_scale):
    w, h = native.get_size()
    scale = min(maximum_scale, math.sqrt(6_000_000 / (w * h)))
    with closing(native.render(scale=scale, draw_annots=True)) as bmp:
        return bmp.to_pil().convert("RGB"), scale


def examine_grid(native, table, visible_native):
    image, scale = rendered(native, 3)
    x = table["bbox"][0]
    y = table["bbox"][1]
    xs = [x]
    ys = [y]
    for width in table["widths"]:
        xs.append(xs[-1] + width)
    for height in table["heights"]:
        ys.append(ys[-1] + height)
    batch = []
    used = False

    def read_batch():
        width = 452
        height = max(im.height for _, im in batch) + 10
        panel = Image.new("RGB", (2 * width, ((len(batch) + 1) // 2) * height), "white")
        draw = ImageDraw.Draw(panel)
        for i, (_, crop) in enumerate(batch):
            x = (i % 2) * width
            y = (i // 2) * height
            draw.text((x + 2, y + 2), str(i + 1), fill="blue")
            panel.paste(crop, (x + 37, y + 2))
        answers = read_image("cells", panel, len(batch))
        values = [v.get("values", []) for v in answers]
        for i, (cell, _) in enumerate(batch):
            original = cell["text"]
            if all(
                len(v) == len(batch) and isinstance(v[i], str) and len(v[i]) <= 32767
                for v in values
            ):
                a, b = (v[i] for v in values)
                if a == b and a.strip() and "[unreadable]" not in a.lower():
                    cell["text"] = a
                    if not visible_native or "".join(a.split()) != "".join(
                        original.split()
                    ):
                        cell["review"] = (
                            "Visual reading. Confirm this cell against the printed source."
                        )
                    continue
                if a == b == "" and not original:
                    cell["review"] = (
                        "There are printed marks in this cell. Confirm that it is empty."
                    )
                    continue
            cell["review"] = (
                "The two readings could not confirm this value. Check the original."
            )
            if not visible_native:
                cell["text"] = ""
        batch.clear()

    for c in table["cells"]:
        i, j = c["r"], c["c"]
        box = (
            math.ceil((xs[j] + 0.65) * scale),
            math.ceil((ys[i] + 0.65) * scale),
            math.floor((xs[j + c["cs"]] - 0.65) * scale),
            math.floor((ys[i + c["rs"]] - 0.65) * scale),
        )
        if box[0] >= box[2] or box[1] >= box[3]:
            c["review"] = "The printed cell is too narrow to verify."
            continue
        crop = image.crop(box)
        if not c["text"] and crop.convert("L").getextrema()[0] >= 200:
            continue
        if crop.height > crop.width * 2.4:
            crop = crop.transpose(Image.Transpose.ROTATE_270)
        crop.thumbnail((400, 135))
        batch.append((c, crop))
        if len(batch) == 24:
            read_batch()
            used = True
    if batch:
        read_batch()
        used = True
    return used


def read_scan(native):
    from raster_grid import raster_grid

    image, scale = rendered(native, 2)
    try:
        grid = raster_grid(image, scale)
    except ValueError:
        # Thick rules in a low-resolution original can span too many pixels at 2x.
        smaller, smaller_scale = rendered(native, 1)
        try:
            grid = raster_grid(smaller, smaller_scale)
        except ValueError:
            grid = None
    if grid:
        examine_grid(native, grid, False)
        if any(c["text"] for c in grid["cells"]):
            return grid
        return None
    try:
        mask, bands, tiles = scan_plan(image)
    except ValueError:
        return None
    responses = [[], []]
    for tile in tiles:
        pair = read_image("rows", tile)
        for i, response in enumerate(pair):
            if response.get("uncertain") is not False:
                return None
            responses[i].append(response)
    if responses[0] != responses[1]:
        return None
    try:
        if len(tiles) == 1:
            grid = printed_grid(image, responses[0][0], native.get_size())
            if grid is not None:
                return grid
        return assemble(responses[0], mask, bands, native.get_size())
    except (ValueError, IndexError, KeyError, TypeError):
        return None
