"""Fit measured OCR text to the resident Noto face on the forward PDF renderer."""

from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import shutil

from pptx import Presentation
from pypdf import PdfReader
import pypdfium2 as pdfium

from .config import ConversionError
from .ocr_fit import fit_local, observed_boxes, raster_bounds, refinement_tolerance
from .render_gate import accept_candidate, metric, render_presentations

FAMILY = "Noto Sans CJK SC"
POSTSCRIPT = "NotoSansCJKsc-Regular"


def select_regions(prs, report):
    selected = {}
    for item in report.get("pages", []):
        if item.get("route") != "paddle-ocr":
            continue
        index = item["page"] - 1
        slide = prs.slides[index]
        for row in item.get("ink_targets", []):
            shape = slide.shapes[row["shape"]]
            if not shape.has_text_frame or len(shape.text_frame.paragraphs) != 1:
                continue
            runs = shape.text_frame.paragraphs[0].runs
            if len(runs) != 1 or runs[0].font.name not in {
                "SmartPDF Sans100",
                "Noto Sans SC",
            }:
                continue
            run = runs[0]
            if (
                not row.get("quad")
                or run.font.bold
                or run.font.italic
                or not run.font.size
            ):
                continue
            run.font.name = FAMILY
            for element in run._r.xpath(".//a:ea | .//a:cs"):
                element.set("typeface", FAMILY)
            selected.setdefault(index, []).append(row)
    return selected


def measure(pdf, prs, selected):
    result = {}
    with pdfium.PdfDocument(pdf) as doc, Path(pdf).open("rb") as stream:
        reader = PdfReader(stream)
        for index, rows in selected.items():
            resources = reader.pages[index]["/Resources"].get("/Font", {})
            if hasattr(resources, "get_object"):
                resources = resources.get_object()
            fonts = [
                str(ref.get_object().get("/BaseFont", "")).split("+")[-1].lstrip("/")
                for ref in resources.values()
            ]
            if POSTSCRIPT not in fonts:
                raise ConversionError("forward_font_unavailable")
            slide = prs.slides[index]
            with closing(doc[index]) as page:
                observed = observed_boxes(page, slide, rows)
                bounds = raster_bounds(page, slide, rows, observed)
            if len(bounds) != len(rows):
                raise ConversionError("forward_font_measurement_incomplete")
            result[index] = bounds
    return result


def fit_forward_fonts(source, target, report, settings):
    prs = Presentation(target)
    selected = select_regions(prs, report)
    if not selected:
        return {"accepted": False, "reason": "no_eligible_regions"}
    try:
        with TemporaryDirectory(
            prefix="smartppt-forward-faces-", dir=Path(source).parent
        ) as tmp:
            folder = Path(tmp)
            original = folder / "original.pptx"
            shutil.copyfile(target, original)
            substitute = folder / "substitute.pptx"
            prs.save(substitute)
            before, measured = render_presentations(
                [original, substitute], folder, settings
            )
            for index, regions in measure(measured, prs, selected).items():
                for shape_id, (desired, actual) in regions.items():
                    fit_local(prs.slides[index].shapes[shape_id], desired, actual)
            fitted = folder / "fitted.pptx"
            prs.save(fitted)
            rendered = render_presentations([fitted], folder, settings)[0]
            final = measure(rendered, prs, selected)
            scores = {}
            for index, rows in selected.items():
                for row in rows:
                    n = row["shape"]
                    tolerance = refinement_tolerance(prs.slides[index].shapes[n], row)
                    if max(abs(x - y) for x, y in zip(*final[index][n])) > tolerance:
                        raise ConversionError("forward_font_geometry_rejected")
                previous = metric(source, before, index)
                current = metric(source, rendered, index)
                if not accept_candidate(previous, current):
                    raise ConversionError("forward_font_render_rejected")
                scores[str(index + 1)] = {"baseline": previous, "candidate": current}
            fitted.replace(target)
            return {
                "accepted": True,
                "family": FAMILY,
                "scores": scores,
                "regions": sum(len(rows) for rows in selected.values()),
            }
    except ConversionError as error:
        return {"accepted": False, "reason": error.code}
