from unittest.mock import patch

from pptx import Presentation

from smartppt.config import ConversionError
from smartppt.forward_fonts import FAMILY, fit_forward_fonts, select_regions
from smartppt.layout import add_text


def sample(tmp_path):
    p = Presentation()
    slide = p.slides.add_slide(p.slide_layouts[6])
    add_text(slide, "合计 -0.40", 10, 20, 150, 30, 18, "SmartPDF Sans100")
    add_text(slide, "Leave unchanged", 15, 70, 240, 30, 18, "Arial")
    path = tmp_path / "original.pptx"
    p.save(path)
    target = {
        "shape": 0,
        "bbox": [10, 20, 110, 45],
        "quad": [[10, 20], [110, 20], [110, 45], [10, 45]],
    }
    return path, {
        "pages": [{"page": 1, "route": "paddle-ocr", "ink_targets": [target]}]
    }


def test_only_measured_eligible_faces_are_substituted(tmp_path):
    path, report = sample(tmp_path)
    p = Presentation(path)
    assert select_regions(p, report) == {0: report["pages"][0]["ink_targets"]}
    text, other = list(p.slides[0].shapes)
    assert text.text == "合计 -0.40"
    assert text.text_frame.paragraphs[0].runs[0].font.name == FAMILY
    assert other.text_frame.paragraphs[0].runs[0].font.name == "Arial"
    report["pages"][0]["route"] = "preserve"
    assert not select_regions(Presentation(path), report)


def test_rejected_renderer_preserves_original_bytes(tmp_path, settings):
    path, report = sample(tmp_path)
    original = path.read_bytes()
    with patch(
        "smartppt.forward_fonts.render_presentations",
        side_effect=ConversionError("layout_render_failed"),
    ):
        outcome = fit_forward_fonts(tmp_path / "source.pdf", path, report, settings)
    assert outcome == {"accepted": False, "reason": "layout_render_failed"}
    assert path.read_bytes() == original
