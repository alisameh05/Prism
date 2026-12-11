"""Command-line entry point for Prism offline ML workflows."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Sequence

from .baseline_jobs import MeasurementRuntime
from .benchmark_verification import BENCHMARK, VERIFICATION, verify_m6_benchmark
from .binary_milestone import (
    BINARY_DECISION_TREE_REPORT,
    BINARY_INPUTS_REPORT,
    BINARY_LOGISTIC_REPORT,
    BINARY_MILESTONE_REPORT,
    publish_binary_inputs,
)
from .bundle_export import export_bundle
from .data_prep.prepare import prepare
from .data_prep.wamm import PreparationError, SourceSpec, WAMM_SOURCE
from .experiment_inputs import prepare_experiment_inputs
from .experiments import (
    DEFAULT_ANN_SETTINGS, DEFAULT_ANN_WIDTHS, DEFAULT_LR_SETTINGS, DEFAULT_TREE_DEPTHS, DEFAULT_TREE_SPLITS, REPORT,
    run_ann_optimizer_study, run_ann_width_study, run_l2_study, run_tree_complexity_study,
)
from .frozen_split import freeze_split, verify_split
from .measure_baselines import measure_baselines
from .offline_installation import install_offline
from .parity_fixtures import verify_parity_fixtures
from .sample_export import export_samples, verify_samples
from .split_allocation import DEFAULT_SEED
from .trainers.train_ann import ANNSettings
from .training_budget import qualify_training_budget, verify_selected_subset
from .training_pilot import DEFAULT_TARGET_ROWS, publish_pilot, verify_pilot
from .held_out import HELD_OUT, PREDICTIONS, score_held_out
from .augmentation import AugmentationSpec
from .validation_selection import FREEZE_REPORT, SELECTION_REPORT, SelectionMeasurement, select_validation_winners
from .winner_costs import COMPUTATIONAL, VALIDATION, WINNER_COSTS, measure_winner_costs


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
    pilot = subparsers.add_parser("pilot", help="Fit and publish shared artifacts for a whole-group training candidate.")
    verify_export = subparsers.add_parser("verify-pilot", help="Verify and load a published training candidate and its artifacts.")
    measure = subparsers.add_parser("measure-baselines", help="Measure three baseline fits on one verified training candidate.")
    budget = subparsers.add_parser("training-budget", help="Measure staged candidates and publish the largest passing subset.")
    verify_selected = subparsers.add_parser("verify-selected-subset", help="Verify the qualified training subset and its artifacts.")
    binary = subparsers.add_parser("binary-milestone", help="Verify binary cohorts and optionally qualify all three classifiers.")
    experiment_inputs = subparsers.add_parser(
        "prepare-experiment-inputs", help="Verify and export the selected training and frozen validation arrays.",
    )
    selection = subparsers.add_parser(
        "select-validation-winners", help="Fit and freeze three winners on verified training and validation inputs.",
    )
    selection.add_argument("--inputs-dir", type=Path, required=True, help="Directory published by prepare-experiment-inputs.")
    selection.add_argument("--inputs-id", required=True, help="SHA-256 printed by prepare-experiment-inputs.")
    selection.add_argument("--split-dir", type=Path, required=True, help="Directory containing the frozen M2 split metadata.")
    selection.add_argument("--selected-dir", type=Path, required=True, help="The selected directory published by training-budget.")
    selection.add_argument("--output-dir", type=Path, required=True, help="Fresh directory for selection evidence.")
    selection.add_argument(
        "--synthetic-rows-per-class", type=int, default=0,
        help="Add this many generated attack rows per attack class, plus matching benign rows, to training only (default 0: none).",
    )
    selection.add_argument("--synthetic-seed", type=int, default=256, help="Seed for the generated rows (default 256).")
    held_out = subparsers.add_parser("score-held-out", help="Verify the validation freeze and score its common test split.")
    costs = subparsers.add_parser("measure-winner-costs", help="Measure frozen winners and export validation and resource records.")
    benchmark = subparsers.add_parser("verify-m6-benchmark", help="Verify frozen M6 evidence and publish a replayable M7 handoff.")
    benchmark.add_argument("--held-out-dir", type=Path, required=True, help="Directory published by score-held-out.")
    benchmark.add_argument("--scoring-id", required=True, help="Recorded SHA-256 printed by score-held-out.")
    benchmark.add_argument("--costs-dir", type=Path, required=True, help="Directory published by measure-winner-costs.")
    benchmark.add_argument("--bundle-id", required=True, help="Bundle v1 ID to associate with the verified evidence.")
    benchmark.add_argument("--benchmark", type=Path, help="Existing M6 benchmark.json to check. Omit to assemble it.")
    for evaluation in (held_out, costs, benchmark):
        evaluation.add_argument("--freeze-dir", type=Path, required=True, help="Directory published by select-validation-winners.")
        evaluation.add_argument("--freeze-id", required=True, help="Recorded SHA-256 of the completed freeze.json.")
        evaluation.add_argument("--handoff-dir", type=Path, required=True, help="Directory containing the complete M1 handoff.")
        evaluation.add_argument("--split-dir", type=Path, required=True, help="Directory containing the frozen M2 split.")
        evaluation.add_argument("--selected-dir", type=Path, required=True, help="The selected directory published by training-budget.")
        evaluation.add_argument("--output-dir", type=Path, required=True, help="Fresh directory for evaluation evidence.")
    bundle = subparsers.add_parser("export-bundle", help="Install Bundle v1 from the verified M6 handoff.")
    bundle.add_argument("--handoff-dir", type=Path, required=True, help="Directory published by verify-m6-benchmark.")
    bundle.add_argument("--verification-id", required=True, help="Recorded SHA-256 of the verified verification.json.")
    bundle.add_argument("--output-dir", type=Path, required=True, help="Fresh directory for the installed bundle.")
    bundle.add_argument("--m5-evidence-dir", type=Path, help="M5 qualification directory containing the original study exports.")
    bundle.add_argument("--m5-qualification-id", help="Recorded SHA-256 of the M5 qualification.json.")
    bundle.add_argument("--dataset-handoff-dir", type=Path, help="Original M1 handoff for cleaning and grouping evidence.")
    bundle.add_argument("--training-budget-dir", type=Path, help="Qualified M2 training-budget run for measured subset evidence.")
    bundle.add_argument("--calibration-dir", type=Path, help="Directory published by fit-calibration. Optional.")
    bundle.add_argument("--calibration-id", help="Recorded SHA-256 of that calibration.json.")
    install = subparsers.add_parser("install-offline", help="Verify and publish a complete offline installation.")
    install.add_argument("--install-dir", type=Path, required=True, help="Installation root to create or replace.")
    install.add_argument("--m6-handoff-dir", type=Path, required=True, help="Directory published by verify-m6-benchmark.")
    install.add_argument("--verification-id", required=True, help="Recorded SHA-256 of the verified verification.json.")
    install.add_argument("--dataset-handoff-dir", type=Path, required=True, help="Original M1 handoff.")
    install.add_argument("--split-dir", type=Path, required=True, help="Frozen M2 split for the held-out samples.")
    install.add_argument("--m5-evidence-dir", type=Path, required=True, help="M5 qualification and original study exports.")
    install.add_argument("--m5-qualification-id", required=True, help="Recorded SHA-256 of the M5 qualification.json.")
    install.add_argument("--training-budget-dir", type=Path, help="Qualified M2 training-budget run for measured subset evidence.")
    install.add_argument("--calibration-dir", type=Path, help="Directory published by fit-calibration. Optional.")
    install.add_argument("--calibration-id", help="Recorded SHA-256 of that calibration.json.")
    fit_cal = subparsers.add_parser("fit-calibration", help="Fit calibration on the frozen validation cohort only.")
    fit_cal.add_argument("--inputs-dir", type=Path, required=True, help="Directory published by prepare-experiment-inputs.")
    fit_cal.add_argument("--inputs-id", required=True, help="SHA-256 printed by prepare-experiment-inputs.")
    fit_cal.add_argument("--freeze-dir", type=Path, required=True, help="Directory published by select-validation-winners.")
    fit_cal.add_argument("--freeze-id", required=True, help="Recorded SHA-256 of the completed freeze.json.")
    fit_cal.add_argument("--output-dir", type=Path, required=True, help="Fresh directory for calibration.json and its report.")
    report_cal = subparsers.add_parser(
        "report-calibration-held-out", help="After the freeze, report calibration quality on the held-out cohort (reporting only).",
    )
    report_cal.add_argument("--freeze-dir", type=Path, required=True, help="Directory published by select-validation-winners.")
    report_cal.add_argument("--freeze-id", required=True, help="Recorded SHA-256 of the completed freeze.json.")
    report_cal.add_argument("--handoff-dir", type=Path, required=True, help="Directory containing the complete M1 handoff.")
    report_cal.add_argument("--split-dir", type=Path, required=True, help="Directory containing the frozen M2 split.")
    report_cal.add_argument("--selected-dir", type=Path, required=True, help="The selected directory published by training-budget.")
    report_cal.add_argument("--calibration-dir", type=Path, required=True, help="Directory published by fit-calibration.")
    report_cal.add_argument("--calibration-id", required=True, help="Recorded SHA-256 of that calibration.json.")
    report_cal.add_argument("--output-dir", type=Path, required=True, help="Fresh directory for the report.")
    evidence_cmd = subparsers.add_parser(
        "report-evidence-breakdown", help="After scoring, report held-out recall with and without payload evidence (reporting only).",
    )
    for name, help_text in (
        ("--freeze-dir", "Directory published by select-validation-winners."), ("--handoff-dir", "Directory containing the complete M1 handoff."),
        ("--split-dir", "Directory containing the frozen M2 split."), ("--held-out-dir", "Directory published by score-held-out."),
        ("--output-dir", "Fresh directory for the report."),
    ):
        evidence_cmd.add_argument(name, type=Path, required=True, help=help_text)
    evidence_cmd.add_argument("--freeze-id", required=True, help="Recorded SHA-256 of the completed freeze.json.")
    parity = subparsers.add_parser("verify-parity", help="Verify training expectations against an installed Bundle v1 offline.")
    parity.add_argument("--bundle-dir", type=Path, required=True, help="Installed Bundle v1 directory with parity fixtures.")

    served = subparsers.add_parser(
        "verify-served-installation", help="Check installed features and API predictions against frozen M7 expectations.",
    )
    served.add_argument("--install-dir", type=Path, required=True, help="Offline installation root with a current generation.")
    served.add_argument("--qualification-receipt", type=Path, required=True, help="M7 qualification.json for that generation.")

    probes = subparsers.add_parser(
        "score-manual-probes", help="Score an installed Bundle v1 on the hand-written manual probe sets and apply the gate.",
    )
    probes.add_argument("--bundle-dir", type=Path, required=True, help="Installed Bundle v1 directory.")
    probes.add_argument("--output", type=Path, help="Optional JSON file for the full probe report and gate.")

    dev_probes = subparsers.add_parser(
        "score-dev-probes", help="Score an installed Bundle v1 on the independent dev probe set (config choice only, not a gate).",
    )
    dev_probes.add_argument("--bundle-dir", type=Path, required=True, help="Installed Bundle v1 directory.")
    dev_probes.add_argument("--output", type=Path, help="Optional JSON file for the full dev report and summary.")

    sample_export = subparsers.add_parser("export-samples", help="Export a verified held-out sample pack and demo CSV.")
    sample_check = subparsers.add_parser("verify-samples", help="Reconcile exported samples against frozen test membership.")
    for samples in (sample_export, sample_check):
        samples.add_argument("--bundle-dir", type=Path, required=True, help="Installed Bundle v1 directory.")
        samples.add_argument("--handoff-dir", type=Path, required=True, help="Directory containing the complete M1 handoff.")
        samples.add_argument("--split-dir", type=Path, required=True, help="Directory containing the frozen M2 split.")
    sample_export.add_argument("--output-dir", type=Path, required=True, help="Fresh directory for both samples files.")
    sample_check.add_argument("--samples-dir", type=Path, required=True, help="Directory containing the two exported files.")
    experiment = subparsers.add_parser("experiment", help="Replay a controlled offline training comparison.")
    studies = experiment.add_subparsers(dest="study", required=True)
    optimizers = studies.add_parser("ann-optimizers", help="Compare ANN gradient descent and Adam on verified inputs.")
    regularization = studies.add_parser("l2-regularization", help="Compare weight-only L2 for Logistic Regression and ANN.")
    widths = studies.add_parser("ann-widths", help="Compare ANN learning curves across two hidden widths.")
    tree = studies.add_parser("tree-complexity", help="Compare Decision Tree scores across two controlled sweeps.")
    for study in (optimizers, regularization, widths, tree):
        study.add_argument("--inputs-dir", type=Path, required=True, help="Directory published by prepare-experiment-inputs.")
        study.add_argument("--inputs-id", required=True, help="SHA-256 printed by prepare-experiment-inputs.")
        study.add_argument("--output-dir", type=Path, required=True, help="Fresh directory for experiment evidence.")
    optimizers.add_argument("--epochs", type=int, default=DEFAULT_ANN_SETTINGS.epochs)
    optimizers.add_argument("--hidden-width", type=int, default=DEFAULT_ANN_SETTINGS.hidden_width)
    optimizers.add_argument("--batch-size", type=int, default=DEFAULT_ANN_SETTINGS.batch_size)
    optimizers.add_argument("--learning-rate", type=float, default=DEFAULT_ANN_SETTINGS.learning_rate)
    optimizers.add_argument("--l2", type=float, default=DEFAULT_ANN_SETTINGS.l2)
    optimizers.add_argument("--seed", type=int, default=DEFAULT_ANN_SETTINGS.seed)
    optimizers.add_argument("--loss-target", type=float, default=1.0, help="Predeclared validation-loss target (default 1.0).")
    regularization.add_argument("--positive-l2", type=float, required=True, help="Predeclared positive coefficient for both pairs.")
    regularization.add_argument("--lr-epochs", type=int, default=DEFAULT_LR_SETTINGS.epochs)
    regularization.add_argument("--ann-epochs", type=int, default=DEFAULT_ANN_SETTINGS.epochs)
    widths.add_argument(
        "--hidden-widths", type=int, nargs=2, metavar="WIDTH", default=DEFAULT_ANN_WIDTHS,
        help=f"Two distinct positive widths (default {DEFAULT_ANN_WIDTHS[0]} {DEFAULT_ANN_WIDTHS[1]}).",
    )
    widths.add_argument("--epochs", type=int, default=DEFAULT_ANN_SETTINGS.epochs)
    widths.add_argument("--batch-size", type=int, default=DEFAULT_ANN_SETTINGS.batch_size)
    tree.add_argument(
        "--max-depths", type=int, nargs="+", metavar="DEPTH", default=DEFAULT_TREE_DEPTHS,
        help="Distinct maximum depths at fixed minimum split size (default 4 8 12 16 20).",
    )
    tree.add_argument(
        "--min-samples-splits", type=int, nargs="+", metavar="SAMPLES", default=DEFAULT_TREE_SPLITS,
        help="Distinct minimum split sizes at fixed maximum depth (default 10 25 50 100).",
    )
    for command in (split, verify, pilot, verify_export, measure, budget, verify_selected, binary, experiment_inputs):
        command.add_argument("--handoff-dir", type=Path, required=True, help="Directory containing the complete M1 handoff.")
    split.add_argument("--output-dir", type=Path, required=True, help="Fresh local directory for the frozen split.")
    split.add_argument("--seed", type=int, default=DEFAULT_SEED, help=f"Unsigned allocation seed (default {DEFAULT_SEED}).")
    for command in (verify, pilot, verify_export, measure, budget, verify_selected, binary, experiment_inputs):
        command.add_argument("--split-dir", type=Path, required=True, help="Directory containing the frozen split.")
    pilot.add_argument("--output-dir", type=Path, required=True, help="Fresh local directory for the pilot.")
    pilot.add_argument("--target-rows", type=int, default=DEFAULT_TARGET_ROWS,
                       help=f"Approximate candidate size in rows (default {DEFAULT_TARGET_ROWS}).")
    for command in (verify_export, budget, verify_selected, binary, experiment_inputs):
        command.add_argument("--pilot-dir", type=Path, required=True, help="Directory containing the published pilot.")
    measure.add_argument("--candidate-dir", type=Path, required=True, help="Directory published by the pilot command.")
    measure.add_argument("--output-dir", type=Path, required=True, help="Fresh local directory for aggregate measurements.")
    budget.add_argument("--output-dir", type=Path, required=True, help="Fresh local directory for qualification evidence.")
    verify_selected.add_argument("--budget-dir", type=Path, required=True, help="Directory published by training-budget.")
    experiment_inputs.add_argument("--budget-dir", type=Path, required=True, help="Directory published by training-budget.")
    experiment_inputs.add_argument("--output-dir", type=Path, required=True, help="Fresh directory for the verified cohort arrays.")
    binary.add_argument("--output-dir", type=Path, required=True, help="Fresh local directory for aggregate binary evidence.")
    binary.add_argument("--all-models", action="store_true",
                        help="Fit and evaluate binary Logistic Regression, Decision Tree and ANN in one report.")
    binary.add_argument("--logistic-regression", action="store_true", help="Fit and evaluate binary Logistic Regression.")
    binary.add_argument("--decision-tree", action="store_true", help="Also fit and evaluate the binary Decision Tree.")
    return parser


def main(
    argv: Sequence[str] | None = None, *, source: SourceSpec = WAMM_SOURCE,
    measurement_runtime: MeasurementRuntime | None = None,
    selection_measurement: SelectionMeasurement | None = None,
) -> int:
    """Run the prism_ml CLI and return a process exit code."""
    parser = build_parser()
    arguments = list(sys.argv[1:] if argv is None else argv)
    args = parser.parse_args(arguments)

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
        elif args.command == "verify-split":
            manifest = verify_split(args.split_dir, args.handoff_dir, source=source).manifest
        elif args.command == "binary-milestone":
            report = publish_binary_inputs(
                args.handoff_dir, args.split_dir, args.pilot_dir, args.output_dir,
                source=source, logistic_regression=args.logistic_regression, decision_tree=args.decision_tree,
                all_models=args.all_models,
            )
            for label, cohort, identity in (
                ("Pilot", report["pilot"], "candidate_id"),
                ("Validation", report["validation"], "split_id"),
            ):
                counts = cohort["class_rows"]
                print(f"{label} {cohort[identity]}: normal={counts['normal']}, malicious={counts['malicious']}")
            if args.all_models:
                print(f"All three binary models qualified. Evidence: {BINARY_MILESTONE_REPORT}")
                return 0
            print(f"Binary inputs verified. Evidence: {BINARY_INPUTS_REPORT}")
            if args.logistic_regression:
                print(f"Binary Logistic Regression fit and scored. Evidence: {BINARY_LOGISTIC_REPORT}")
            if args.decision_tree:
                print(f"Binary Decision Tree evaluated. Evidence: {BINARY_DECISION_TREE_REPORT}")
            return 0
        elif args.command == "measure-baselines":
            report = measure_baselines(
                args.handoff_dir, args.split_dir, args.candidate_dir, args.output_dir,
                source=source, runtime=measurement_runtime,
            )
            print(f"Baseline measurement {report['status']}. Evidence: measurement.json")
            for fit in report["fits"]:
                if fit["reason"]:
                    print(f"[{fit['stage']}] {fit['model_id']}: {fit['reason']}", file=sys.stderr)
            return 0 if report["within_budget"] else 1
        elif args.command == "training-budget":
            log = qualify_training_budget(
                args.split_dir, args.handoff_dir, args.pilot_dir, args.output_dir,
                source=source, runtime=measurement_runtime,
            )
            print(
                f"Split {log['split_verification']}. Pilot {log['pilot_verification']}. "
                f"Budget {log['status']}. Evidence: training_budget_log.json"
            )
            if (selected := log["selected"]) is not None:
                print(f"Selected candidate {selected['candidate_id']}, rows={selected['actual_rows']}.")
                return 0
            print(f"[budget] {log.get('publication_failure', log['stop_reason'])}", file=sys.stderr)
            return 1
        elif args.command == "verify-selected-subset":
            selected_candidate = verify_selected_subset(
                args.split_dir, args.handoff_dir, args.pilot_dir, args.budget_dir, source=source,
                allow_controlled_fixture=measurement_runtime is not None,
            )
            selection = selected_candidate.candidate.pilot.manifest
            print(f"Qualified training subset verified. Candidate ID={selection['candidate_id']}, rows={selection['rows']}.")
            return 0
        elif args.command == "prepare-experiment-inputs":
            identity = prepare_experiment_inputs(
                args.handoff_dir, args.split_dir, args.pilot_dir, args.budget_dir, args.output_dir,
                source=source, allow_controlled_fixture=source != WAMM_SOURCE and measurement_runtime is not None,
            )
            print(f"Verified experiment inputs ID: {identity}")
            return 0
        elif args.command == "select-validation-winners":
            try:
                report = select_validation_winners(
                    args.inputs_dir, args.inputs_id, args.split_dir, args.selected_dir, args.output_dir,
                    [sys.executable, "-m", "prism_ml", *arguments], measurement=selection_measurement,
                    augmentation=(
                        AugmentationSpec(args.synthetic_rows_per_class, args.synthetic_seed)
                        if args.synthetic_rows_per_class > 0 else None
                    ),
                )
            except OSError:
                raise PreparationError("selection", "filesystem_error", "Could not read or write selection evidence.") from None
            if report["status"] == "complete":
                print(f"Three validation winners frozen. Evidence: {FREEZE_REPORT}")
                return 0
            print(f"[selection] {report['reason']}: See {SELECTION_REPORT}.", file=sys.stderr)
            return 1
        elif args.command == "score-held-out":
            scoring_id = score_held_out(
                args.freeze_dir, args.freeze_id, args.handoff_dir, args.split_dir, args.selected_dir, args.output_dir,
                [sys.executable, "-m", "prism_ml", *arguments], source=source,
            )
            print(f"Held-out scoring complete. Evidence: {PREDICTIONS}, {HELD_OUT}.")
            print(f"Held-out scoring ID: {scoring_id}")
            return 0
        elif args.command == "measure-winner-costs":
            measure_winner_costs(
                args.freeze_dir, args.freeze_id, args.handoff_dir, args.split_dir, args.selected_dir, args.output_dir,
                [sys.executable, "-m", "prism_ml", *arguments], source=source,
            )
            print(f"Winner costs complete. Evidence: {VALIDATION}, {COMPUTATIONAL}, {WINNER_COSTS}.")
            return 0
        elif args.command == "verify-m6-benchmark":
            verify_m6_benchmark(
                args.freeze_dir, args.freeze_id, args.handoff_dir, args.split_dir, args.selected_dir, args.output_dir,
                held_out_dir=args.held_out_dir, scoring_id=args.scoring_id, costs_dir=args.costs_dir, bundle_id=args.bundle_id,
                benchmark=args.benchmark, source=source,
            )
            print(f"M6 benchmark verified. M7 handoff includes {BENCHMARK} and {VERIFICATION}.")
            return 0
        elif args.command == "export-bundle":
            export_bundle(
                args.handoff_dir, args.verification_id, args.output_dir,
                m5_dir=args.m5_evidence_dir, m5_qualification_id=args.m5_qualification_id,
                dataset_dir=args.dataset_handoff_dir, budget_dir=args.training_budget_dir, source=source,
                calibration_dir=args.calibration_dir, calibration_id=args.calibration_id,
            )
            print("Bundle v1 installed with three trained models.")
            return 0
        elif args.command == "install-offline":
            generation = install_offline(
                args.install_dir, m6_dir=args.m6_handoff_dir, verification_id=args.verification_id,
                dataset_dir=args.dataset_handoff_dir, split_dir=args.split_dir, m5_dir=args.m5_evidence_dir,
                m5_qualification_id=args.m5_qualification_id, budget_dir=args.training_budget_dir, source=source,
                calibration_dir=args.calibration_dir, calibration_id=args.calibration_id,
            )
            print(f"Offline installation verified. Generation ID: {generation.name}")
            return 0
        elif args.command == "fit-calibration":
            from .calibration import fit_calibration

            calibration_id = fit_calibration(args.inputs_dir, args.inputs_id, args.freeze_dir, args.freeze_id, args.output_dir)
            print("Calibration fitted on the validation cohort only.")
            print(f"Calibration ID: {calibration_id}")
            return 0
        elif args.command == "report-calibration-held-out":
            from .calibration import report_held_out_calibration

            report_held_out_calibration(
                args.freeze_dir, args.freeze_id, args.handoff_dir, args.split_dir, args.selected_dir,
                args.calibration_dir, args.calibration_id, args.output_dir, source=source,
            )
            print("Held-out calibration report published (reporting only).")
            return 0
        elif args.command == "report-evidence-breakdown":
            from .payload_evidence import report_evidence_breakdown

            report_evidence_breakdown(
                args.freeze_dir, args.freeze_id, args.handoff_dir, args.split_dir, args.held_out_dir, args.output_dir, source=source,
            )
            print("Evidence breakdown published (reporting only).")
            return 0
        elif args.command == "verify-parity":
            verify_parity_fixtures(args.bundle_dir)
            print("Training-to-runtime parity verified for all three trained models.")
            return 0
        elif args.command == "verify-served-installation":
            from .served_installation import STAGE, verify_served_installation

            report = verify_served_installation(args.install_dir, args.qualification_receipt)
            print(json.dumps(report, indent=2))
            if failure := report.get("failure"):
                print(f"[{STAGE}] {failure['reason']}: {failure['message']}", file=sys.stderr)
            return 0 if report["status"] == "verified" else 1
        elif args.command == "score-manual-probes":
            from .manual_probes import evaluate_probe_gate, score_installed_bundle

            probe_report = score_installed_bundle(args.bundle_dir)
            gate = evaluate_probe_gate(probe_report)
            if args.output is not None:
                args.output.write_text(json.dumps({**probe_report, "gate": gate}, indent=2) + "\n", encoding="utf-8")
            for name, criterion in gate["criteria"].items():
                print(f"{'PASS' if criterion['passed'] else 'FAIL'} {name}")
                for failure in criterion["failures"]:
                    print(f"    {failure}")
            return 0 if gate["passed"] else 1
        elif args.command == "score-dev-probes":
            from .manual_probes import DEV_PROBE_FIXTURE, score_bundle, summarise_dev_scores
            from core.bundle_loader import load_bundle

            dev_report = score_bundle(load_bundle(args.bundle_dir), DEV_PROBE_FIXTURE)
            dev_summary = summarise_dev_scores(dev_report)
            if args.output is not None:
                args.output.write_text(json.dumps({**dev_report, "summary": dev_summary}, indent=2) + "\n", encoding="utf-8")
            for model_id, row in dev_summary.items():
                print(
                    f"{model_id}: attacks flagged {row['attacks_flagged']}/{row['attacks']}, exact class {row['attacks_exact_class']}, "
                    f"normal flagged {row['normals_flagged']}/{row['normals']}; missed {row['missed']}; false alarms {row['false_alarms']}",
                )
            return 0
        elif args.command == "export-samples":
            pack_id = export_samples(args.bundle_dir, args.handoff_dir, args.split_dir, args.output_dir, source=source)
            print(f"Held-out samples exported. Sample pack ID: {pack_id}")
            return 0
        elif args.command == "verify-samples":
            pack_id = verify_samples(args.bundle_dir, args.handoff_dir, args.split_dir, args.samples_dir, source=source)
            print(f"Held-out samples verified. Sample pack ID: {pack_id}")
            return 0
        elif args.command == "experiment" and args.study == "ann-optimizers":
            try:
                settings = ANNSettings(
                    hidden_width=args.hidden_width, epochs=args.epochs, batch_size=args.batch_size,
                    learning_rate=args.learning_rate, l2=args.l2, seed=args.seed,
                )
            except ValueError as exc:
                raise PreparationError("experiment", "invalid_settings", str(exc)) from None
            report = run_ann_optimizer_study(
                args.inputs_dir, args.inputs_id, args.output_dir, settings, args.loss_target,
                [sys.executable, "-m", "prism_ml", *arguments],
            )
            print(f"ANN optimizer comparison {report['status']}. Evidence: {REPORT}")
            return 0 if report["status"] == "complete" else 1
        elif args.command == "experiment" and args.study == "l2-regularization":
            report = run_l2_study(
                args.inputs_dir, args.inputs_id, args.output_dir, args.positive_l2, args.lr_epochs, args.ann_epochs,
                [sys.executable, "-m", "prism_ml", *arguments],
            )
            print(f"L2 regularization comparison {report['status']}. Evidence: {REPORT}")
            return 0 if report["status"] == "complete" else 1
        elif args.command == "experiment" and args.study == "ann-widths":
            report = run_ann_width_study(
                args.inputs_dir, args.inputs_id, args.output_dir, args.hidden_widths, args.epochs, args.batch_size,
                [sys.executable, "-m", "prism_ml", *arguments],
            )
            print(f"ANN hidden-width comparison {report['status']}. Evidence: {REPORT}")
            return 0 if report["status"] == "complete" else 1
        elif args.command == "experiment" and args.study == "tree-complexity":
            report = run_tree_complexity_study(
                args.inputs_dir, args.inputs_id, args.output_dir, args.max_depths, args.min_samples_splits,
                [sys.executable, "-m", "prism_ml", *arguments],
            )
            print(f"Decision Tree complexity comparison {report['status']}. Evidence: {REPORT}")
            return 0 if report["status"] == "complete" else 1
        else:
            if args.command == "pilot":
                export = publish_pilot(args.split_dir, args.handoff_dir, args.output_dir, target_rows=args.target_rows, source=source)
            else:
                export = verify_pilot(args.split_dir, args.handoff_dir, args.pilot_dir, source=source)
            evidence = export.manifest
            print(
                f"Training pilot verified. Candidate ID={evidence['candidate_id']}, rows={evidence['rows']}, "
                f"groups={evidence['groups']}, features={evidence['feature_dimension']}, "
                f"classes={evidence['class_count']}, budget={evidence['budget_status']}"
            )
            return 0
    except PreparationError as exc:
        print(f"[{exc.stage}] {exc.reason}: {exc.safe_message}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print(f"[{args.command}] interrupted: The workflow was interrupted.", file=sys.stderr)
        return 1

    print(f"Frozen split verified. Run ID={manifest['run_id']}, rows={manifest['retained_rows']}, groups={manifest['groups']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
