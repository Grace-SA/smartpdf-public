"""Preserve thin, horizontal printed rules on an otherwise verified prose page."""

from pathlib import Path
from contextlib import closing
import math
import pypdfium2 as pdfium
from PIL import Image, ImageChops, ImageDraw
from tempfile import TemporaryDirectory

from docx import Document
from docx.oxml import OxmlElement
from lxml import etree
import pdfplumber
from pypdf import PdfReader, PdfWriter

from verified_prose import convert_prose

VML = "urn:schemas-microsoft-com:vml"


def rule_rects(page):
    if page.images or page.curves:
        return []
    result = []
    for obj in [*page.lines, *page.rects]:
        if obj["object_type"] == "line":
            thickness = obj["linewidth"]
            if (
                not obj["stroke"]
                or obj["fill"]
                or obj["height"] > 0.02
                or obj["dash"] not in (None, ([], 0))
                or obj["stroking_color"] not in (0, (0,), (0, 0, 0))
            ):
                return []
            top = obj["top"] - thickness / 2
        else:
            if (
                obj["stroke"]
                or not obj["fill"]
                or obj["non_stroking_color"] not in (0, (0,), (0, 0, 0))
            ):
                return []
            thickness, top = obj["height"], obj["top"]
        if not (
            0.125 <= thickness <= 3
            and obj["width"] >= 8
            and 0 <= top < top + thickness <= page.height
            and 0 <= obj["x0"] < obj["x1"] <= page.width
        ):
            return []
        result.append((obj["x0"], top, obj["width"], thickness))
    return result


def corroborated_rules(source, plain, rects, glyphs, page_height):
    def raster(path):
        with (
            pdfium.PdfDocument(path) as doc,
            closing(doc[0]) as page,
            closing(page.render(scale=2)) as bitmap,
        ):
            return bitmap.to_pil().convert("RGB")

    full, text = raster(source), raster(plain)
    if full.size != text.size:
        return False
    allowed = Image.new("L", full.size)
    draw = ImageDraw.Draw(allowed)
    for x, y, w, h in rects:
        box = (
            math.floor(2 * x),
            math.floor(2 * y),
            math.ceil(2 * (x + w)),
            math.ceil(2 * (y + h)),
        )
        region = full.crop(box).convert("L")
        if region.getextrema()[0] > 140:
            return False
        # Removing the line must never uncover original text underneath it.
        inner = (
            math.ceil(2 * x),
            round(2 * (y + h / 2) - 0.5),
            math.floor(2 * (x + w)),
            round(2 * (y + h / 2) - 0.5) + 1,
        )
        if text.crop(inner).convert("L").getextrema()[0] < 180:
            # An underline can touch a descender below its baseline. Rule out
            # a bar drawn through a character or over a hidden line of text.
            intersecting = [
                g
                for g in glyphs
                if g["text"].strip()
                and g["x0"] < x + w
                and g["x1"] > x
                and g["top"] < y + h
                and g["bottom"] > y
            ]
            if (
                not intersecting
                or h > 1
                or any(
                    not g["upright"]
                    or not 0.25
                    <= y - (page_height - g["matrix"][5])
                    <= 0.25 * g["size"]
                    for g in intersecting
                )
            ):
                return False
        draw.rectangle((box[0] - 1, box[1] - 1, box[2] + 1, box[3] + 1), fill=255)
    diff = ImageChops.difference(full, text)
    diff.paste((0, 0, 0), mask=allowed)
    return diff.getbbox() is None


def add_rule(run, rect):
    x, y, w, h = rect
    picture = OxmlElement("w:pict")
    shape = etree.SubElement(picture, "{" + VML + "}rect", nsmap={"v": VML})
    shape.set(
        "style",
        f"position:absolute;margin-left:{x:.3f}pt;margin-top:{y:.3f}pt;width:{w:.3f}pt;height:{h:.3f}pt;z-index:-1;mso-position-horizontal-relative:page;mso-position-vertical-relative:page",
    )
    shape.set("fillcolor", "#000000")
    shape.set("stroked", "f")
    run._r.append(picture)


def convert_rules(source, destination, temporary, cancel):
    reader = PdfReader(source, strict=True)
    if len(reader.pages) != 1 or any(
        k in reader.trailer["/Root"]
        for k in ("/AcroForm", "/AA", "/OCProperties", "/OpenAction", "/Names")
    ):
        return None
    original = reader.pages[0]
    if original.get("/Annots") or original.get("/AA") or original.get("/Rotate", 0):
        return None
    with pdfplumber.open(source) as pages:
        rects = rule_rects(pages.pages[0])
        glyphs = pages.pages[0].chars
        height = pages.pages[0].height
    if not 1 <= len(rects) <= 32:
        return None
    writer = PdfWriter()
    page = writer.add_page(original)
    stream = page.get_contents()
    paints = {b"S", b"f", b"f*"}
    if sum(op in paints for _, op in stream.operations) != len(rects) or any(
        op in {b"Do", b"W", b"W*", b"B", b"B*", b"b", b"b*", b"BI", b"sh", b"s", b"F"}
        for _, op in stream.operations
    ):
        return None
    stream.operations = [
        ([], b"n") if op in paints else (args, op) for args, op in stream.operations
    ]
    page.replace_contents(stream)
    with TemporaryDirectory(dir=temporary) as tmp:
        folder = Path(tmp)
        plain = folder / "text.pdf"
        output = folder / "text.docx"
        writer.write(plain)
        if not corroborated_rules(source, plain, rects, glyphs, height):
            return None
        report = convert_prose(plain, output, folder, cancel)
        doc = Document(output)
        for rect in rects:
            add_rule(doc.paragraphs[0].add_run(), rect)
        doc.save(destination)
        report["engine"] = "verified-prose-rules"
        report["warnings"] = [
            "Native layout review copy. Compare line widths, underlining and page layout with the printed source."
        ]
        return report
