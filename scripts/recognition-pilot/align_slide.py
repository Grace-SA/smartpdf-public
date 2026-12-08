"""Operator CLI for three checksum-pinned synthetic slide scans; cloud is explicit."""

import argparse
import json
import os
from pathlib import Path

from provider import PROTOCOL, STATE, ledger, project_key, run_trial
from slide_panels import SOURCES, PANELS, segments
from slide_text import verified_panel
from slide_export import build_slide


def run(args):
    directory = os.environ["SMARTPDF_PILOT_SYNTHETIC_SLIDES"]
    image, points, angle, regions = segments(args.case, directory)
    font = Path(__file__).resolve().parents[2] / "vendor-fonts/NotoSansSC-variable.ttf"
    readings = []
    models = ("gpt-6-luna", "gpt-6.1-terra")
    for case, (name, i) in PANELS.items():
        if name != args.case or i * 7 >= len(regions):
            continue
        answers = []
        for model in models:
            out = STATE / PROTOCOL / model / case
            if args.live_synthetic and not (out / "metrics.json").is_file():
                out.mkdir(parents=True, exist_ok=True)
                db = ledger(STATE)
                try:
                    response, meta = run_trial(model, case, db, project_key())
                finally:
                    db.close()
                (out / "objects.json").write_text(json.dumps(response))
                (out / "metrics.json").write_text(json.dumps(meta))
            meta = json.loads((out / "metrics.json").read_text())
            if meta["served_model"] != model or meta["status"] != "completed":
                raise ValueError("Incomplete reading")
            answers.append(json.loads((out / "objects.json").read_text()))
        cells = verified_panel(case, image, regions[i * 7 : i * 7 + 7], answers, font)
        if cells is None:
            raise ValueError("Source verification requires review")
        readings.extend(cells)
    if not readings:
        return False
    prs = build_slide(image, points, angle, readings)
    if args.rendered:
        from pptx import Presentation
        import pymupdf
        from fit_slide import source_boxes, printed_lines, measure_shapes

        prs = Presentation(args.presentation)
        if len(prs.slides) != 1 or [
            s.text for s in prs.slides[0].shapes if s.has_text_frame
        ] != [o["text"] for o in readings]:
            raise ValueError("Presentation differs from verified transcription")
        with pymupdf.open(Path(directory) / (args.case + ".pdf")) as src, pymupdf.open(
            args.rendered
        ) as pdf:
            if len(pdf) != 1 or not all(
                abs(x - y) < 0.1
                for x, y in zip((pdf[0].rect.width, pdf[0].rect.height), points)
            ):
                raise ValueError("Rendered page size differs from source")
            errors = measure_shapes(
                prs,
                source_boxes(src[0], image.size, points, angle, regions),
                printed_lines(pdf[0]),
                refine=bool(args.output),
            )
        print(
            json.dumps(
                dict(
                    fields=len(errors),
                    within_two_points=sum(e <= 2 for e in errors),
                    maximum_error_pt=max(errors),
                )
            )
        )
        if not args.output:
            return max(errors) <= 2
    with args.output.open("xb") as f:
        prs.save(f)
    return True


if __name__ == "__main__":
    os.umask(0o077)
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--case", choices=SOURCES, required=True)
    cli.add_argument("--live-synthetic", action="store_true")
    cli.add_argument("--output", type=Path)
    cli.add_argument("--presentation", type=Path)
    cli.add_argument("--rendered", type=Path)
    args = cli.parse_args()
    if bool(args.presentation) != bool(args.rendered) or not (
        args.rendered or args.output
    ):
        cli.error("Supply an output, or a presentation and its forward PDF")
    raise SystemExit(0 if run(args) else 1)
