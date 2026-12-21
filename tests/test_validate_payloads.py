"""Tests for the offline PO and receipt payload validator."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "validate-payloads.py"
VALID_PO = ROOT / "schemas" / "examples" / "valid-po.json"
VALID_RECEIPT = ROOT / "schemas" / "examples" / "valid-receipt.json"

U32_MAX = 2**32 - 1
U64_MAX = 2**64 - 1
I128_MAX = 2**127 - 1


def run_script(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def write_json(directory: str, name: str, payload: object) -> Path:
    path = Path(directory) / name
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


class ValidatePayloadsTests(unittest.TestCase):
    def assert_valid_po(self, payload: object) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = write_json(directory, "po.json", payload)
            result = run_script("--po", str(path))
        self.assertEqual(result.returncode, 0, result.stderr)

    def assert_invalid_po(self, payload: object, message: str) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = write_json(directory, "po.json", payload)
            result = run_script("--po", str(path))
        self.assertEqual(result.returncode, 1)
        self.assertIn(message, result.stderr)

    def assert_valid_receipt(self, payload: object) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = write_json(directory, "receipt.json", payload)
            result = run_script("--receipt", str(path))
        self.assertEqual(result.returncode, 0, result.stderr)

    def assert_invalid_receipt(self, payload: object, message: str) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = write_json(directory, "receipt.json", payload)
            result = run_script("--receipt", str(path))
        self.assertEqual(result.returncode, 1)
        self.assertIn(message, result.stderr)

    def test_valid_schema_examples_pass_in_one_invocation(self) -> None:
        result = run_script("--po", str(VALID_PO), "--receipt", str(VALID_RECEIPT))
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_valid_po_array_and_wrapped_lines_object(self) -> None:
        self.assert_valid_po(
            [
                {"line_id": 5, "ordered_quantity": 3, "unit_price": 7},
                {"line_id": 2, "ordered_quantity": 4, "unit_price": "11"},
            ]
        )
        self.assert_valid_po(
            {
                "po_id": 77,
                "lines": [{"line_id": 1, "ordered_quantity": 1, "unit_price": "125000000"}],
            }
        )

    def test_valid_po_boundaries(self) -> None:
        self.assert_valid_po(
            [
                {
                    "line_id": U32_MAX,
                    "ordered_quantity": U64_MAX,
                    "unit_price": 1,
                }
            ]
        )
        self.assert_valid_po(
            [
                {
                    "line_id": 1,
                    "ordered_quantity": 1,
                    "unit_price": I128_MAX,
                }
            ]
        )
        self.assert_valid_po(
            [
                {"line_id": index, "ordered_quantity": 1, "unit_price": 1}
                for index in range(1, 9)
            ]
        )

    def test_invalid_po_shape_and_line_count(self) -> None:
        self.assert_invalid_po({"po_id": 1}, "with a 'lines' array")
        self.assert_invalid_po({"lines": {}}, "must be a JSON array")
        self.assert_invalid_po([], "got 0")
        self.assert_invalid_po(
            [{"line_id": index, "ordered_quantity": 1, "unit_price": 1} for index in range(1, 10)],
            "got 9",
        )
        self.assert_invalid_po(["not-an-object"], "must be a JSON object")

    def test_invalid_po_line_fields_duplicates_and_bounds(self) -> None:
        valid = {"line_id": 1, "ordered_quantity": 2, "unit_price": 3}
        cases = [
            ({"line_id": 1, "ordered_quantity": 2}, "missing required field"),
            ({**valid, "extra": 1}, "unknown field"),
            ({**valid, "line_id": 0}, "line_id must be between"),
            ({**valid, "line_id": U32_MAX + 1}, "line_id must be between"),
            ({**valid, "ordered_quantity": 0}, "ordered_quantity must be between"),
            ({**valid, "ordered_quantity": U64_MAX + 1}, "ordered_quantity must be between"),
            ({**valid, "unit_price": 0}, "unit_price must be between"),
            ({**valid, "unit_price": I128_MAX + 1}, "unit_price must be between"),
            ({**valid, "unit_price": "1.5"}, "base-10 integer string"),
            ({**valid, "unit_price": " 1"}, "base-10 integer string"),
            ({**valid, "unit_price": 1.0}, "must be an integer"),
            ({**valid, "unit_price": 1.5}, "must be an integer"),
            ({**valid, "unit_price": True}, "not a boolean"),
            ({**valid, "unit_price": "0"}, "unit_price must be between"),
            ({**valid, "ordered_quantity": "2"}, "must be a JSON integer"),
        ]
        for payload, message in cases:
            with self.subTest(payload=payload):
                self.assert_invalid_po([payload], message)
        self.assert_invalid_po([valid, dict(valid)], "duplicate line_id 1")

    def test_po_checked_i128_overflow_is_rejected(self) -> None:
        self.assert_invalid_po(
            [{"line_id": 1, "ordered_quantity": 2, "unit_price": I128_MAX}],
            "overflows i128",
        )
        line_value = I128_MAX // 2 + 1
        self.assert_invalid_po(
            [
                {"line_id": 1, "ordered_quantity": 1, "unit_price": line_value},
                {"line_id": 2, "ordered_quantity": 1, "unit_price": line_value},
            ],
            "total value overflows i128",
        )

    def test_valid_receipt_and_wrapper_with_extra_top_level_field(self) -> None:
        self.assert_valid_receipt(
            {
                "po_id": 1001,
                "receipt_id": 2002,
                "quantities": [
                    {"line_id": 1, "quantity_delta": 6},
                    {"line_id": 2, "quantity_delta": 4},
                ],
            }
        )
        receipt_file = ROOT / "examples" / "receipt-full.json"
        result = run_script("--receipt", str(receipt_file))
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_valid_receipt_boundaries(self) -> None:
        self.assert_valid_receipt(
            {
                "receipt_id": U64_MAX,
                "quantities": [{"line_id": U32_MAX, "quantity_delta": U64_MAX}],
            }
        )
        self.assert_valid_receipt(
            {
                "receipt_id": 1,
                "quantities": [
                    {"line_id": index, "quantity_delta": 1}
                    for index in range(1, 9)
                ],
            }
        )

    def test_invalid_receipt_fields_duplicates_and_bounds(self) -> None:
        valid = {"receipt_id": 1, "quantities": [{"line_id": 1, "quantity_delta": 2}]}
        cases = [
            ({"quantities": valid["quantities"]}, "missing required field: receipt_id"),
            ({"receipt_id": 1}, "missing required field: quantities"),
            ({"receipt_id": 1, "quantities": {}}, "must be a JSON array"),
            ({"receipt_id": 0, "quantities": valid["quantities"]}, "receipt_id must be between"),
            (
                {"receipt_id": U64_MAX + 1, "quantities": valid["quantities"]},
                "receipt_id must be between",
            ),
            ({"receipt_id": 1, "quantities": []}, "got 0"),
            (
                {
                    "receipt_id": 1,
                    "quantities": [
                        {"line_id": index + 1, "quantity_delta": 1} for index in range(9)
                    ],
                },
                "got 9",
            ),
            ({"receipt_id": 1, "quantities": ["bad"]}, "must be a JSON object"),
        ]
        for payload, message in cases:
            with self.subTest(payload=payload):
                self.assert_invalid_receipt(payload, message)

        invalid_quantities = [
            ({"line_id": 1}, "missing required field"),
            ({"line_id": 1, "quantity_delta": 2, "extra": 1}, "unknown field"),
            ({"line_id": 0, "quantity_delta": 1}, "line_id must be between"),
            ({"line_id": U32_MAX + 1, "quantity_delta": 1}, "line_id must be between"),
            ({"line_id": 1, "quantity_delta": 0}, "quantity_delta must be between"),
            ({"line_id": 1, "quantity_delta": U64_MAX + 1}, "quantity_delta must be between"),
            ({"line_id": 1, "quantity_delta": 1.0}, "must be an integer"),
            ({"line_id": 1, "quantity_delta": True}, "not a boolean"),
            ({"line_id": 1, "quantity_delta": "1"}, "must be a JSON integer"),
        ]
        for quantity, message in invalid_quantities:
            with self.subTest(quantity=quantity):
                self.assert_invalid_receipt(
                    {"receipt_id": 1, "quantities": [quantity]}, message
                )
        self.assert_invalid_receipt(
            {
                "receipt_id": 1,
                "quantities": [
                    {"line_id": 1, "quantity_delta": 1},
                    {"line_id": 1, "quantity_delta": 1},
                ],
            },
            "duplicate line_id 1",
        )

    def test_multiple_files_and_cli_errors(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            valid = write_json(
                directory,
                "valid.json",
                {"receipt_id": 1, "quantities": [{"line_id": 1, "quantity_delta": 1}]},
            )
            invalid = write_json(directory, "invalid.json", {"receipt_id": 0, "quantities": []})
            missing = Path(directory) / "missing.json"
            malformed = Path(directory) / "malformed.json"
            malformed.write_text("{", encoding="utf-8")

            repeated = run_script("--receipt", str(valid), "--receipt", str(valid))
            self.assertEqual(repeated.returncode, 0, repeated.stderr)

            mixed = run_script("--receipt", str(valid), str(invalid))
            self.assertEqual(mixed.returncode, 1)
            self.assertIn("receipt_id must be between", mixed.stderr)

            not_found = run_script("--po", str(missing))
            self.assertEqual(not_found.returncode, 1)
            self.assertIn("file not found", not_found.stderr)

            bad_json = run_script("--po", str(malformed))
            self.assertEqual(bad_json.returncode, 1)
            self.assertIn("malformed JSON", bad_json.stderr)

        no_args = run_script()
        self.assertEqual(no_args.returncode, 1)
        self.assertIn("provide at least one", no_args.stderr)


if __name__ == "__main__":
    unittest.main()
