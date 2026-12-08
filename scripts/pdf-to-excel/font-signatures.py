"""Generate a server-local comparison index without copying font programs or outlines."""

import argparse
import json
from pathlib import Path
import sys

from fontTools.ttLib import TTFont

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server/pdf-to-excel"))
from ordinary_fonts import glyph_signature

if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output", type=Path)
    cli.add_argument("fonts", nargs="+", type=Path)
    args = cli.parse_args()
    catalog = {}
    for path in args.fonts:
        with TTFont(path) as face:
            postscript = face["name"].getDebugName(6)
            if postscript in catalog:
                raise ValueError("Use one source for each PostScript name")
            cmap = face.getBestCmap() or {}
            catalog[postscript] = {
                str(code): glyph_signature(face, cmap[code])
                for code in range(32, 127)
                if code in cmap
            }
    args.output.write_text(json.dumps(catalog, sort_keys=True, separators=(",", ":")))
