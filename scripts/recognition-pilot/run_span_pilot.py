"""Run the full numeric/merged table pilot on a locally supplied, approved synthetic scan."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
from time import monotonic

from pypdfium2 import PdfDocument
from evaluate import write_office
from local_scan import recognize
from open_specimens import OPEN_CASES
import open_table
from provider import STATE, ledger, project_key, run_trial
from span_grid import regions, verified_cells
from span_specimens import SPAN_CASES
from specimens import make_case


def verified_raster(pdf_path, scenario):
    if (
        scenario not in (*SPAN_CASES, *OPEN_CASES)
        or not 0 < pdf_path.stat().st_size < 4_000_000
    ):
        raise ValueError("Expected an approved synthetic scan")
    approved, _ = make_case(scenario)
    with PdfDocument(pdf_path) as doc:
        if (
            len(doc) != 1
            or doc[0].get_size() != approved.size
            or doc[0].get_textpage().count_chars()
        ):
            raise ValueError("Unexpected scan dimensions or text layer")
        raster = doc[0].render(scale=1).to_pil().convert("RGB")
    if raster.size != approved.size or raster.tobytes() != approved.tobytes():
        raise ValueError("Scan does not match the authored specimen")
    return raster


def run(pdf, scenario, output):
    if output.exists():
        raise ValueError("Use a new output directory for this trial")
    start = monotonic()
    raster = verified_raster(pdf, scenario)
    borderless = scenario in OPEN_CASES
    if borderless:
        open_table.regions(raster)
        reason = "borderless-structure-needed"
    else:
        regions(raster)
        _, reason = recognize(raster)
    if reason not in ("table-structure-needed", "borderless-structure-needed"):
        raise ValueError("No verified local table escalation")
    output.mkdir(mode=0o700, parents=True)
    report = dict(
        source_sha256=sha256(pdf.read_bytes()).hexdigest(),
        local_reason=reason,
        calls=[],
        accepted=False,
    )
    answers = []
    key = project_key()
    db = ledger(STATE)
    try:
        models = (
            ("gpt-6.2-sol", "gpt-6.2-astra")
            if borderless
            else ("gpt-6-luna", "gpt-6.1-terra", "gpt-6.2-sol", "gpt-6.2-astra")
        )
        for model in models:
            answer, usage = run_trial(model, scenario, db, key)
            report["calls"].append(usage)
            if (
                usage["served_model"] != model
                or usage["status"] != "completed"
                or answer is None
            ):
                continue
            (output / (model + ".answer.json")).write_text(
                json.dumps(answer, ensure_ascii=False)
            )
            answers.append(answer)
            verify = open_table.verified_cells if borderless else verified_cells
            items = verify(raster, answers)
            if items is None:
                continue
            report["offices"] = write_office(items, output / "office", raster)
            report["cells"] = items
            report["accepted"] = True
            break
    finally:
        db.close()
        report["seconds"] = round(monotonic() - start, 3)
        (output / "report.json").write_text(
            json.dumps(report, indent=2, ensure_ascii=False)
        )
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live-synthetic", action="store_true", required=True)
    parser.add_argument("--case", choices=(*SPAN_CASES, *OPEN_CASES), required=True)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = run(args.source, args.case, args.output)
    print(json.dumps({k: result[k] for k in ("accepted", "seconds")}))
    raise SystemExit(0 if result["accepted"] else 2)
