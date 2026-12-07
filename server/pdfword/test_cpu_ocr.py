import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw

import cpu_ocr
from model import Rejected
from tesseract_lines import read_lines


class CpuScanTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "scan.png"
        self.image = Image.new("L", (200, 100), 255)
        ImageDraw.Draw(self.image).rectangle((20, 20, 75, 32), fill=10)
        self.image.save(self.path)
        self.header = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"

    def evidence(self, confidence=96):
        rows = f"5\t1\t1\t1\t1\t1\t20\t20\t25\t12\t{confidence}\tCode\n5\t1\t1\t1\t1\t2\t50\t20\t25\t12\t94\t00123\n"
        return patch(
            "tesseract_lines.subprocess.run",
            return_value=subprocess.CompletedProcess(
                [], 0, (self.header + rows).encode()
            ),
        )

    def test_geometry_and_digits_survive(self):
        with self.evidence():
            (block,) = cpu_ocr.recognize(self.path, 100, 50)
        self.assertEqual(block["text"], "Code 00123")
        self.assertEqual(block["bbox"], [10, 10, 37.5, 16])

    def test_low_confidence_and_unassigned_diagram_refused(self):
        with self.evidence(40), self.assertRaises(Rejected):
            cpu_ocr.recognize(self.path, 100, 50)
        ImageDraw.Draw(self.image).rectangle((100, 50, 160, 92), fill=10)
        self.image.save(self.path)
        with self.evidence(), self.assertRaises(Rejected):
            cpu_ocr.recognize(self.path, 100, 50)

    def test_nonfinite_confidence_refused(self):
        with self.evidence("NaN"), self.assertRaises(ValueError):
            read_lines(self.path)
