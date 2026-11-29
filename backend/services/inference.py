"""Shared offline inference service consumed by manual, simulation, and bulk flows."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import logging
import time
from typing import Any, Callable, Literal

from backend.services.registry import ModelEntry

logger = logging.getLogger("prism.inference")


class ModelUnavailableError(RuntimeError):
    """Selected model is not ready for inference (maps to 503 MODEL_UNAVAILABLE)."""


class PredictionFailedError(RuntimeError):
    """A ready model failed during preprocessing or forward pass (maps to 500 PREDICTION_FAILED)."""


@dataclass(frozen=True)
class InferenceResult:
    """Published v1 prediction outcome returned by the shared inference service."""

    model_id: str
    model_version: str
    source: Literal["trained", "mock"]
    class_id: str
    class_label: str
    classification: Literal["normal", "malicious"]
    confidence: float
    inference_time_ms: float

    def to_prediction_dict(self) -> dict[str, Any]:
        return {
            "model_id": self.model_id,
            "model_version": self.model_version,
            "source": self.source,
            "class_id": self.class_id,
            "class_label": self.class_label,
            "classification": self.classification,
            "confidence": self.confidence,
            "inference_time_ms": self.inference_time_ms,
        }


def _predict_mock(request_text: str) -> tuple[int, float]:
    """Produce a repeatable fixture outcome from inert request text."""
    digest = sha256(request_text.encode("utf-8", errors="surrogatepass")).digest()
    class_index = digest[0] % 2
    return class_index, (0.88, 0.91)[class_index]


def run_inference(
    entry: ModelEntry,
    request_text: str,
    *,
    clock: Callable[[], float] = time.perf_counter,
) -> InferenceResult:
    """Run the resolved provider for one validated request."""

    if not isinstance(request_text, str) or not request_text.strip():
        raise ValueError("request_text must contain at least one non-whitespace character.")

    if (
        entry.status != "ready"
        or entry.model_version is None
        or entry.source is None
        or entry.label_map is None
    ):
        raise ModelUnavailableError("Selected model is currently unavailable.")

    if entry.source == "mock":
        predict = _predict_mock
    else:
        preprocessor, handle = entry.preprocessor, entry.handle
        if preprocessor is None or handle is None:
            raise ModelUnavailableError("Selected model is currently unavailable.")

        def predict_trained(request_text: str) -> tuple[int, float]:
            return handle.predict(preprocessor.transform_one(request_text))

        predict = predict_trained

    try:
        started_at = clock()
        class_index, confidence = predict(request_text)
        finished_at = clock()
    except Exception as exc:
        logger.error("Inference execution failed for model %s", entry.model_id)
        raise PredictionFailedError("Prediction failed while evaluating the request.") from exc

    try:
        class_def = entry.label_map.by_index(class_index)
        classification = entry.label_map.classification_for(class_def.class_id)
    except Exception as exc:
        logger.error("Predicted class index resolution failed for model %s", entry.model_id)
        raise PredictionFailedError("Prediction failed while resolving the predicted class.") from exc

    elapsed_ms = max(0.0, (finished_at - started_at) * 1000.0)
    return InferenceResult(
        model_id=entry.model_id,
        model_version=entry.model_version,
        source=entry.source,
        class_id=class_def.class_id,
        class_label=class_def.display_label,
        classification=classification,
        confidence=confidence,
        inference_time_ms=elapsed_ms,
    )
