"""Assemble checked editable pages without changing page order or page settings."""

from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from docx import Document
from docx.enum.section import WD_SECTION_START
from docx.oxml.ns import qn
from pypdf import PdfReader, PdfWriter

from model import Rejected
from verified_prose import convert_prose
from native_ruled import convert_table
from prose_rules import convert_rules
from mixed_grid import convert_mixed_grid


def checked_graphics(source, destination, temporary, cancel):
    try:
        return convert_table(source, destination, temporary, cancel)
    except Rejected as first:
        if cancel and cancel.exists():
            raise
        report = convert_rules(
            source, destination, temporary, cancel
        ) or convert_mixed_grid(source, destination, temporary, cancel)
        if report:
            return report
        raise first


def append_page(document, page, index):
    """Both documents come from our text/table writers and contain no linked parts."""
    body = document.element.body
    document.add_section(WD_SECTION_START.NEW_PAGE)
    section = body.sectPr
    page_section = deepcopy(page.element.body.sectPr)
    body.replace(section, page_section)
    for child in page.element.body:
        if child.tag == qn("w:sectPr"):
            continue
        item = deepcopy(child)
        for node in item.xpath(".//w:bookmarkStart"):
            node.set(qn("w:id"), str(index))
            node.set(qn("w:name"), f"smartpdf_page_{index + 1}")
        for node in item.xpath(".//w:bookmarkEnd"):
            node.set(qn("w:id"), str(index))
        page_section.addprevious(item)


def convert_pages(source, destination, temporary, cancel=None):
    # Keep prose-only documents on their verified multi-page fast path.
    try:
        return convert_prose(source, destination, temporary, cancel)
    except Rejected as original:
        if cancel and cancel.exists():
            raise
        reader = PdfReader(source, strict=True)
        if len(reader.pages) == 1:
            report = checked_graphics(source, destination, temporary, cancel)
            if report:
                return report
            raise
        if any(
            key in reader.trailer["/Root"]
            for key in ("/AcroForm", "/AA", "/OCProperties", "/OpenAction", "/Names")
        ):
            raise
        # Retain whole-document protections before separating pages.
        document = None
        tables = 0
        warnings = []
        for index, source_page in enumerate(reader.pages):
            if cancel and cancel.exists():
                raise Rejected("Conversion cancelled.")
            with TemporaryDirectory(dir=temporary) as folder:
                path = Path(folder)
                pdf, result = path / "page.pdf", path / "page.docx"
                writer = PdfWriter()
                writer.add_page(source_page)
                writer.write(pdf)
                try:
                    report = convert_prose(pdf, result, folder, cancel)
                except Rejected:
                    report = checked_graphics(pdf, result, folder, cancel)
                    if report is None:
                        raise Rejected(
                            f"Page {index + 1} needs review. {original}"
                        ) from original
                page = Document(result)
                if document is None:
                    document = page
                else:
                    append_page(document, page, index)
                tables += report["tables"]
                warnings.extend(report["warnings"])
        final = Path(temporary) / "checked-pages.docx"
        document.save(final)
        readback = Document(final)
        markers = [
            n.get(qn("w:name")) for n in readback.element.xpath(".//w:bookmarkStart")
        ]
        if (
            markers != [f"smartpdf_page_{i + 1}" for i in range(len(reader.pages))]
            or len(readback.tables) != tables
        ):
            raise Rejected("Editable page order or tables could not be verified.")
        if cancel and cancel.exists():
            raise Rejected("Conversion cancelled.")
        final.replace(destination)
        return dict(
            schema=2,
            engine="verified-pages",
            pages=len(reader.pages),
            tables=tables,
            images=0,
            warnings=list(dict.fromkeys(warnings)),
        )
