import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import linux_runner


class DedicatedWorkerTests(unittest.TestCase):
    def test_only_direct_children_of_private_root_are_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "tasks"
            root.mkdir()
            job = root / "job"
            job.mkdir()
            outside = Path(tmp) / "elsewhere"
            outside.mkdir()
            (root / "link").symlink_to(outside)
            with patch.dict(
                os.environ,
                PDFWORD_DATA_DIR=str(root),
                PDFWORD_LINUX_WORKER="1",
                OFFICE_SHARED_MODE="false",
            ), patch.object(linux_runner.sys, "platform", "linux"), patch.object(
                linux_runner.os, "geteuid", return_value=65432, create=True
            ), patch.object(
                linux_runner, "convert_job", return_value=0
            ) as convert:
                self.assertEqual(linux_runner.main(str(job)), 0)
                for invalid in (root, outside, root / "link"):
                    with self.assertRaises(ValueError):
                        linux_runner.main(str(invalid))
                convert.assert_called_once_with(job.resolve())

    def test_refuses_root_and_forward_conversion_service(self):
        with patch.object(linux_runner.sys, "platform", "linux"), patch.dict(
            os.environ, PDFWORD_LINUX_WORKER="1", OFFICE_SHARED_MODE="true"
        ), patch.object(linux_runner.os, "geteuid", return_value=65432, create=True):
            with self.assertRaises(RuntimeError):
                linux_runner.main("--reap")
        with patch.object(linux_runner.sys, "platform", "linux"), patch.dict(
            os.environ, PDFWORD_LINUX_WORKER="1", OFFICE_SHARED_MODE="false"
        ), patch.object(linux_runner.os, "geteuid", return_value=0, create=True):
            with self.assertRaises(RuntimeError):
                linux_runner.main("--reap")

    def test_missing_ocr_language_prevents_startup(self):
        with patch.object(linux_runner.sys, "platform", "linux"), patch.dict(
            os.environ,
            PDFWORD_LINUX_WORKER="1",
            OFFICE_SHARED_MODE="false",
            PDFWORD_OCR_ENGINE="tesseract",
        ), patch.object(
            linux_runner.os, "geteuid", return_value=65432, create=True
        ), patch.object(
            linux_runner.subprocess, "check_output", return_value="eng\n"
        ):
            with self.assertRaises(RuntimeError):
                linux_runner.main("--reap")
