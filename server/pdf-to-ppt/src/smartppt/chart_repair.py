"""Patch only a verified missing plot in the PPTX returned by Stirling."""

from collections import Counter
from contextlib import closing
from copy import deepcopy
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZIP_DEFLATED

import pypdfium2 as pdfium
from lxml import etree as ET
from PIL import Image
from pptx import Presentation
from pptx.enum.chart import XL_CHART_TYPE
from pptx.oxml.ns import qn

from . import exported_chart
from .layout import extract_native, merge_native_runs
from .visible_source import visible_runs

REL = "http://schemas.openxmlformats.org/package/2006/relationships"
OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
CT = "http://schemas.openxmlformats.org/package/2006/content-types"
KINDS = {
    XL_CHART_TYPE.COLUMN_CLUSTERED: "bar",
    XL_CHART_TYPE.LINE_MARKERS: "line",
    XL_CHART_TYPE.PIE: "pie",
}


def agrees(answer, spec):
    return (
        isinstance(answer, dict)
        and answer.get("uncertain") is False
        and answer.get("kind") == KINDS[spec["kind"]]
        and answer.get("series") == spec["title"]
        and answer.get("categories") == spec["categories"]
        and answer.get("values") == [str(n) for n in spec["values"]]
    )


def members(slide, spec, height):
    outer = spec["outer"]
    l, b, r, t = outer
    wanted = (l, height - t, r, height - b)
    inside = []
    words = Counter()
    for shape in slide.shapes:
        x, y, w, h = [v.pt for v in (shape.left, shape.top, shape.width, shape.height)]
        bounds = (x, y, x + w, y + h)
        if (
            bounds[2] <= wanted[0]
            or bounds[0] >= wanted[2]
            or bounds[3] <= wanted[1]
            or bounds[1] >= wanted[3]
        ):
            continue
        if exported_chart.contained(bounds, wanted, 1):
            if shape.has_table or shape.has_chart or shape.shape_type == 6:
                return []
            inside.append(shape.shape_id)
            if shape.has_text_frame:
                words.update(shape.text.split())
        elif (
            shape.shape_type == 13
            and shape.rotation == 0
            and not any(
                (shape.crop_top, shape.crop_bottom, shape.crop_left, shape.crop_right)
            )
        ):
            # A full-slide opaque white canvas is common in Stirling output.
            with Image.open(BytesIO(shape.image.blob)) as im:
                if (
                    im.width * im.height > 8_000_000
                    or im.convert("RGB").getextrema() != ((255, 255),) * 3
                ):
                    return []
        else:
            return []
    expected = Counter(
        token for label in spec["labels"] for token in label["text"].split()
    )
    return inside if words == expected else []


def package_chart(original, updates, types, slide, number, spec, ids, height):
    small = Presentation()
    canvas = small.slides.add_slide(small.slide_layouts[6])
    exported_chart.draw(canvas, spec, height, 1, 0, 0)
    stream = BytesIO()
    small.save(stream)
    stream.seek(0)
    slide_name = str(slide.part.partname).lstrip("/")
    relname = str(Path(slide_name).parent / "_rels" / (Path(slide_name).name + ".rels"))
    chart_name = f"ppt/charts/regional-{number}.xml"
    book_name = f"ppt/embeddings/regional-{number}.xlsx"
    chart_rels = f"ppt/charts/_rels/regional-{number}.xml.rels"
    if any(name in original.namelist() for name in (chart_name, book_name, chart_rels)):
        raise ValueError("Conflicting chart package names")
    xml = ET.fromstring(original.read(slide_name))
    tree = xml.find(".//" + qn("p:spTree"))
    rels = (
        ET.fromstring(original.read(relname))
        if relname in original.namelist()
        else ET.Element("{" + REL + "}Relationships", nsmap={None: REL})
    )
    rid = "rIdSmartPDFChart"
    if any(node.get("Id") == rid for node in rels):
        raise ValueError("Duplicate relationship")
    new = deepcopy(canvas.shapes[-1]._element)
    new.find(".//" + qn("p:cNvPr")).set(
        "id", str(max(s.shape_id for s in slide.shapes) + 1)
    )
    new.find(".//" + qn("c:chart")).set(qn("r:id"), rid)
    for node in list(tree):
        props = node.find(".//" + qn("p:cNvPr"))
        if props is not None and int(props.get("id")) in ids:
            tree.remove(node)
    tree.append(new)

    def binary(node):
        return ET.tostring(
            node, encoding="UTF-8", xml_declaration=True, standalone=True
        )

    ET.SubElement(
        rels,
        "{" + REL + "}Relationship",
        Id=rid,
        Type=OFFICE + "chart",
        Target="../charts/" + Path(chart_name).name,
    )
    with ZipFile(stream) as donor:
        rel = ET.fromstring(donor.read("ppt/charts/_rels/chart1.xml.rels"))
        book = next(n for n in donor.namelist() if n.startswith("ppt/embeddings/"))
        rel[0].set("Target", "../embeddings/" + Path(book_name).name)
        updates.update(
            {
                slide_name: binary(xml),
                relname: binary(rels),
                chart_name: donor.read("ppt/charts/chart1.xml"),
                chart_rels: binary(rel),
                book_name: donor.read(book),
            }
        )
    for name, ct in [
        (
            chart_name,
            "application/vnd.openxmlformats-officedocument.drawingml.chart+xml",
        ),
        (
            book_name,
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ),
    ]:
        ET.SubElement(
            types, "{" + CT + "}Override", PartName="/" + name, ContentType=ct
        )


