from pathlib import Path
import json
import os
import socket
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server/pdf-to-excel"))
from ai_recognition import (
    ApprovedRecognition,
    validate_table,
    source_conflict,
    relative_region,
)


class ConsentBoundaryTests(unittest.TestCase):
    def test_broker_receives_only_identity_and_returns_bound_result(self):
        for wrong in [False, True]:
            with self.subTest(wrong=wrong), TemporaryDirectory(prefix="s-") as folder:
                endpoint = str(Path(folder) / "a")
                if len(os.fsencode(endpoint)) > 100:
                    self.skipTest("temporary Unix socket path too long")
                src = Path(folder) / "p.pdf"
                src.write_bytes(b"%PDF-1.4 test")
                with socket.socket(socket.AF_UNIX) as listener, patch.dict(
                    os.environ, PDF_EXCEL_AI_SOCKET=endpoint
                ):
                    listener.bind(endpoint)
                    listener.listen(1)
                    client = ApprovedRecognition(src)
                    received = []

                    def serve():
                        conn, _ = listener.accept()
                        with conn, conn.makefile("rb") as f:
                            req = json.loads(f.readline())
                            received.append(req)
                            response = dict(
                                source=req["source"],
                                page=2 if wrong else 1,
                                verified=True,
                                table=dict(
                                    widths=[20],
                                    heights=[10],
                                    cells=[dict(r=0, c=0, rs=1, cs=1, text="001.00")],
                                ),
                            )
                            conn.sendall(json.dumps(response).encode() + b"\n")

                    worker = Thread(target=serve)
                    worker.start()
                    if wrong:
                        with self.assertRaises(ValueError):
                            client.read(1)
                    else:
                        self.assertEqual(client.read(1)["cells"][0]["text"], "001.00")
                    worker.join(3)
                    self.assertEqual(
                        received, [dict(source=client.digest, page=1, consent=True)]
                    )

    def test_incomplete_or_overlapping_cells_rejected(self):
        cell = dict(r=0, c=0, rs=1, cs=1, text="02")
        for cells in ([cell], [cell, cell], [dict(cell, cs=3)]):
            with self.assertRaises(ValueError):
                validate_table(dict(widths=[1, 1], heights=[1], cells=cells))


class NativeRegionTests(unittest.TestCase):
    def test_probe_checks_only_the_detected_table(self):
        from reportlab.pdfgen.canvas import Canvas
        import pdfplumber

        with TemporaryDirectory() as folder:
            pdf = Path(folder) / "table.pdf"
            cv = Canvas(str(pdf), pagesize=(200, 200), invariant=1)
            cv.drawString(20, 175, "Unrelated 998")
            cv.drawString(20, 100, "Code")
            cv.drawString(20, 75, "00421")
            cv.save()
            with pdfplumber.open(pdf) as doc:
                pg = doc.pages[0]
                box = [10, 75, 102, 140]
                cells = [dict(r=0, text="Code"), dict(r=1, text="00421")]
                self.assertFalse(
                    source_conflict(pg, dict(bbox=box, cells=cells), pg.bbox)
                )
                self.assertTrue(
                    source_conflict(
                        pg,
                        dict(bbox=box, cells=cells + [dict(r=2, text="duplicate")]),
                        pg.bbox,
                    )
                )
                self.assertTrue(
                    source_conflict(
                        pg,
                        dict(bbox=box, cells=[cells[0], dict(r=1, text="0042")]),
                        pg.bbox,
                    )
                )
                self.assertEqual(
                    relative_region(box, pg.bbox), [0.05, 0.375, 0.51, 0.7]
                )
