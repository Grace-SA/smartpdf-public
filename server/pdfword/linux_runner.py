"""Entry point for the non-root Linux service on a dedicated reverse-conversion host."""

import os
from pathlib import Path
import sys
import subprocess

from local_runner import convert_job


def main(argument):
    if (
        sys.platform != "linux"
        or os.geteuid() == 0
        or os.getenv("PDFWORD_LINUX_WORKER") != "1"
        or os.getenv("OFFICE_SHARED_MODE") == "true"
    ):
        raise RuntimeError("A dedicated non-root Linux worker is required.")
    if argument == "--reap":
        engine = os.getenv("PDFWORD_OCR_ENGINE")
        if engine in ("tesseract", "tesseract-oxr"):
            available = subprocess.check_output(
                ["tesseract", "--list-langs"], text=True, timeout=5
            ).splitlines()
            if not {"eng", "chi_sim"}.issubset(available):
                raise RuntimeError(
                    "Install the English and simplified Chinese OCR language packs."
                )
        if engine == "tesseract-oxr":
            model = Path(os.environ["PDFWORD_MODEL_ROOT"]) / "oxr" / "model.safetensors"
            python = Path(os.environ["PDFWORD_OCR_PYTHON"])
            if not model.is_file() or not python.is_file() or not os.access(python, os.X_OK):
                raise RuntimeError("The local OXR runtime and weights must be installed.")
            grid_python = os.environ.get("PDFWORD_GRID_PYTHON")
            if grid_python:
                reader = Path(__file__).resolve().parents[1] / "pdf-to-excel" / "convert.py"
                if not reader.is_file() or not Path(grid_python).is_file() or not os.access(grid_python, os.X_OK):
                    raise RuntimeError("The configured local table reader is unavailable.")
                subprocess.run(
                    [grid_python, "-c", "import cv2, numpy, onnxruntime, rapidocr_onnxruntime, pdfplumber, pypdf, openpyxl"],
                    check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15,
                )
                grid_font = os.environ.get("PDFWORD_GRID_FONT")
                if not grid_font or not Path(grid_font).is_file():
                    raise RuntimeError("The configured table verification font is unavailable.")
        return 0
    root = Path(os.environ["PDFWORD_DATA_DIR"]).resolve(strict=True)
    directory = Path(argument).resolve(strict=True)
    if directory.parent != root or not directory.is_dir():
        raise ValueError("Invalid task directory.")
    return convert_job(directory)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
