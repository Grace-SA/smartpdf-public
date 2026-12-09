from io import BytesIO
from zipfile import ZipFile

from fastapi.testclient import TestClient
from pptx import Presentation
from pptx.enum.chart import XL_CHART_TYPE
from pptx.util import Inches
import pytest

from smartppt.api import create_app
from smartppt.chart_repair import agrees, package_chart
from lxml import etree as ET


def test_stirling_cloud_requires_checkbox_on_each_upload(settings, pdf_file):
    settings.stirling_url = "http://127.0.0.1:8766"
    app = create_app(settings)
    with TestClient(app) as client:
        args = dict(
            content=pdf_file.read_bytes(), headers={"Content-Type": "application/pdf"}
        )
        assert client.post("/api/jobs?cloud=true", **args).status_code == 422
        settings.recognition_socket = "/isolated/candidate.sock"
        assert client.get("/api/capabilities").json()["cloud_provider"] == "OpenAI"
        assert (
            client.post("/api/jobs?mode=preserve&cloud=true", **args).status_code == 422
        )
        for enabled in (True, False):
            result = client.post(
                "/api/jobs" + ("?cloud=true" if enabled else ""), **args
            )
            assert result.status_code == 202
            job = result.json()
            assert bool(app.state.store.get(job["id"])["cloud_consent"]) == enabled
            client.delete(
                "/api/jobs/" + job["id"],
                headers={"Authorization": "Bearer " + job["token"]},
            )


@pytest.mark.parametrize(
    "kind,code",
    [
        (XL_CHART_TYPE.COLUMN_CLUSTERED, "bar"),
        (XL_CHART_TYPE.LINE_MARKERS, "line"),
        (XL_CHART_TYPE.PIE, "pie"),
    ],
)
def test_chart_patch_preserves_other_page_and_category_workbook(tmp_path, kind, code):
    from smartppt.chart_repair import members

    base = Presentation()
    base.slides.add_slide(base.slide_layouts[6])
    sl = base.slides.add_slide(base.slide_layouts[6])
    label = sl.shapes.add_textbox(Inches(1), Inches(2), Inches(1), Inches(0.3))
    label.text = "North"
    spec = dict(
        kind=kind,
        title="Deliveries",
        categories=["North", "West", "South"],
        values=[7, 13, 5],
        colors=[(19, 75, 125)] * 3,
        axis=(0, 15, 5),
        first_angle=0,
        outer=(50, 90, 500, 420),
        labels=[dict(text="North")],
    )
    answer = dict(
        kind=code,
        series="Deliveries",
        categories=spec["categories"],
        values=["7", "13", "5"],
        uncertain=False,
    )
    assert agrees(answer, spec)
    for change in [
        dict(uncertain=True),
        dict(values=["07", "13", "5"]),
        dict(categories=["West", "North", "South"]),
    ]:
        assert not agrees({**answer, **change}, spec)
    assert members(sl, spec, 540) == [label.shape_id]
    extra = sl.shapes.add_textbox(Inches(2), Inches(2), Inches(1), Inches(0.3))
    extra.text = "Keep this note"
    assert members(sl, spec, 540) == []
    extra._element.getparent().remove(extra._element)
    stream = BytesIO()
    base.save(stream)
    stream.seek(0)
    with ZipFile(stream) as z:
        updates = {}
        types = ET.fromstring(z.read("[Content_Types].xml"))
        package_chart(z, updates, types, sl, 2, spec, [label.shape_id], 540)
        assert "ppt/slides/slide1.xml" not in updates
        copied = tmp_path / "checked.pptx"
        updates["[Content_Types].xml"] = ET.tostring(types)
        with ZipFile(copied, "w") as out:
            for n in z.namelist():
                out.writestr(n, updates.pop(n, z.read(n)))
            for n, v in updates.items():
                out.writestr(n, v)
    chart = Presentation(copied).slides[1].shapes[-1].chart
    assert chart.chart_type == kind and list(chart.series[0].values) == spec["values"]
    with ZipFile(copied) as z:
        with ZipFile(BytesIO(z.read("ppt/embeddings/regional-2.xlsx"))) as book:
            ns = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
            strings = ET.fromstring(book.read("xl/sharedStrings.xml")).xpath(
                "//s:si/s:t/text()", namespaces=ns
            )
            sheet = ET.fromstring(book.read("xl/worksheets/sheet1.xml"))
            cells = {}
            for cell in sheet.xpath("//s:c", namespaces=ns):
                value = cell.find("s:v", ns).text
                cells[cell.get("r")] = (
                    strings[int(value)] if cell.get("t") == "s" else int(value)
                )
            assert cells == dict(
                B1="Deliveries", A2="North", B2=7, A3="West", B3=13, A4="South", B4=5
            )
