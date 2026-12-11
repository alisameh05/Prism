"""Export frozen training expectations and verify them with installed model handles."""

import hashlib
import math
from pathlib import Path
from typing import Any, Sequence

import numpy as np

from core.bundle_loader import load_bundle, resolve_contained_file
from core.calibration import BundleCalibration
from core.contracts import MODEL_IDS, PARITY_ATOL, PARITY_RTOL, ArtifactValidationError, LabelMap

from .benchmark_verification import _read_object, _same_json
from .data_prep.wamm import PreparationError
from .held_out import _load_frozen_shared_state, _load_winner
from .measure_baselines import save_evidence

PARITY_FIXTURES = "evidence/parity_fixtures.json"
SCHEMA_VERSION = 1
STAGE = "verify_parity"

# Whole synthetic requests keep dataset records and credentials out of the fixtures.
# Keep these paired with the schema version so the verifier can require full coverage.
SANITIZED_REQUESTS = {
    "get-status": "GET /status?format=json HTTP/1.1\r\nHost: example.invalid\r\n\r\n",
    "post-note": (
        "POST /notes HTTP/1.1\r\nHost: example.invalid\r\nContent-Type: text/plain; charset=utf-8\r\n\r\n"
        'Café, "sample note"\n'
    ),
}


def _expected_scores(model_id: str, predict: Any, vectors: np.ndarray, calibration: BundleCalibration | None) -> np.ndarray:
    """Frozen-model probabilities, calibrated the way the installed handle will calibrate them."""

    item = None if calibration is None else calibration.for_model(model_id)
    if item is None:
        return predict(vectors)
    if model_id == "decision_tree":
        return predict(vectors, smoothing=float(item.smoothing or 0.0))
    return item.apply_to_probabilities(predict(vectors))


def write_parity_fixtures(
    handoff: Path, staged: Path, bundle_id: str, freeze: dict[str, Any], calibration: BundleCalibration | None = None,
) -> None:
    """Generate expectations from the verified M6 handoff for the staged export."""
    preprocessor, labels = _load_frozen_shared_state(handoff / "shared", freeze["inputs"], stage="export_bundle")
    feature_order = list(preprocessor.feature_names)
    class_order = [label.class_id for label in labels.classes]

    vectors = preprocessor.transform(list(SANITIZED_REQUESTS.values()))
    winners = {
        winner["family"]: (
            winner["model_revision"],
            _expected_scores(
                winner["family"],
                _load_winner(
                    handoff / "selection", winner, len(feature_order), len(class_order), stage="export_bundle",
                ).predict,
                vectors, calibration,
            ),
        )
        for winner in freeze["winners"]
    }
    fixtures = {}
    for row_index, (fixture_id, request_text) in enumerate(SANITIZED_REQUESTS.items()):
        vector = vectors[row_index]
        predictions = {}
        for model_id, (revision, scores) in winners.items():
            probabilities = scores[row_index]
            class_index = int(probabilities.argmax())
            label = labels.by_index(class_index)
            predictions[model_id] = {
                "probabilities": probabilities.tolist(),
                "class_id": label.class_id,
                "class_label": label.display_label,
                "classification": labels.classification_for(label.class_id),
                "confidence": float(probabilities[class_index]),
                "model_version": revision,
            }
        fixtures[fixture_id] = {"request_text": request_text, "feature_vector": vector.tolist(), "models": predictions}

    path = staged / PARITY_FIXTURES
    path.parent.mkdir(exist_ok=True)
    save_evidence(path, {
        "schema_version": SCHEMA_VERSION, "bundle_id": bundle_id,
        "feature_order": feature_order, "class_order": class_order, "fixtures": fixtures,
    })


def _vector_matches(actual: np.ndarray, expected: Any) -> bool:
    return actual.shape == (len(expected),) and np.allclose(actual, expected, rtol=PARITY_RTOL, atol=PARITY_ATOL)


