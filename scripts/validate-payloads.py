#!/usr/bin/env python3
"""Validate offline ProcureSettle PO and receipt JSON payloads.

The validator mirrors the contract input bounds in
``contracts/po-settlement/src/lib.rs`` and checks rules that JSON Schema alone
cannot express, such as duplicate line IDs and checked i128 product/total
overflow. PO payloads may be a ``LineInput`` array or an object with a
``lines`` array. Receipt payloads are objects with ``receipt_id`` and a
``quantities`` array.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

MAX_LINES = 8
MIN_LINE_ID = 1
MIN_QUANTITY = 1
MIN_RECEIPT_ID = 1
U32_MAX = 2**32 - 1
U64_MAX = 2**64 - 1
I128_MAX = 2**127 - 1

PO_LINE_KEYS = {"line_id", "ordered_quantity", "unit_price"}
RECEIPT_LINE_KEYS = {"line_id", "quantity_delta"}
BASE10_INTEGER = re.compile(r"^[+-]?[0-9]+$")


class PayloadError(Exception):
    """A payload validation failure with a human-readable diagnostic."""


def parse_bounded_integer(
    value: Any,
    label: str,
    minimum: int,
    maximum: int,
    *,
    allow_string: bool = False,
) -> int:
    if isinstance(value, bool):
        raise PayloadError(f"{label} must be an integer, not a boolean")
    if isinstance(value, str) and allow_string:
        if not BASE10_INTEGER.fullmatch(value):
            raise PayloadError(f"{label} must be a base-10 integer string, got {value!r}")
        parsed = int(value)
    elif isinstance(value, int):
        parsed = value
    elif isinstance(value, str):
        raise PayloadError(f"{label} must be a JSON integer, got string {value!r}")
    else:
        raise PayloadError(f"{label} must be an integer, got {type(value).__name__}")
    if parsed < minimum or parsed > maximum:
        raise PayloadError(f"{label} must be between {minimum} and {maximum}, got {parsed}")
    return parsed


def parse_line_id(value: Any, label: str) -> int:
    return parse_bounded_integer(value, label, MIN_LINE_ID, U32_MAX)


def parse_quantity(value: Any, label: str) -> int:
    return parse_bounded_integer(value, label, MIN_QUANTITY, U64_MAX)


def parse_unit_price(value: Any, label: str) -> int:
    return parse_bounded_integer(value, label, 1, I128_MAX, allow_string=True)


def require_object_keys(
    record: Any, label: str, required: set[str], allowed: set[str]
) -> dict[str, Any]:
    if not isinstance(record, dict):
        raise PayloadError(f"{label} must be a JSON object")
    missing = sorted(required - record.keys())
    if missing:
        raise PayloadError(f"{label} is missing required field(s): {', '.join(missing)}")
    unknown = sorted(record.keys() - allowed)
    if unknown:
        raise PayloadError(f"{label} has unknown field(s): {', '.join(unknown)}")
    return record


def extract_po_lines(data: Any) -> list[Any]:
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        if "lines" not in data:
            raise PayloadError("PO payload must be a line array or an object with a 'lines' array")
        lines = data["lines"]
        if not isinstance(lines, list):
            raise PayloadError("PO 'lines' must be a JSON array")
        return lines
    raise PayloadError("PO payload must be a line array or an object with a 'lines' array")


def validate_po(data: Any) -> None:
    records = extract_po_lines(data)
    if not records:
        raise PayloadError("PO payload must contain between 1 and 8 lines, got 0")
    if len(records) > MAX_LINES:
        raise PayloadError(
            f"PO payload must contain between 1 and {MAX_LINES} lines, got {len(records)}"
        )

    seen_line_ids: set[int] = set()
    total_value = 0
    for index, record in enumerate(records):
        label = f"PO line at index {index}"
        line = require_object_keys(record, label, PO_LINE_KEYS, PO_LINE_KEYS)
        line_id = parse_line_id(line["line_id"], f"{label} line_id")
        if line_id in seen_line_ids:
            raise PayloadError(f"PO line at index {index} has duplicate line_id {line_id}")
        seen_line_ids.add(line_id)

        ordered_quantity = parse_quantity(
            line["ordered_quantity"], f"PO line {line_id} ordered_quantity"
        )
        unit_price = parse_unit_price(line["unit_price"], f"PO line {line_id} unit_price")
        line_value = ordered_quantity * unit_price
        if line_value > I128_MAX:
            raise PayloadError(
                f"PO line {line_id} product ordered_quantity * unit_price overflows i128"
            )
        total_value += line_value
        if total_value > I128_MAX:
            raise PayloadError("PO total value overflows i128")


def validate_receipt(data: Any) -> None:
    if not isinstance(data, dict):
        raise PayloadError("receipt payload must be a JSON object")
    if "receipt_id" not in data:
        raise PayloadError("receipt payload is missing required field: receipt_id")
    if "quantities" not in data:
        raise PayloadError("receipt payload is missing required field: quantities")

    parse_bounded_integer(data["receipt_id"], "receipt_id", MIN_RECEIPT_ID, U64_MAX)
    quantities = data["quantities"]
    if not isinstance(quantities, list):
        raise PayloadError("receipt 'quantities' must be a JSON array")
    if not quantities:
        raise PayloadError("receipt payload must contain between 1 and 8 quantities, got 0")
    if len(quantities) > MAX_LINES:
        raise PayloadError(
            f"receipt payload must contain between 1 and {MAX_LINES} quantities, "
            f"got {len(quantities)}"
        )

    seen_line_ids: set[int] = set()
    for index, record in enumerate(quantities):
        label = f"receipt quantity at index {index}"
        quantity = require_object_keys(record, label, RECEIPT_LINE_KEYS, RECEIPT_LINE_KEYS)
        line_id = parse_line_id(quantity["line_id"], f"{label} line_id")
        if line_id in seen_line_ids:
            raise PayloadError(f"receipt quantity at index {index} has duplicate line_id {line_id}")
        seen_line_ids.add(line_id)
        parse_quantity(quantity["quantity_delta"], f"receipt line {line_id} quantity_delta")


def validate_file(path: Path, kind: str) -> list[str]:
    try:
        with path.open(encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError:
        return [f"{path}: file not found"]
    except OSError as exc:
        return [f"{path}: cannot read file: {exc}"]
    except json.JSONDecodeError as exc:
        return [
            f"{path}: malformed JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}"
        ]

    try:
        if kind == "po":
            validate_po(data)
        else:
            validate_receipt(data)
    except PayloadError as exc:
        return [f"{path}: {exc}"]
    return []


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Validate offline ProcureSettle PO and receipt JSON payloads.",
        epilog=(
            "Example: python3 scripts/validate-payloads.py "
            "--po schemas/examples/valid-po.json "
            "--receipt schemas/examples/valid-receipt.json"
        ),
    )
    parser.add_argument(
        "--po",
        dest="po_files",
        action="extend",
        nargs="+",
        type=Path,
        default=[],
        metavar="PATH",
        help="one or more PO payload JSON files (repeat the flag or pass multiple paths)",
    )
    parser.add_argument(
        "--receipt",
        dest="receipt_files",
        action="extend",
        nargs="+",
        type=Path,
        default=[],
        metavar="PATH",
        help="one or more receipt payload JSON files (repeat the flag or pass multiple paths)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if not args.po_files and not args.receipt_files:
        print("error: provide at least one --po or --receipt payload file", file=sys.stderr)
        return 1

    errors: list[str] = []
    for path in args.po_files:
        errors.extend(validate_file(path, "po"))
    for path in args.receipt_files:
        errors.extend(validate_file(path, "receipt"))

    if errors:
        for error in errors:
            print(f"error: {error}", file=sys.stderr)
        return 1

    for path in args.po_files:
        print(f"valid PO payload: {path}")
    for path in args.receipt_files:
        print(f"valid receipt payload: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
