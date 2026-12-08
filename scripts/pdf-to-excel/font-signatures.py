"""Generate a server-local comparison index without copying font programs or outlines."""

import argparse
import json
from pathlib import Path
import sys

from fontTools.agl import toUnicode
from fontTools.ttLib import TTFont

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server/pdf-to-excel"))
from ordinary_fonts import glyph_signature

if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output", type=Path)
    cli.add_argument("fonts", nargs="+", type=Path)
    cli.add_argument(
        "--word",
        action="store_true",
        help="Include typeset prose, supported East Asian characters and legacy Symbol glyph names.",
    )
    args = cli.parse_args()
    catalog = {}
    for path in args.fonts:
        with TTFont(path, fontNumber=0) as face:
            postscript = face["name"].getDebugName(6)
            if postscript in catalog:
                raise ValueError("Use one source for each PostScript name")
            cmap = face.getBestCmap() or {}
            if args.word and postscript == "SymbolMT":
                # This font uses a legacy symbol cmap. The standard Adobe glyph
                # names provide the independent Unicode mapping.
                catalog[postscript] = {
                    str(ord(char)): glyph_signature(face, glyph)
                    for glyph in face.getGlyphOrder()
                    if len(char := toUnicode(glyph)) == 1
                }
                continue
            codes = range(32, 127)
            if args.word:
                codes = [
                    n
                    for n in cmap
                    if 32 <= n <= 0x24F
                    or 0x2000 <= n <= 0x206F
                    or (
                        postscript == "SimSun"
                        and (
                            0x3000 <= n < 0x3100
                            or 0x4E00 <= n < 0xA000
                            or 0xFF00 <= n < 0xFFF0
                        )
                    )
                ]
            catalog[postscript] = {
                str(code): glyph_signature(face, cmap[code])
                for code in codes
                if code in cmap
            }
            if (
                args.word
                and 32 in cmap
                and face["glyf"][cmap[32]].numberOfContours == 0
            ):
                catalog[postscript]["9"] = glyph_signature(face, cmap[32])
    args.output.write_text(json.dumps(catalog, sort_keys=True, separators=(",", ":")))
