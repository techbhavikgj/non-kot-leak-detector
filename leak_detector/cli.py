"""Command-line entry for the nightly reconciliation."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from leak_detector.engine import (
    DataError,
    render_digest,
    run_reconciliation,
)


def default_data_dir() -> Path:
    cwd_candidate = Path("data/leak_night")
    if cwd_candidate.is_dir():
        return cwd_candidate
    return Path(__file__).resolve().parent.parent / "data" / "leak_night"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Reconcile kitchen stock, parcel containers, covers, KOT deletions, "
            "and cash close. Prints a nightly owner exception digest."
        )
    )
    parser.add_argument(
        "--data",
        default=str(default_data_dir()),
        help="Folder with one night of POS, kitchen, parcel, covers, and cash exports.",
    )
    parser.add_argument(
        "--format",
        choices=("text", "markdown", "json"),
        default="text",
        help="Digest format. Use json or markdown when piping into an alert or agent.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    data_dir = Path(args.data)
    try:
        report = run_reconciliation(data_dir)
    except DataError as exc:
        print(f"Could not reconcile {data_dir}: {exc}", file=sys.stderr)
        return 2
    print(render_digest(report, args.format))
    return 1 if report["exceptions"] else 0
