"""Append one locally generated review page with its own editable notes and pictures."""

from copy import deepcopy
from io import BytesIO

from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.opc.constants import CONTENT_TYPE as CT, RELATIONSHIP_TYPE as RT
from docx.opc.packuri import PackURI
from docx.opc.part import XmlPart

from verified_pages import append_page


def append_notes(doc, page):
    body = page.element.body
    refs = body.xpath(".//w:footnoteReference")
    if not refs:
        return
    source = page.part.part_related_by(RT.FOOTNOTES)
    try:
        target = doc.part.part_related_by(RT.FOOTNOTES)
    except KeyError:
        root = OxmlElement("w:footnotes")
        for entry in source.element:
            if entry.get(qn("w:type")):
                root.append(deepcopy(entry))
        target = XmlPart(
            PackURI("/word/footnotes.xml"), CT.WML_FOOTNOTES, root, doc.part.package
        )
        doc.part.relate_to(target, RT.FOOTNOTES)
    next_id = max((int(e.get(qn("w:id"))) for e in target.element), default=0) + 1
    mapping = {}
    for entry in source.element:
        if entry.get(qn("w:type")):
            continue
        cloned = deepcopy(entry)
        mapping[entry.get(qn("w:id"))] = str(next_id)
        cloned.set(qn("w:id"), str(next_id))
        target.element.append(cloned)
        next_id += 1
    for ref in refs:
        ref.set(qn("w:id"), mapping[ref.get(qn("w:id"))])


def append_review_page(doc, page, index):
    """Resolve page-local part IDs before copying the body and section properties."""
    images = {}
    for blip in page.element.body.xpath(".//a:blip"):
        old = blip.get(qn("r:embed"))
        if old not in images:
            image = page.part.related_parts[old]
            images[old], _ = doc.part.get_or_add_image(BytesIO(image.blob))
        blip.set(qn("r:embed"), images[old])
    next_id = (
        max((int(el.get("id")) for el in doc.element.xpath(".//wp:docPr")), default=0)
        + 1
    )
    for el in page.element.xpath(".//wp:docPr"):
        el.set("id", str(next_id))
        next_id += 1
    # Each standalone source section retains its own printed note numbering.
    for section in (doc.element.body.sectPr, page.element.body.sectPr):
        for props in section.xpath("w:footnotePr"):
            if props.find(qn("w:numRestart")) is None:
                restart = OxmlElement("w:numRestart")
                restart.set(qn("w:val"), "eachSect")
                props.append(restart)
    append_notes(doc, page)
    append_page(doc, page, index)
