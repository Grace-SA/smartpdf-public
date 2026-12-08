"""Replay source-positioned Word export offline for explicitly named synthetic scans."""

import argparse
import json
import os
from pathlib import Path
import tempfile

from docx import Document

from ledger_specimens import LEDGERS, original
from provider import STATE, PROTOCOL
from source_grid import align
from exporter import export_word


def build(cases, local_docx, output, state=STATE):
    tables = Document(local_docx).tables
    if len(cases) != len(tables):
        raise ValueError("Expected one local table for each named synthetic page")
    pages = []
    for i, (name, table) in enumerate(zip(cases, tables)):
        if name not in LEDGERS:
            raise ValueError("Unknown synthetic ledger")
        raster = original(name)
        local = [[cell.text for cell in row.cells] for row in table.rows]
        readings = []
        for model in ("gpt-6-luna", "gpt-6.1-terra"):
            directory = state / PROTOCOL / model / name
            metrics = json.loads((directory / "metrics.json").read_text())
            if (
                metrics.get("served_model") != model
                or metrics.get("status") != "completed"
            ):
                raise ValueError("Expected a completed reading by each selected model")
            readings.append(json.loads((directory / "objects.json").read_text()))
        block = align(raster, local, readings)
        if block is None:
            raise ValueError("Source text, numeric reading or geometry requires review")
        block["id"] = f"table-{i}"
        pages.append(
            dict(
                index=i,
                width=raster.width / 2,
                height=raster.height / 2,
                blocks=[block],
            )
        )
    # Never leave a partially built or stale replacement at the output path.
    with tempfile.TemporaryDirectory(dir=output.parent) as folder:
        draft = Path(folder) / "aligned.docx"
        export_word(dict(schema=2, pages=pages, warnings=[]), draft, Path(folder))
        os.link(draft, output)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--case", choices=LEDGERS, action="append", required=True)
    cli.add_argument("--local-docx", required=True, type=Path)
    cli.add_argument("--output", required=True, type=Path)
    args = cli.parse_args()
    build(args.case, args.local_docx, args.output)
