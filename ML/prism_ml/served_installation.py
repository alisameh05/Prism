"""Verify the installed fixture matrix against the production API's model registry."""

from dataclasses import dataclass
import hashlib
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from typing import Any
import warnings

from backend.config import load_settings
from backend.main import create_app
from backend.services.registry import ModelRegistry
from backend.storage import StorageError
from core.contracts import MODEL_IDS, require_non_empty_str, require_sha256_hex

from .benchmark_verification import _read_object
from .data_prep.wamm import PreparationError
from .parity_fixtures import read_parity_fixtures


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


def verify_served_installation(install_dir: Path, receipt_path: Path) -> dict[str, Any]:
    """Start the configured application and bind its registry and fixtures to the M7 receipt."""
    receipt = _read_receipt(receipt_path)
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
                except PreparationError as exc:
                    raise PreparationError(STAGE, exc.reason, exc.safe_message) from None
                for fixture_id, fixture in fixtures.items():
                    for model_id, version in receipt.model_versions.items():
                        if fixture["models"][model_id]["model_version"] != version:
                            raise PreparationError(
                                STAGE, "fixture_revision_mismatch", f"Fixture revision differs for {fixture_id} / {model_id}.",
                            )
    except (OSError, StorageError):
        raise PreparationError(STAGE, "startup_failed", "Cannot start or clean up the disposable API storage.") from None

    report = {
        "status": "verified",
        "generation_id": generation_id,
        "fixture_sha256": receipt.fixture_sha256,
        "models": models,
        "fixture_count": len(fixtures),
        "expected_comparisons": len(fixtures) * len(models),
    }
    # Bundle v1 allows free-form IDs. Keep paths and arbitrary text out of diagnostics.
    if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", receipt.bundle_id):
        report["bundle_id"] = receipt.bundle_id
    else:
        report["bundle_id_sha256"] = hashlib.sha256(receipt.bundle_id.encode("utf-8", errors="surrogatepass")).hexdigest()
    return report