def _finite_vector(value: Any, length: int) -> bool:
    return isinstance(value, list) and len(value) == length and all(
        type(item) in (int, float) and math.isfinite(item) for item in value
    )


def _confidence_matches(confidence: object, expected: float) -> bool:
    return (
        isinstance(confidence, (int, float))
        and not isinstance(confidence, bool)
        and 0 <= confidence <= 1
        and math.isclose(confidence, expected, rel_tol=0, abs_tol=PARITY_ATOL)
    )


def read_parity_fixtures(
    bundle_dir: Path, bundle_id: str, feature_order: Sequence[str], labels: LabelMap,
    *, expected_sha256: str | None = None,
) -> dict[str, Any]:
    """Read and validate the frozen fixture matrix before evaluating any predictions."""
    try:
        root = bundle_dir.resolve(strict=True)
        path = resolve_contained_file(root, PARITY_FIXTURES, missing_code="PARITY_FIXTURES_MISSING")
        contents = path.read_bytes()
        if expected_sha256 is not None and (digest := hashlib.sha256(contents).hexdigest()) != expected_sha256:
            raise PreparationError(STAGE, "fixture_digest_mismatch", f"Installed fixture SHA-256 is {digest}.")
        report = _read_object(contents)
        if not _same_json(report.get("schema_version"), SCHEMA_VERSION):
            raise PreparationError(STAGE, "fixture_schema_mismatch", "Unsupported parity fixture schema version.")
        if report.get("bundle_id") != bundle_id:
            raise PreparationError(STAGE, "fixture_identity_mismatch", "Parity fixture bundle ID differs.")
        if report.get("feature_order") != list(feature_order):
            raise PreparationError(STAGE, "fixture_feature_order_mismatch", "Parity fixture feature order differs.")
        if report.get("class_order") != [label.class_id for label in labels.classes]:
            raise PreparationError(STAGE, "fixture_class_order_mismatch", "Parity fixture class order differs.")

        fixtures = report.get("fixtures")
        if not isinstance(fixtures, dict) or fixtures.keys() != SANITIZED_REQUESTS.keys():
            available = fixtures if isinstance(fixtures, dict) else {}
            missing = [fixture_id for fixture_id in SANITIZED_REQUESTS if fixture_id not in available]
            message = (
                f"Missing fixtures and their model expectations for {', '.join(missing)} / {', '.join(MODEL_IDS)}."
                if missing else "Parity fixture membership differs."
            )
            raise PreparationError(STAGE, "fixture_identity_mismatch", message)
        for fixture_id, request_text in SANITIZED_REQUESTS.items():
            fixture = fixtures[fixture_id]
            if not isinstance(fixture, dict) or fixture.get("request_text") != request_text:
                raise PreparationError(STAGE, "fixture_identity_mismatch", f"Request differs for {fixture_id}.")
            if not _finite_vector(fixture.get("feature_vector"), len(feature_order)):
                raise PreparationError(STAGE, "feature_mismatch", f"Invalid expected feature vector for {fixture_id}.")
            models = fixture.get("models")
            if not isinstance(models, dict) or models.keys() != set(MODEL_IDS):
                available = models if isinstance(models, dict) else {}
                missing = [model_id for model_id in MODEL_IDS if model_id not in available]
                message = (
                    f"Missing model expectations for {fixture_id} / {', '.join(missing)}."
                    if missing else f"Model coverage differs for {fixture_id}."
                )
                raise PreparationError(STAGE, "fixture_model_coverage_mismatch", message)
            for model_id in MODEL_IDS:
                expected = models[model_id]
                context = f"{fixture_id} / {model_id}"
                if not isinstance(expected, dict):
                    raise PreparationError(STAGE, "invalid_model_expectation", f"Expected prediction is missing for {context}.")
                probabilities = expected.get("probabilities")
                if (
                    not isinstance(probabilities, list)
                    or not _finite_vector(probabilities, len(labels.classes))
                    or not all(0 <= probability <= 1 for probability in probabilities)
                    or not math.isclose(sum(probabilities), 1, abs_tol=PARITY_ATOL, rel_tol=0)
                ):
                    raise PreparationError(STAGE, "probability_mismatch", f"Invalid expected probabilities for {context}.")
                winning_probability = max(probabilities)
                label = labels.by_index(probabilities.index(winning_probability))
                if (
                    expected.get("class_id") != label.class_id
                    or expected.get("class_label") != label.display_label
                    or expected.get("classification") != labels.classification_for(label.class_id)
                    or not isinstance(expected.get("model_version"), str) or not expected["model_version"].strip()
                ):
                    raise PreparationError(STAGE, "invalid_model_expectation", f"Invalid class or model revision for {context}.")
                if not _confidence_matches(expected.get("confidence"), winning_probability):
                    raise PreparationError(STAGE, "confidence_mismatch", f"Invalid expected confidence for {context}.")
        return fixtures
    except ArtifactValidationError as exc:
        raise PreparationError(STAGE, exc.code.lower(), exc.safe_message) from None
    except (OSError, OverflowError, RecursionError, ValueError):
        raise PreparationError(STAGE, "invalid_fixtures", "Cannot read the installed parity fixtures.") from None


