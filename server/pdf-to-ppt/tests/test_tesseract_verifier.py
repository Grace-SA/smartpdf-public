import importlib.util
import json
from pathlib import Path
import sys


def test_only_confident_complete_lines_are_offered_as_independent_evidence(
    tmp_path, monkeypatch
):
    script = Path(__file__).resolve().parents[1] / "ocr" / "tesseract_runner.py"
    spec = importlib.util.spec_from_file_location("tesseract_verifier", script)
    verifier = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(verifier)
    lines = [
        {"content": "ID 00123", "confidence": 95},
        {"content": "Amount 7", "confidence": 40},
    ]
    monkeypatch.setattr(
        verifier, "read_lines", lambda path: {"engine": "Tesseract", "blocks": lines}
    )
    monkeypatch.setattr(
        sys, "argv", [str(script), "--out", str(tmp_path), str(tmp_path / "scan.png")]
    )
    verifier.main()
    assert json.loads((tmp_path / "scan.json").read_text()) == {
        "engine": "Tesseract",
        "blocks": [lines[0]],
    }
