"""Cross-check PDF extraction maps with their rendering encoding or printed glyphs."""

from functools import lru_cache
from io import BytesIO
from pathlib import Path
import math
import os
import hashlib
import json
import re
import struct

from fontTools.ttLib import TTFont, TTLibError
from source_fonts import bounded_unicode_map
from pdfminer.encodingdb import EncodingDB


class FontEvidenceError(ValueError):
    pass


@lru_cache(maxsize=2)
def trusted_faces(directory):
    found = {}
    for p in sorted(Path(directory).glob("*.ttf")):
        with TTFont(p, lazy=True) as tt:
            name = tt["name"].getDebugName(6)
            if name:
                found[name] = p
    return found


def coordinates(font, name):
    glyf = font["glyf"]
    points, ends, flags = glyf[name].getCoordinates(glyf)
    return font["head"].unitsPerEm, points, ends, bytes(v & 1 for v in flags)


def glyph_signature(font, name):
    units, points, ends, flags = coordinates(font, name)
    sha = hashlib.sha256()
    sha.update(struct.pack(">III", units, len(points), len(ends)))
    for x, y in points:
        sha.update(struct.pack(">ii", round(x * 64), round(y * 64)))
    for end in ends:
        sha.update(struct.pack(">I", end))
    sha.update(flags)
    return sha.hexdigest()


@lru_cache(maxsize=2)
def signature_index(path):
    p = Path(path)
    if p.stat().st_size > 4_000_000:
        raise FontEvidenceError("The server font index is too large.")
    return json.loads(p.read_text())


def type3_signatures(font, mapping):
    # These path-only glyph programs are self-contained. A resource-dependent
    # glyph cannot reuse an index entry by reassigning the named resource.
    resources = font.get("/Resources")
    if resources and resources.get_object():
        raise FontEvidenceError("The procedural font uses external resources.")
    matrix = font["/FontMatrix"]
    if len(matrix) != 6 or not all(math.isfinite(float(v)) for v in matrix):
        raise FontEvidenceError("Invalid procedural font matrix.")
    prefix = struct.pack(">6d", *matrix)
    codes = {}
    code = None
    for v in font["/Encoding"]["/Differences"]:
        if isinstance(v, int):
            code = v
        else:
            if code is None or not 0 <= code <= 255:
                raise FontEvidenceError(
                    "The procedural font has invalid character codes."
                )
            codes[code] = v
            code += 1
    paths = font["/CharProcs"]
    for code, ch in mapping.items():
        glyph = paths[codes[code]].get_data()
        if not glyph or len(glyph) > 1_000_000 or b"/" in glyph or len(ch) != 1:
            raise FontEvidenceError("The procedural glyph is not a standalone path.")
        yield ch, hashlib.sha256(prefix + glyph).hexdigest()


def procedural_name(font):
    return re.sub(
        r"^[A-Z]{6}\+", "", str(font["/FontDescriptor"]["/FontName"]).lstrip("/")
    )