def verify_parity_fixtures(bundle_dir: Path) -> None:
    """Reopen the installation and reject drift against its recorded training expectations."""
    try:
        root = bundle_dir.resolve(strict=True)
        bundle = load_bundle(root)
        manifest, preprocessor, labels = bundle.manifest, bundle.preprocessor, bundle.label_map
        if manifest is None or preprocessor is None or labels is None:
            raise PreparationError(STAGE, "bundle_invalid", "Cannot reopen the installed bundle and its shared artifacts.")

        fixtures = read_parity_fixtures(root, manifest.bundle_id, preprocessor.feature_names, labels)
        # Match the backend inference service's floating-point failure policy.
        with np.errstate(over="raise", invalid="raise", divide="raise"):

            for fixture_id, request_text in SANITIZED_REQUESTS.items():
                fixture = fixtures[fixture_id]
                vector = preprocessor.transform_one(request_text)
                if not _vector_matches(vector, fixture["feature_vector"]):
                    raise PreparationError(STAGE, "feature_mismatch", f"Ordered feature vector differs for {fixture_id}.")

                for model_id in MODEL_IDS:
                    model = bundle.models[model_id]
                    handle = model.handle
                    if model.status != "ready" or model.source != "trained" or handle is None:
                        raise PreparationError(STAGE, "model_unavailable", f"Cannot reopen trained model {model_id}.")
                    expected = fixture["models"][model_id]
                    context = f"{fixture_id} / {model_id}"
                    if not _vector_matches(handle.predict_proba(vector), expected["probabilities"]):
                        raise PreparationError(STAGE, "probability_mismatch", f"Ordered probabilities differ for {context}.")
                    class_index, confidence = handle.predict(vector)
                    label = labels.by_index(class_index)
                    if (
                        label.class_id != expected["class_id"] or label.display_label != expected["class_label"]
                        or labels.classification_for(label.class_id) != expected["classification"]
                        or handle.model_version != expected["model_version"]
                    ):
                        raise PreparationError(STAGE, "prediction_mismatch", f"Class or model revision differs for {context}.")
                    if not math.isclose(confidence, expected["confidence"], rel_tol=0.0, abs_tol=PARITY_ATOL):
                        raise PreparationError(STAGE, "confidence_mismatch", f"Confidence differs for {context}.")
    except PreparationError:
        raise
    except ArtifactValidationError as exc:
        raise PreparationError(STAGE, exc.code.lower(), exc.safe_message) from None
    except FloatingPointError:
        raise PreparationError(STAGE, "inference_failed", "Installed preprocessing or prediction failed numerically.") from None
    except (AttributeError, IndexError, KeyError, OSError, OverflowError, RuntimeError, TypeError, ValueError):
        raise PreparationError(STAGE, "invalid_fixtures", "Cannot read or evaluate the installed parity fixtures.") from None
