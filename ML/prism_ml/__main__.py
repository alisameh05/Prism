"""Command-line entry point for Prism offline ML workflows."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
from typing import Sequence

from .data_prep.prepare import prepare
from .data_prep.wamm import PreparationError, SourceSpec, WAMM_SOURCE


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level prism_ml CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="prism_ml",
        description="Offline dataset preparation, training, and evaluation CLI for Prism.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    prep = subparsers.add_parser(
        "prepare",
        help="Verify and group the compressed WAMM dataset for the M2 handoff.",
    )
    prep.add_argument(
        "--archive",
        type=Path,
        required=True,
        help="Path to local compressed WAMM .db.xz archive.",
    )
    prep.add_argument(
        "--output-dir",
        type=Path,
        required=True,
        help="Fresh output directory for M1 evidence, prepared rows, and the handoff manifest.",
    )
    return parser


def main(argv: Sequence[str] | None = None, *, source: SourceSpec = WAMM_SOURCE) -> int:
    """Run the prism_ml CLI and return a process exit code."""
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "prepare":
        try:
            result = prepare(args.archive, args.output_dir, source=source)
        except PreparationError as exc:
            print(f"[{exc.stage}] {exc.reason}: {exc.safe_message}", file=sys.stderr)
            return 1

        print(
            f"M1 prepare complete: input={result.input_rows}, "
            f"retained={result.retained_rows}, rejected={result.rejected_rows}, "
            f"output_dir={result.output_dir}"
        )
        return 0

    parser.error(f"Unknown command: {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
