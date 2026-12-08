"""Transform an already verified editable slide for an identical quarter-turned scan.

Use within one approved synthetic trial. Both pinned sources must contain one
full-page scan and every displayed pixel must match after the quarter turn.
"""

from hashlib import sha256

from PIL import Image, ImageChops
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pypdf import PdfReader


def scan_image(path):
    import pypdfium2 as pdfium

    if path.stat().st_size > 20_000_000:
        raise ValueError("Unsupported scan size")
    pdf = PdfReader(path)
    if len(pdf.pages) != 1 or pdf.is_encrypted:
        raise ValueError("Expected a single scanned page")
    page = pdf.pages[0]
    if page.get("/Annots") or len(page.images) != 1 or page.extract_text().strip():
        raise ValueError("Unverified extra content")
    source = page.images[0].image
    if source.width * source.height > 6_000_000:
        raise ValueError("Scan too large")
    with pdfium.PdfDocument(path) as doc:
        pg = doc[0]
        w, h = pg.get_size()
        if not w or not h or abs(source.width / w - source.height / h) > 0.0001:
            raise ValueError("Scan does not fit the displayed page")
        return (
            source.convert("RGB"),
            pg.render(scale=source.width / w).to_pil().convert("RGB"),
            (w, h),
        )


def turn_verified_slide(source, deck, target, output, source_hash, deck_hash):
    if (
        sha256(source.read_bytes()).hexdigest() != source_hash
        or sha256(deck.read_bytes()).hexdigest() != deck_hash
    ):
        raise ValueError("Source or verified deck identity mismatch")
    src, view, dims = scan_image(source)
    dst, target_view, target_dims = scan_image(target)
    if dims != target_dims[::-1]:
        raise ValueError("Unexpected physical page dimensions")
    turns = [(Image.Transpose.ROTATE_270, 90), (Image.Transpose.ROTATE_90, -90)]
    matches = [
        angle
        for rot, angle in turns
        if src.transpose(rot).size == dst.size
        and ImageChops.difference(src.transpose(rot), dst).getbbox() is None
        and view.transpose(rot).size == target_view.size
        and ImageChops.difference(view.transpose(rot), target_view).getbbox() is None
    ]
    if len(matches) != 1:
        raise ValueError("No unique exact rendered and source pixel match")
    prs = Presentation(deck)
    if len(prs.slides) != 1 or any(
        abs(a - b) > 0.05
        for a, b in zip((prs.slide_width.pt, prs.slide_height.pt), dims)
    ):
        raise ValueError("Slide format differs from verified source")
    shapes = prs.slides[0].shapes
    if not shapes or any(
        s.shape_type not in (MSO_SHAPE_TYPE.TEXT_BOX, MSO_SHAPE_TYPE.LINE)
        for s in shapes
    ):
        raise ValueError("Unsupported slide objects")
    w, h = prs.slide_width, prs.slide_height
    angle = matches[0]
    for shape in shapes:
        cx, cy = shape.left + shape.width / 2, shape.top + shape.height / 2
        x, y = (h - cy, cx) if angle == 90 else (cy, w - cx)
        shape.left = round(x - shape.width / 2)
        shape.top = round(y - shape.height / 2)
        shape.rotation = (shape.rotation + angle) % 360
    prs.slide_width, prs.slide_height = h, w
    prs.save(output)
    return angle
