"""Compare the production preprocessor and prediction API with frozen training expectations."""

from dataclasses import dataclass
import hashlib
import math
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from typing import Any, Literal, TypedDict
import warnings

from httpx import RequestError
import numpy as np

from backend.config import load_settings
from backend.main import create_app
from backend.services.registry import ModelRegistry
from backend.storage import StorageError
from core.contracts import MODEL_IDS, PARITY_ATOL, require_non_empty_str, require_sha256_hex
from core.features import Preprocessor

from .benchmark_verification import _read_object
from .data_prep.wamm import PreparationError
from .parity_fixtures import SANITIZED_REQUESTS, _vector_matches, read_parity_fixtures


STAGE = "verify-served-installation"

# The pinned test transport warns on import and includes its absolute module path.
with warnings.catch_warnings():
    warnings.filterwarnings(
        "ignore", message=r"Using `httpx` with `starlette\.testclient` is deprecated", category=UserWarning,
    )
    from fastapi.testclient import TestClient


@dataclass(frozen=True)
class QualificationReceipt:
    generation_id: str
    bundle_id: str
    fixture_sha256: str
    model_versions: dict[str, str]


class PairOutcome(TypedDict):
    fixture_id: str
    model_id: str
    status: Literal["not_attempted", "passed", "failed"]
    failed_fields: list[str]


def _index_models(rows: Any, failure: str) -> dict[str, dict[str, Any]]:
    if not isinstance(rows, list):
        raise PreparationError(STAGE, failure, "Expected a list of model families.")
    indexed: dict[str, dict[str, Any]] = {}
    for row in rows:
        model_id = row.get("model_id") if isinstance(row, dict) else None
        if not isinstance(model_id, str) or model_id not in MODEL_IDS or model_id in indexed:
            raise PreparationError(STAGE, failure, "Unexpected or repeated model family.")
        indexed[model_id] = row
    return indexed