def check_font(font, *, identity_reference=None):
    kind = font.get("/Subtype")
    enc = font.get("/Encoding")
    descendant = kind == "/Type0" and enc == "/Identity-H"
    stream = font.get("/ToUnicode")
    literal = {}
    if stream:
        data = stream.get_object().get_data()
        if len(data) > 1_000_000:
            raise FontEvidenceError("The font mapping exceeds the verification limit.")
        literal = bounded_unicode_map(
            data,
            code_bytes=2 if descendant else 1,
            allow_wide_declaration=not descendant,
        )
        if literal is None:
            raise FontEvidenceError("The complete font mapping could not be verified.")
    if kind == "/Type3":
        index = os.environ.get("PDF_EXCEL_TYPE3_INDEX")
        expected = signature_index(index).get(procedural_name(font)) if index else None
        if (
            not literal
            or not expected
            or not all(
                expected.get(str(ord(ch))) == actual
                for ch, actual in type3_signatures(font, literal)
            )
        ):
            raise FontEvidenceError(
                "The procedural glyphs do not match a locally verified print reference."
            )
        return
    if kind in ("/TrueType", "/Type1") and enc in (
        "/WinAnsiEncoding",
        "/MacRomanEncoding",
    ):
        declared = EncodingDB.get_encoding(str(enc)[1:])
        if any(
            declared.get(code) != ch
            for code, ch in literal.items()
            if 32 <= code <= 255
        ):
            raise FontEvidenceError(
                "The declared font encoding disagrees with its text map."
            )
        return
    actual = font["/DescendantFonts"][0].get_object() if descendant else font
    fd = actual.get("/FontDescriptor")
    stream = fd.get_object().get("/FontFile2") if fd else None
    if (
        not stream
        or not literal
        or (not descendant and (kind != "/TrueType" or enc is not None))
    ):
        raise FontEvidenceError("No independent encoding is available for this font.")
    stream = stream.get_object()
    if not 0 < int(stream.get("/Length1", 0)) <= 20_000_000:
        raise FontEvidenceError("The embedded font is outside supported limits.")
    with TTFont(BytesIO(stream.get_data()), fontNumber=0) as tt:
        if not literal or any(len(v) != 1 for v in literal.values()):
            raise FontEvidenceError(
                "The font contains ambiguous multicharacter mappings."
            )
        if descendant:
            if actual.get("/CIDToGIDMap", "/Identity") != "/Identity":
                raise FontEvidenceError("The embedded font uses a separate glyph map.")
            if "cmap" not in tt and identity_reference:
                # Some PDF producers retain original glyph IDs but omit the
                # Unicode cmap. Compare the actual drawn outlines to an
                # independently indexed font for every declared character.
                face = re.sub(r"^[A-Z]{6}\+", "", str(actual["/BaseFont"]).lstrip("/"))
                trusted = signature_index(identity_reference).get(face, {})
                glyphs = tt.getGlyphOrder()
                if trusted and all(
                    code < len(glyphs) and trusted.get(str(ord(ch))) == glyph_signature(tt, glyphs[code])
                    for code, ch in literal.items()
                ):
                    return
                raise FontEvidenceError("Printed glyphs disagree with the verified font.")
            cmap = tt.getBestCmap() or {}
            if any(
                ord(ch) not in cmap or tt.getGlyphID(cmap[ord(ch)]) != code
                for code, ch in literal.items()
            ):
                raise FontEvidenceError(
                    "The Unicode text disagrees with the embedded glyph mapping."
                )
            return
        codes = tt["cmap"].getcmap(1, 0)
        root = os.environ.get(
            "PDF_EXCEL_REFERENCE_FONTS", "/usr/share/fonts/truetype/liberation2"
        )
        name = re.sub(r"^[A-Z]{6}\+", "", tt["name"].getDebugName(6) or "")
        index = os.environ.get("PDF_EXCEL_GLYPH_INDEX")
        if codes and index:
            expected = signature_index(index).get(name)
            if expected:
                if all(
                    code in codes.cmap
                    and expected.get(str(ord(ch)))
                    == glyph_signature(tt, codes.cmap[code])
                    for code, ch in literal.items()
                ):
                    return
                raise FontEvidenceError(
                    "A printed glyph disagrees with the reference font."
                )
        face = trusted_faces(root).get(name)
        if not codes or not face:
            raise FontEvidenceError(
                "The subset font has no matching reference outlines."
            )
        with TTFont(face) as ref:
            standard = ref.getBestCmap() or {}
            for code, ch in literal.items():
                a, b = codes.cmap.get(code), standard.get(ord(ch))
                if a is None or b is None or coordinates(tt, a) != coordinates(ref, b):
                    raise FontEvidenceError(
                        "A printed glyph differs from its declared character."
                    )


def check_page_fonts(page, seen, *, identity_reference=None):
    resources = page.get("/Resources", {}).get_object()
    fonts = resources.get("/Font")
    if not fonts:
        raise FontEvidenceError("No original font resources were found.")
    for ref in fonts.get_object().values():
        ident = (ref.idnum, ref.generation) if hasattr(ref, "idnum") else None
        if ident is not None and ident in seen:
            continue
        try:
            check_font(ref.get_object(), identity_reference=identity_reference)
        except (
            TTLibError,
            KeyError,
            IndexError,
            TypeError,
            OverflowError,
            ValueError,
        ) as err:
            raise FontEvidenceError(
                "The original font mapping could not be verified."
            ) from err
        if ident is not None:
            seen.add(ident)
