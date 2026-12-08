"""Place a verified ruled table in an editable Word table using printed coordinates."""

from math import isfinite
from docx import Document
from docx.enum.table import WD_ROW_HEIGHT_RULE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt
from exporter import mark
from model import Rejected


def element(tag, **attributes):
    node = OxmlElement("w:" + tag)
    for key, value in attributes.items():
        node.set(qn("w:" + key), str(value))
    return node


def write_verified_table(
    page_width, page_height, xs, ys, cells, border_pt, destination, *, heading=None, footer=None
):
    """Coordinates are points from the top left of a single source page.

    Each cell supplies its independently confirmed text, font and baseline.
    A partial grid cannot be emitted as an apparently complete table.
    """
    if not (72 <= page_width <= 1584 and 72 <= page_height <= 1584):
        raise Rejected("The table page dimensions could not be confirmed.")
    for edges, extent, limit in [(xs, page_width, 64), (ys, page_height, 200)]:
        if not (
            3 <= len(edges) <= limit + 1
            and 0 <= edges[0] < edges[-1] <= extent
            and all(isfinite(v) for v in edges)
            and all(a < b for a, b in zip(edges, edges[1:]))
        ):
            raise Rejected("The printed grid has unsupported boundaries.")
    rows, columns = len(ys) - 1, len(xs) - 1
    if len(cells) != rows * columns or not 0.125 <= border_pt <= 4:
        raise Rejected("The printed table geometry is incomplete.")
    doc = Document()
    for key, rel in list(doc.part.package.rels.items()):
        if rel.reltype.endswith("/thumbnail"):
            del doc.part.package.rels[key]
    doc.core_properties.author = doc.core_properties.last_modified_by = "Smart PDF"
    section = doc.sections[0]
    section.page_width, section.page_height = Pt(page_width), Pt(page_height)
    section.header_distance = section.footer_distance = Pt(0)
    section.top_margin, section.left_margin = Pt(ys[0]), Pt(xs[0])
    section.bottom_margin = section.right_margin = Pt(0)
    if heading or footer:
        section.left_margin = Pt(0)

    def context_line(line, previous_bottom):
        paragraph = doc.add_paragraph()
        fmt = paragraph.paragraph_format
        fmt.left_indent = Pt(line["x"])
        size = line["size"]
        fmt.line_spacing = Pt(size * 1.2)
        fmt.space_before = Pt(max(0, line["baseline"] - size * 0.97 - previous_bottom))
        fmt.space_after = Pt(0)
        fmt.keep_with_next = fmt.widow_control = False
        run = paragraph.add_run(line["text"])
        run.font.name, run.font.size = line["family"], Pt(size)
        run.bold, run.italic = line["bold"], line.get("italic", False)
        return paragraph

    if heading:
        section.top_margin = Pt(0)
        paragraph = context_line(heading, 0)
        gap = ys[0] - heading["baseline"] - heading["size"] * 0.23
        if gap < 0:
            raise Rejected("The heading overlaps the printed grid.")
        paragraph.paragraph_format.space_after = Pt(gap)
    table = doc.add_table(rows, columns)
    table.autofit = False
    for j, column in enumerate(table.columns):
        column.width = Pt(xs[j + 1] - xs[j])
        for cell in column.cells:
            cell.width = column.width
    properties = table._tbl.tblPr
    borders = element("tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        borders.append(
            element(edge, val="single", sz=round(border_pt * 8), color="000000")
        )
    properties.append(borders)
    # Word uses the first cell's text inset when positioning a left-aligned table.
    properties.append(
        element("tblInd", w=round((cells[0]["x"] - section.left_margin.pt) * 20), type="dxa")
    )
    for i, row in enumerate(table.rows):
        row.height, row.height_rule = Pt(ys[i + 1] - ys[i]), WD_ROW_HEIGHT_RULE.EXACTLY
        for j, cell in enumerate(row.cells):
            data = cells[i * columns + j]
            x, baseline, size = data["x"], data["baseline"], data["size"]
            if (
                not xs[j] <= x < xs[j + 1]
                or not ys[i] < baseline < ys[i + 1]
                or not 6 <= size <= 52
                or not isinstance(data["text"], str)
            ):
                raise Rejected("Text is outside its printed cell.")
            margin = element("tcMar")
            cell._tc.get_or_add_tcPr().append(margin)
            for edge, points in [
                ("top", max(0, baseline - ys[i] - 0.97 * size)),
                ("left", x - xs[j]),
                ("right", 0),
                ("bottom", 0),
            ]:
                margin.append(element(edge, w=round(points * 20), type="dxa"))
            paragraph = cell.paragraphs[0]
            fmt = paragraph.paragraph_format
            fmt.space_before = fmt.space_after = Pt(0)
            fmt.line_spacing, fmt.widow_control = Pt(1.2 * size), False
            run = paragraph.add_run(data["text"])
            run.font.name, run.font.size, run.bold = (
                data["family"],
                Pt(size),
                data["bold"],
            )
    if footer:
        context_line(footer, ys[-1])
    mark(doc.paragraphs[0] if heading else table.cell(0, 0).paragraphs[0], 0)
    # Microsoft Word materializes this final paragraph on save.
    end = doc.add_paragraph().paragraph_format
    end.space_after, end.line_spacing = Pt(0), Pt(1)
    doc.save(destination)
