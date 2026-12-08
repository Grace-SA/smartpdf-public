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


def body_columns(groups, page, rules):
    """Infer extra columns only from aligned blocks spanning most of their text column."""
    origins = []
    for spec, _ in groups:
        left, top, right, bottom = spec["box"]
        if (len(spec["lines"]) < 3 or not 0.19*page.width <= right-left <= 0.49*page.width
                or top >= min(r[1] for r in rules) or bottom <= 0.12*page.height):
            continue
        origins.append(left)
    clusters = []
    for x in sorted(origins):
        if not clusters or x-clusters[-1][0] > 15:
            clusters.append([])
        clusters[-1].append(x)
    starts = [min(c) for c in clusters]
    if (len(starts) in (2, 3)
            and all(any(abs(x-start) <= 15 for start in starts) for x,_ in rules)
            and all(0.70*page.width/len(starts) <= b-a <= 1.10*page.width/len(starts)
                    for a,b in zip(starts, starts[1:]))):
        return len(starts)
    return len(rules)


def column_note_plan(groups, page):
    """Match raised numbers above and below independent column separator rules."""
    rules = sorted({
        (e["x0"], e["top"]) for e in page.edges
        if e["orientation"] == "h" and 16 <= e["width"] <= page.width * 0.24
        and page.height * 0.42 < e["top"] < page.height * 0.94
    })
    if not rules or any(r[0] - l[0] < 60 for l, r in zip(rules, rules[1:])):
        return None
    columns = body_columns(groups, page, rules)
    if columns < 2:
        return None
    refs, notes = {}, {}
    previous = None
    for spec, paras in groups:
        first = spec["lines"][0]
        matches = [rule for rule in rules if -3 <= first["x"] - rule[0] <= 14]
        below = len(matches) == 1 and spec["box"][1] >= matches[0][1] - 1
        raised = [r for p in paras for r in p.runs
                  if r.text.isdecimal() and r._r.xpath("w:rPr/w:position")]
        if spec.get("adjusted") and not spec.get("verified_note_marks"):
            return None
        if below:
            if raised:
                if len(raised) != 1 or paras[0].runs[0]._r is not raised[0]._r:
                    return None
                n = int(raised[0].text)
                if n in notes or not 1 <= n <= 999:
                    return None
                notes[n] = (raised[0], list(paras), first["size"])
                previous = n
            elif previous is not None and abs(notes[previous][2] - first["size"]) < 0.4:
                # Continuation below the rule in the next column, before its first note.
                notes[previous][1].extend(paras)
            elif previous is None and matches[0] == rules[0]:
                # An unnumbered continuation from a previous page stays editable
                # in its source section. Never assign it to the next definition.
                continue
            else:
                return None
        else:
            for r in raised:
                n = int(r.text)
                if n in refs or not 1 <= n <= 999:
                    return None
                refs[n] = r
    if not notes or list(refs) != list(notes) or list(notes) != list(range(min(notes), max(notes) + 1)):
        return None
    return refs, notes, columns


def reflow_column_notes(doc, plan):
    """Use flowing paragraphs so Word has room for real, editable page-bottom notes."""
    refs, notes, columns = plan
    root = OxmlElement("w:footnotes")
    for n, kind in [(-1, "separator"), (0, "continuationSeparator")]:
        note = OxmlElement("w:footnote")
        note.set(qn("w:id"), str(n))
        note.set(qn("w:type"), kind)
        note.append(OxmlElement("w:p"))
        root.append(note)
    for para in doc.paragraphs:
        props = para._p.pPr
        if props is not None:
            para._p.remove(props)
        para.paragraph_format.space_before = para.paragraph_format.space_after = Pt(0)
        para.paragraph_format.line_spacing = 1.0
        para.paragraph_format.widow_control = False
        # A soft break encodes a printed column's line ending. Leave the words
        # and their formatting intact and let Word wrap them to its columns.
        for br in para._p.xpath(".//w:br"):
            space = OxmlElement("w:t")
            space.set(qn("xml:space"), "preserve")
            space.text = " "
            br.getparent().replace(br, space)
    for n, (marker, paragraphs, _) in notes.items():
        ref = refs[n]
        ref.clear()
        anchor = OxmlElement("w:footnoteReference")
        anchor.set(qn("w:id"), str(n))
        ref._r.append(anchor)
        marker.clear()
        marker._r.append(OxmlElement("w:footnoteRef"))
        note = OxmlElement("w:footnote")
        note.set(qn("w:id"), str(n))
        for para in paragraphs:
            note.append(para._p)
        root.append(note)
    part = XmlPart(PackURI("/word/footnotes.xml"), CT.WML_FOOTNOTES, root, doc.part.package)
    doc.part.relate_to(part, RT.FOOTNOTES)
    sec = doc.sections[0]
    sec.left_margin = sec.right_margin = Pt(32)
    sec.top_margin = sec.bottom_margin = Pt(28)
    cols = sec._sectPr.find(qn("w:cols"))
    if cols is not None:
        cols.set(qn("w:num"), str(min(3, columns)))
        cols.set(qn("w:space"), "200")
    config = OxmlElement("w:footnotePr")
    start = OxmlElement("w:numStart")
    start.set(qn("w:val"), str(min(notes)))
    config.append(start)
    sec._sectPr.insert(0, config)
