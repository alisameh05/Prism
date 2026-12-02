"""Command-line entry point for Prism offline ML workflows."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
from typing import Sequence

from .data_prep.prepare import prepare
from .data_prep.wamm import PreparationError, SourceSpec, WAMM_SOURCE
from .frozen_split import freeze_split, verify_split
from .split_allocation import DEFAULT_SEED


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

    split = subparsers.add_parser("split", help="Freeze train, validation and test membership from a complete M1 handoff.")
    verify = subparsers.add_parser("verify-split", help="Verify a frozen split against its complete M1 handoff.")
    for command in (split, verify):
        command.add_argument("--handoff-dir", type=Path, required=True, help="Directory containing the complete M1 handoff.")
    split.add_argument("--output-dir", type=Path, required=True, help="Fresh local directory for the frozen split.")
    split.add_argument("--seed", type=int, default=DEFAULT_SEED, help=f"Unsigned allocation seed (default {DEFAULT_SEED}).")
    verify.add_argument("--split-dir", type=Path, required=True, help="Directory containing the frozen split.")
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

    try:
        if args.command == "split":
            manifest = freeze_split(args.handoff_dir, args.output_dir, seed=args.seed, source=source)
        else:
            manifest = verify_split(args.split_dir, args.handoff_dir, source=source).manifest
    except PreparationError as exc:
        print(f"[{exc.stage}] {exc.reason}: {exc.safe_message}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("[split] interrupted: The split workflow was interrupted.", file=sys.stderr)
        return 1

    print(f"Frozen split verified. Run ID={manifest['run_id']}, rows={manifest['retained_rows']}, groups={manifest['groups']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