def _read_receipt(path: Path) -> QualificationReceipt:
    try:
        receipt = _read_object(path.read_bytes())
        inspection = receipt["inspection"]
        if receipt["status"] != "qualified":
            raise ValueError
        bundle_id = require_non_empty_str(inspection["bundle_id"], "BUNDLE_ID", "Invalid bundle ID.")
        generation_id = require_sha256_hex(receipt["generation_id"], "GENERATION_ID", "Invalid generation ID.")
        fixture_sha256 = require_sha256_hex(
            inspection["sha256"]["parity_fixtures"], "FIXTURE_SHA256", "Invalid parity fixture SHA-256.",
        )
        models = _index_models(inspection["trained_readiness"], "invalid_receipt")
    except (KeyError, OSError, RecursionError, TypeError, ValueError):
        raise PreparationError(
            STAGE, "invalid_receipt", "Cannot read the generation, bundle or fixture digest from the M7 receipt.",
        ) from None

    versions: dict[str, str] = {}
    for model_id in MODEL_IDS:
        row = models.get(model_id, {})
        revision = row.get("model_version")
        if (
            row.get("status") != "ready" or row.get("source") != "trained"
            or not isinstance(revision, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", revision)
        ):
            raise PreparationError(STAGE, "invalid_receipt", f"Missing qualified trained revision for {model_id}.")
        versions[model_id] = revision
    return QualificationReceipt(generation_id, bundle_id, fixture_sha256, versions)


def _verify_model_registry(client: TestClient, versions: dict[str, str]) -> list[dict[str, str]]:
    response = client.get("/api/v1/models")
    if response.status_code != 200:
        raise PreparationError(STAGE, "registry_http_error", f"Model registry returned HTTP {response.status_code}.")
    try:
        rows = _read_object(response.content)
    except (RecursionError, ValueError):
        raise PreparationError(STAGE, "invalid_registry", "Cannot read the public model registry response.") from None
    models = _index_models(rows.get("models"), "invalid_registry")
    verified = []
    for model_id, expected_version in versions.items():
        row = models.get(model_id, {})
        status, source, version = row.get("status"), row.get("source"), row.get("model_version")
        if status != "ready" or source != "trained":
            raise PreparationError(STAGE, "registry_model_unavailable", f"Public registry lacks a ready trained {model_id}.")
        if version != expected_version:
            raise PreparationError(STAGE, "registry_revision_mismatch", f"Public registry revision differs for {model_id}.")
        verified.append({"model_id": model_id, "status": status, "source": source, "model_version": version})
    return verified


def _check_features(preprocessor: Preprocessor, fixture: dict[str, Any]) -> bool:
    try:
        # The fixture reader already validates feature names, order and finite expected values.
        with np.errstate(over="raise", invalid="raise", divide="raise"):
            vector = preprocessor.transform_one(fixture["request_text"])
            return _vector_matches(vector, fixture["feature_vector"])
    except (ArithmeticError, ValueError):
        return False


def _prediction_differences(
    client: TestClient, model_id: str, request_text: str, expected: dict[str, Any],
) -> list[str]:
    try:
        response = client.post("/api/v1/predictions", json={"model_id": model_id, "request_text": request_text})
    except RequestError:
        return ["http_response"]
    if response.status_code != 200:
        return ["http_status"]
    try:
        body = _read_object(response.content)
    except (RecursionError, ValueError):
        return ["response_json"]

    fields = {
        "model_id": model_id,
        "model_version": expected["model_version"],
        "source": "trained",
        "class_id": expected["class_id"],
        "class_label": expected["class_label"],
        "classification": expected["classification"],
    }
    differences = [field for field, value in fields.items() if body.get(field) != value]
    confidence = body.get("confidence")
    if (
        not isinstance(confidence, (int, float))
        or isinstance(confidence, bool)
        or not 0 <= confidence <= 1
        or not math.isclose(confidence, expected["confidence"], rel_tol=0, abs_tol=PARITY_ATOL)
    ):
        differences.append("confidence")
    return differences


def verify_served_installation(install_dir: Path, receipt_path: Path) -> dict[str, Any]:
    """Verify every required fixture and family against the receipt-bound installation."""
    receipt = _read_receipt(receipt_path)
    pairs: dict[tuple[str, str], PairOutcome] = {
        (fixture_id, model_id): {
            "fixture_id": fixture_id, "model_id": model_id, "status": "not_attempted", "failed_fields": [],
        }
        for fixture_id in SANITIZED_REQUESTS for model_id in MODEL_IDS
    }
    feature_checks = []
    failure = None
    try:
        with TemporaryDirectory(prefix="prism-served-installation-") as scratch:
            try:
                settings = load_settings({
                    "PRISM_INSTALL_DIR": str(install_dir),
                    "PRISM_ALLOW_MOCKS": "false",
                    "PRISM_DB_PATH": str(Path(scratch) / "prism.sqlite3"),
                })
            except ValueError:
                raise PreparationError(STAGE, "installation_unavailable", "Cannot resolve the active installation.") from None

            # Both component paths come from the single pointer read by load_settings.
            generation_id = settings.bundle_dir.parent.name
            app = create_app(settings)
            with TestClient(app, base_url="http://127.0.0.1:8000", raise_server_exceptions=False) as client:
                registry: ModelRegistry = app.state.registry
                if registry.bundle_id is None:
                    raise PreparationError(STAGE, "installation_unavailable", f"Cannot load bundle in generation {generation_id}.")
                if generation_id != receipt.generation_id:
                    raise PreparationError(STAGE, "generation_mismatch", f"Active generation {generation_id} differs from the receipt.")
                if registry.bundle_id != receipt.bundle_id:
                    raise PreparationError(STAGE, "bundle_mismatch", "Running app bundle ID differs from the receipt.")
                models = _verify_model_registry(client, receipt.model_versions)
                model = registry.get_model(MODEL_IDS[0])
                if model.preprocessor is None or model.label_map is None:
                    raise PreparationError(STAGE, "installation_unavailable", "Cannot load the installed feature or class order.")
                try:
                    fixtures = read_parity_fixtures(
                        settings.bundle_dir, receipt.bundle_id, model.preprocessor.feature_names,
                        model.label_map, expected_sha256=receipt.fixture_sha256,
                    )
                    for fixture_id, fixture in fixtures.items():
                        for model_id, version in receipt.model_versions.items():
                            if fixture["models"][model_id]["model_version"] != version:
                                raise PreparationError(
                                    STAGE, "fixture_revision_mismatch",
                                    f"Fixture model_version differs for {fixture_id} / {model_id}.",
                                )
                except PreparationError as exc:
                    failure = {"reason": exc.reason, "message": exc.safe_message}
                else:
                    for fixture_id, fixture in fixtures.items():
                        features_match = _check_features(model.preprocessor, fixture)
                        feature_checks.append({"fixture_id": fixture_id, "status": "passed" if features_match else "failed"})
                        for model_id, expected in fixture["models"].items():
                            differences = _prediction_differences(client, model_id, fixture["request_text"], expected)
                            if not features_match:
                                differences.insert(0, "feature_vector")
                            outcome = pairs[fixture_id, model_id]
                            outcome["status"] = "failed" if differences else "passed"
                            outcome["failed_fields"] = differences
    except (OSError, StorageError):
        raise PreparationError(STAGE, "startup_failed", "Cannot start or clean up the disposable API storage.") from None

    attempted = sum(outcome["status"] != "not_attempted" for outcome in pairs.values())
    passing = sum(outcome["status"] == "passed" for outcome in pairs.values())
    report: dict[str, Any] = {
        "status": "verified" if pairs and passing == len(pairs) else "failed",
        "generation_id": generation_id,
        "fixture_sha256": receipt.fixture_sha256,
        "models": models,
        "fixture_count": len(SANITIZED_REQUESTS),
        "feature_checks": feature_checks,
        "expected_comparisons": len(pairs),
        "attempted_comparisons": attempted,
        "passing_comparisons": passing,
        "comparisons": list(pairs.values()),
    }
    if failure is not None:
        report["failure"] = failure
    # Bundle v1 allows free-form IDs. Keep paths and arbitrary text out of diagnostics.
    if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", receipt.bundle_id):
        report["bundle_id"] = receipt.bundle_id
    else:
        report["bundle_id_sha256"] = hashlib.sha256(receipt.bundle_id.encode("utf-8", errors="surrogatepass")).hexdigest()
    return report
