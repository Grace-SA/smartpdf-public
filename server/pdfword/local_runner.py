"""Opt-in local acceptance runtime. Production continues using the pinned sandbox."""

import json
import os
import signal
import sys
from pathlib import Path
from worker import convert, preflight, Rejected


def emit(**value):
    print(json.dumps(value), flush=True)


def task_seconds(pages, policy, *, cloud=False):
    if type(pages) is not int or not 1 <= pages <= 200:
        return policy['localWorkerSeconds']
    native = policy['localWorkerSeconds'] + max(0, pages - policy['includedPages']) * policy['additionalPageSeconds']
    budget = max(native, pages * policy['cloudSecondsPerPage']) if cloud else native
    return min(policy['maxLocalWorkerSeconds'], budget)


def run(directory):
    if (
        os.environ.get("PDFWORD_LOCAL_V2") != "1"
        or os.environ.get("OFFICE_SHARED_MODE") == "true"
    ):
        raise RuntimeError("The v2 reference runtime is local acceptance only")
    directory = Path(directory).resolve()
    cancel = directory / "cancel"
    signal.signal(signal.SIGTERM, lambda *_: cancel.touch())
    signal.signal(signal.SIGINT, lambda *_: cancel.touch())
    timed_out = False

    def timeout(*_):
        nonlocal timed_out
        timed_out = True
        cancel.touch()
        raise Rejected("Conversion exceeded the local task time limit.")

    signal.signal(signal.SIGALRM, timeout)
    policy = json.loads(Path(__file__).with_name("task-policy.json").read_text())
    signal.alarm(policy["localWorkerSeconds"])
    try:
        emit(state="checking")
        # The initial alarm bounds preflight too. Invalid inputs still get the
        # ordinary converter rejection, never a larger unverified page budget.
        settings = directory / "options.json"
        consented = bool(os.environ.get("PDFWORD_AI_SOCKET") and settings.exists()
                         and json.loads(settings.read_text()).get("cloudRecognition") is True)
        try:
            pages = preflight(directory / 'input.pdf', review_signatures=consented)
        except (OSError, ValueError):
            pages = None
        budget = task_seconds(pages, policy, cloud=consented)
        signal.alarm(budget)
        emit(state='checking', timeLimitSeconds=budget)
        try:
            report = convert(
                directory / "input.pdf",
                directory / "output.docx",
                cancel=cancel,
                progress=lambda value: emit(**value),
            )
        except Rejected as original:
            if cancel.exists():
                raise
            from section_review import review_document
            if consented:
                from scan_reader import convert_scan
                report = convert_scan(directory / "input.pdf", directory / "output.docx", cancel)
            else:
                try:
                    report = review_document(directory / "input.pdf", directory / "output.docx", cancel)
                except Rejected:
                    if cancel.exists():
                        raise
                    raise original
        if cancel.exists():
            raise Rejected("Conversion cancelled.")
        (directory / "expected.json").write_text(json.dumps(report))
        emit(state="checking-result", warnings=report["warnings"])
        return 0
    except Rejected as error:
        (directory / "output.docx").unlink(missing_ok=True)
        emit(
            error=(
                "Conversion exceeded the local task time limit."
                if timed_out
                else str(error)
            ),
            code="TIME_LIMIT" if timed_out else "INPUT_REJECTED",
        )
        return 2
    except Exception:
        (directory / "output.docx").unlink(missing_ok=True)
        emit(error="The PDF could not be converted safely.", code="CONVERSION_FAILED")
        return 3
    finally:
        signal.alarm(0)


if __name__ == "__main__":
    if sys.argv[1] == "--reap":
        sys.exit(0)
    sys.exit(run(sys.argv[1]))
