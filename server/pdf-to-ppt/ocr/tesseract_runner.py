"""Produce independent CPU line evidence for the regional PPT OCR checks."""

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "office"))
from tesseract_lines import read_lines


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("images", nargs="+", type=Path)
    args = parser.parse_args()
    for image in args.images:
        record = read_lines(image)
        # Exclude an uncertain line as a whole, including any adjacent numbers.
        record["blocks"] = [
            block for block in record["blocks"] if block["confidence"] >= 75
        ]
        (args.out / (image.stem + ".json")).write_text(json.dumps(record))


if __name__ == "__main__":
    main()
