"""Bind a corroborated sequence of raised callouts to editable Word footnotes."""

from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.opc.constants import CONTENT_TYPE as CT, RELATIONSHIP_TYPE as RT
from docx.opc.packuri import PackURI
from docx.opc.part import XmlPart
from docx.shared import Pt


def bind_notes(doc, groups, page):
    references = {}
    definitions = {}
    all_notes = []
    for spec, paragraphs in groups:
        for paragraph in paragraphs:
            for i, run in enumerate(paragraph.runs):
                if not run.text.isdigit() or not run._r.xpath("w:rPr/w:position"):
                    continue
                number = int(run.text)
                if not 1 <= number <= 999 or str(number) != run.text:
                    return 0
                if (
                    i == 0
                    and paragraph is paragraphs[0]
                    and spec["box"][1] > 0.52 * page.height
                ):
                    if number in definitions:
                        return 0
                    definitions[number] = (run, spec, paragraphs)
                    all_notes.append((number, spec, paragraphs))
                else:
                    if number in references:
                        return 0
                    references[number] = run
    if not definitions or references.keys() != definitions.keys():
        return 0
    ordered = list(definitions)
    if list(references) != ordered or ordered != list(
        range(min(ordered), max(ordered) + 1)
    ):
        return 0
    first = all_notes[0][1]
    last = all_notes[-1][1]["lines"][-1]
    left = first["lines"][0]["x"]
    top = page.height - first["lines"][0]["base"]
    if not any(
        e["orientation"] == "h"
        and abs(e["x0"] - left) < 2
        and 0 < top - e["top"] < 33
        and 15 < e["width"] < page.width * 0.6
        for e in page.edges
    ):
        return 0
    # Candidate note blocks must be complete, adjacent paragraphs at the same
    # left margin. A footer can follow; other text cannot interrupt the notes.
    start = next(i for i, (spec, _) in enumerate(groups) if spec is first)
    if [spec for spec, _ in groups[start : start + len(all_notes)]] != [
        a[1] for a in all_notes
    ]:
        return 0
    for _, spec, _ in all_notes:
        if (
            abs(spec["lines"][0]["x"] - left) > 2
            or spec["lines"][0]["size"] > first["lines"][0]["size"] + 1
        ):
            return 0
    sec = doc.sections[0]
    sec.left_margin = Pt(left)
    sec.right_margin = Pt(left)
    sec.bottom_margin = Pt(max(0, last["base"] - last["size"] * 0.23))
    root = OxmlElement("w:footnotes")
    for n, kind in [(-1, "separator"), (0, "continuationSeparator")]:
        nd = OxmlElement("w:footnote")
        nd.set(qn("w:id"), str(n))
        nd.set(qn("w:type"), kind)
        nd.append(OxmlElement("w:p"))
        root.append(nd)
    previous = None
    for n, spec, paragraphs in all_notes:
        reference = references[n]
        reference.clear()
        anchor = OxmlElement("w:footnoteReference")
        anchor.set(qn("w:id"), str(n))
        reference._r.append(anchor)
        marker = definitions[n][0]
        marker.clear()
        marker._r.append(OxmlElement("w:footnoteRef"))
        note = OxmlElement("w:footnote")
        note.set(qn("w:id"), str(n))
        root.append(note)
        if previous is not None:
            tail, lastline = previous
            gap = (
                lastline["base"]
                - spec["lines"][0]["base"]
                - paragraphs[0].paragraph_format.line_spacing.pt
            )
            tail.paragraph_format.space_after = Pt(max(0, gap))
        offset = 0
        for paragraph in paragraphs:
            count = 1 + len(paragraph._p.xpath(".//w:br"))
            firstline = spec["lines"][offset]
            paragraph.paragraph_format.left_indent = Pt(max(0, firstline["x"] - left))
            if offset:
                advance = spec["lines"][offset - 1]["base"] - firstline["base"]
                paragraph.paragraph_format.space_before = Pt(
                    max(0, advance - paragraph.paragraph_format.line_spacing.pt)
                )
            for frame in paragraph._p.xpath("w:pPr/w:framePr"):
                frame.getparent().remove(frame)
            note.append(paragraph._p)
            offset += count
        previous = (paragraphs[-1], spec["lines"][-1])
    xml = XmlPart(
        PackURI("/word/footnotes.xml"), CT.WML_FOOTNOTES, root, doc.part.package
    )
    doc.part.relate_to(xml, RT.FOOTNOTES)
    config = OxmlElement("w:footnotePr")
    start = OxmlElement("w:numStart")
    start.set(qn("w:val"), str(ordered[0]))
    config.append(start)
    sec._sectPr.insert(0, config)
    return len(ordered)
