import copy
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from evaluate import export, score
from provider import LIMIT, ledger, run_trial
from specimens import CASES, make_case


class PilotTests(unittest.TestCase):
    def test_golden_and_single_digit_structure_and_position_errors(self):
        with TemporaryDirectory() as directory:
            for case in CASES:
                image, gold = make_case(case)
                value = {"uncertain": False, "objects": gold}
                export(value, gold, Path(directory) / case, image)
                for k, wrong in (
                    ("text", "00124"),
                    ("box", [1, 1, 2, 2]),
                    ("colspan", 0),
                ):
                    edited = copy.deepcopy(value)
                    edited["objects"][-1][k] = wrong
                    self.assertFalse(score(edited, gold))
                self.assertFalse(score(dict(value, uncertain=True), gold))
                self.assertFalse(score(dict(value, objects=gold[::-1]), gold))

    def test_budget_and_duplicate_fail_before_network(self):
        with TemporaryDirectory() as directory:
            db = ledger(Path(directory))

            def timeout(endpoint, body, key):
                raise TimeoutError()

            with self.assertRaises(TimeoutError):
                run_trial("gpt-6-luna", CASES[0], db, "", timeout)
            self.assertGreater(db.execute("select cost from calls").fetchone()[0], 0)
            with self.assertRaises(sqlite3.IntegrityError):
                run_trial("gpt-6-luna", CASES[0], db, "", self.fail)
            with db:
                db.execute("update calls set cost=?", (LIMIT,))
            with self.assertRaisesRegex(RuntimeError, "budget"):
                run_trial("gpt-6.2-astra", CASES[1], db, "", self.fail)
            db.close()

    def test_envelope_usage_and_partial_output(self):
        for status in ("incomplete", "completed"):
            with TemporaryDirectory() as directory:
                db = ledger(Path(directory))

                def transport(endpoint, body, key):
                    if endpoint == "/input_tokens":
                        return {"input_tokens": 300}
                    self.assertIs(body["store"], False)
                    self.assertEqual(body["service_tier"], "default")
                    self.assertNotIn("tools", body)
                    return dict(
                        status=status,
                        usage=dict(input_tokens=300, output_tokens=200),
                        output=[
                            dict(
                                type="message",
                                content=[
                                    dict(
                                        type="output_text",
                                        text=json.dumps({"uncertain": True}),
                                    )
                                ],
                            )
                        ],
                    )

                value, info = run_trial("gpt-6-luna", "scan", db, "", transport)
                self.assertEqual(
                    value, {"uncertain": True} if status == "completed" else None
                )
                self.assertIsNone(info["image_tokens"])
                self.assertEqual(info["standard_usd"], "0.00013")
                db.close()

    def test_numeric_check_rejects_rounding_and_missing_leading_zero(self):
        from unittest.mock import patch
        from types import SimpleNamespace
        from local_scan import corroborate_numbers

        image, gold = make_case("row-span")
        item = next(obj for obj in gold if obj["text"] == "00701")
        for readback, expected in ((b"00701", True), (b"701", False), (b"", False)):
            with patch(
                "local_scan.subprocess.run",
                return_value=SimpleNamespace(returncode=0, stdout=readback),
            ):
                self.assertEqual(corroborate_numbers(image, [item]), expected)