def repair(source, target, *, socket_path=None):
    deck = Presentation(target)
    results = []
    updates = {}
    with ZipFile(target) as original, pdfium.PdfDocument(source) as pdf:
        types = ET.fromstring(original.read("[Content_Types].xml"))
        for i, slide in enumerate(deck.slides):
            with closing(pdf[i]) as page:
                w, h = page.get_size()
                if (
                    abs(w - deck.slide_width.pt) > 0.1
                    or abs(h - deck.slide_height.pt) > 0.1
                    or page.get_rotation()
                    or pdfium.raw.FPDFPage_GetAnnotCount(page) != 0
                    or any(abs(v) > 0.01 for v in page.get_bbox()[:2])
                    or any(s.has_chart for s in slide.shapes)
                ):
                    continue
                objects = list(page.get_objects(max_depth=0))
                if (
                    not objects
                    or len(objects) > 512
                    or any(
                        o.type
                        not in (
                            pdfium.raw.FPDF_PAGEOBJ_PATH,
                            pdfium.raw.FPDF_PAGEOBJ_TEXT,
                        )
                        for o in objects
                    )
                ):
                    continue
                paths = [
                    exported_chart.path(o)
                    for o in objects
                    if o.type == pdfium.raw.FPDF_PAGEOBJ_PATH
                ]
                if not any(
                    p and p.color[3] == 0 and p.kinds == [2, 0, 0, 0, 0] for p in paths
                ):
                    continue
                runs, removed, _ = extract_native(page)
                safe, _ = visible_runs(page, objects, runs, removed)
                spec = exported_chart.identify(
                    page, objects, merge_native_runs(page, safe)
                )
                row = dict(
                    page=i + 1,
                    status="review",
                    message="A possible chart lacks editable data. Check the printed chart.",
                )
                results.append(row)
                if not spec:
                    continue
                ids = members(slide, spec, h)
                if not ids:
                    continue
                if not socket_path:
                    row["message"] = (
                        "Chart data is missing. Cloud recognition was not selected or is unavailable."
                    )
                    continue
                l, b, r, t = spec["outer"]
                scale = min(2, 1200 / max(r - l, t - b))
                # Crop within PDFium so the broker never receives the surrounding slide.
                with closing(
                    page.render(
                        scale=scale, crop=(l, b, w - r, h - t), draw_annots=True
                    )
                ) as bitmap:
                    crop = bitmap.to_pil().convert("RGB").copy()
                from visual_client import read_image, RecognitionUnavailable

                try:
                    answers = read_image("ppt-chart", crop, socket_path=socket_path)
                except RecognitionUnavailable as error:
                    row["message"] = str(error)
                    socket_path = None
                    continue
                if len(answers) != 2 or not all(agrees(a, spec) for a in answers):
                    row["message"] = (
                        "Chart readings could not be confirmed. The original chart appearance was retained."
                    )
                    continue
                package_chart(original, updates, types, slide, i + 1, spec, ids, h)
                row.update(
                    status="recovered",
                    message="Editable chart data recovered. Compare the chart and its labels with the source.",
                )
        if updates:
            updates["[Content_Types].xml"] = ET.tostring(
                types, encoding="UTF-8", xml_declaration=True, standalone=True
            )
            with TemporaryDirectory(dir=Path(target).parent) as scratch:
                temporary = Path(scratch) / "validated.pptx"
                with ZipFile(temporary, "w", compression=ZIP_DEFLATED) as patched:
                    for item in original.infolist():
                        patched.writestr(
                            item,
                            (
                                updates.pop(item.filename)
                                if item.filename in updates
                                else original.read(item)
                            ),
                        )
                    for name, data in updates.items():
                        patched.writestr(name, data)
                check = Presentation(temporary)
                if len(check.slides) != len(deck.slides):
                    raise ValueError("Slide count changed")
                # The outer job owns this unserved partial output until validation completes.
                temporary.replace(target)
    return results
