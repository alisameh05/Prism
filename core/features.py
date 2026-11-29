"""Deterministic HTTP request feature extraction and fitted z-score preprocessor."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import math
import re
from typing import Any, Mapping, Sequence

import numpy as np

from core.contracts import ArtifactValidationError, SUPPORTED_FEATURE_SCHEMA_VERSION, is_exact_int
from core.request_parser import parse_http_request


FEATURE_NAMES: tuple[str, ...] = (
    "request_length",
    "line_count",
    "endpoint_length",
    "query_length",
    "body_length",
    "header_count",
    "param_count",
    "method_get",
    "method_post",
    "method_put",
    "method_delete",
    "method_other",
    "digit_ratio",
    "uppercase_ratio",
    "whitespace_ratio",
    "non_ascii_count",
    "url_encoding_count",
    "url_encoding_ratio",
    "char_entropy",
    "count_single_quote",
    "count_double_quote",
    "count_lt",
    "count_gt",
    "count_semicolon",
    "count_pipe",
    "count_ampersand",
    "count_dollar",
    "count_dot_dot",
    "count_slash",
    "count_backslash",
    "count_percent",
    "count_lparen",
    "count_rparen",
    "count_lbrace",
    "count_rbrace",
    "count_equals",
)

_URL_ENCODING_RE = re.compile(r"%[0-9a-fA-F]{2}")


def _shannon_entropy(text: str) -> float:
    total = len(text)
    if total == 0:
        return 0.0
    counts = Counter(text)
    entropy = 0.0
    for count in counts.values():
        prob = count / total
        entropy -= prob * math.log2(prob)
    return entropy


def extract_raw_features(request_text: str) -> np.ndarray:
    """Extract the ordered float64 raw feature vector of length F from request_text."""

    parsed = parse_http_request(request_text)
    total_len = len(request_text)
    denom = float(max(1, total_len))
    line_count = float(request_text.count("\n") + 1) if total_len > 0 else 0.0

    endpoint = parsed.endpoint or ""
    endpoint_len = float(len(endpoint))
    if "?" in endpoint:
        _, query = endpoint.split("?", 1)
    else:
        query = ""
    query_len = float(len(query))
    body_len = float(len(parsed.body))
    header_count = float(len(parsed.headers))

    param_source = f"{query}&{parsed.body}" if query or parsed.body else ""
    param_count = float(endpoint.count("?") + param_source.count("&") + param_source.count("="))

    method = parsed.method
    method_get = 1.0 if method == "GET" else 0.0
    method_post = 1.0 if method == "POST" else 0.0
    method_put = 1.0 if method == "PUT" else 0.0
    method_delete = 1.0 if method == "DELETE" else 0.0
    method_other = 1.0 if method not in {"GET", "POST", "PUT", "DELETE"} else 0.0

    digit_count = sum(1 for ch in request_text if ch.isdigit())
    upper_count = sum(1 for ch in request_text if "A" <= ch <= "Z")
    ws_count = sum(1 for ch in request_text if ch.isspace())
    non_ascii_count = float(sum(1 for ch in request_text if ord(ch) > 127))
    url_encoding_count = float(len(_URL_ENCODING_RE.findall(request_text)))

    values = (
        float(total_len),
        line_count,
        endpoint_len,
        query_len,
        body_len,
        header_count,
        param_count,
        method_get,
        method_post,
        method_put,
        method_delete,
        method_other,
        digit_count / denom,
        upper_count / denom,
        ws_count / denom,
        non_ascii_count,
        url_encoding_count,
        (url_encoding_count * 3.0) / denom,
        _shannon_entropy(request_text),
        float(request_text.count("'")),
        float(request_text.count('"')),
        float(request_text.count("<")),
        float(request_text.count(">")),
        float(request_text.count(";")),
        float(request_text.count("|")),
        float(request_text.count("&")),
        float(request_text.count("$")),
        float(request_text.count("..")),
        float(request_text.count("/")),
        float(request_text.count("\\")),
        float(request_text.count("%")),
        float(request_text.count("(")),
        float(request_text.count(")")),
        float(request_text.count("{")),
        float(request_text.count("}")),
        float(request_text.count("=")),
    )
    return np.asarray(values, dtype=np.float64)


def extract_raw_feature_matrix(request_texts: Sequence[str]) -> np.ndarray:
    """Extract a 2D float64 matrix of raw features with shape (M, F)."""

    if not request_texts:
        return np.empty((0, len(FEATURE_NAMES)), dtype=np.float64)
    return np.vstack([extract_raw_features(text) for text in request_texts])


def _validate_float_vector(raw: Any, length: int, *, positive_only: bool = False) -> np.ndarray:
    if not isinstance(raw, list) or len(raw) != length:
        raise ArtifactValidationError("SHARED_ARTIFACT_INVALID", "Preprocessor vectors must match feature_names length.")
    parsed: list[float] = []
    for item in raw:
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            raise ArtifactValidationError("SHARED_ARTIFACT_INVALID", "Preprocessor parameters must be numeric.")
        value = float(item)
        if not math.isfinite(value):
            raise ArtifactValidationError("SHARED_ARTIFACT_INVALID", "Preprocessor parameters must be finite.")
        if positive_only and value <= 0.0:
            raise ArtifactValidationError("SHARED_ARTIFACT_INVALID", "Preprocessor standard deviations must be positive.")
        parsed.append(value)
    return np.asarray(parsed, dtype=np.float64)


@dataclass(frozen=True)
class Preprocessor:
    """Frozen feature extractor and z-score normalizer shared by training and runtime."""

    feature_schema_version: int
    feature_names: tuple[str, ...]
    mean: np.ndarray
    std: np.ndarray

    @classmethod
    def fit(cls, train_texts: Sequence[str]) -> Preprocessor:
        """Fit mean and std on training texts only, guarding zero-variance features."""

        if not train_texts:
            raise ValueError("train_texts must be non-empty")
        matrix = extract_raw_feature_matrix(train_texts)
        mean = matrix.mean(axis=0)
        std = matrix.std(axis=0)
        std = np.where((~np.isfinite(std)) | (std <= 1e-12), 1.0, std)
        return cls(
            feature_schema_version=SUPPORTED_FEATURE_SCHEMA_VERSION,
            feature_names=FEATURE_NAMES,
            mean=mean.astype(np.float64, copy=False),
            std=std.astype(np.float64, copy=False),
        )

    def transform_one(self, request_text: str) -> np.ndarray:
        """Transform a single validated request into a standardized float64 vector (F,)."""

        raw = extract_raw_features(request_text)
        return ((raw - self.mean) / self.std).astype(np.float64, copy=False)

    def transform(self, request_texts: Sequence[str]) -> np.ndarray:
        """Transform a batch of requests into a standardized float64 matrix (M, F)."""

        matrix = extract_raw_feature_matrix(request_texts)
        return ((matrix - self.mean) / self.std).astype(np.float64, copy=False)

    def to_dict(self) -> dict[str, Any]:
        return {
            "feature_schema_version": self.feature_schema_version,
            "feature_names": list(self.feature_names),
            "mean": [float(v) for v in self.mean],
            "std": [float(v) for v in self.std],
        }

    @classmethod
    def from_dict(cls, payload: Any) -> Preprocessor:
        if not isinstance(payload, Mapping):
            raise ArtifactValidationError("SHARED_ARTIFACT_INVALID", "Preprocessor must be a JSON object.")
        version = payload.get("feature_schema_version")
        if not is_exact_int(version):
            raise ArtifactValidationError("SHARED_ARTIFACT_INVALID", "Feature schema version must be an integer.")
        if version != SUPPORTED_FEATURE_SCHEMA_VERSION:
            raise ArtifactValidationError("UNSUPPORTED_SCHEMA_VERSION", "Feature schema version is not supported.")

        raw_names = payload.get("feature_names")
        if not isinstance(raw_names, list) or tuple(raw_names) != FEATURE_NAMES:
            raise ArtifactValidationError("SHARED_ARTIFACT_INVALID", "Preprocessor feature_names do not match the frozen feature schema.")

        feature_count = len(FEATURE_NAMES)
        mean = _validate_float_vector(payload.get("mean"), feature_count, positive_only=False)
        std = _validate_float_vector(payload.get("std"), feature_count, positive_only=True)
        return cls(
            feature_schema_version=version,
            feature_names=FEATURE_NAMES,
            mean=mean,
            std=std,
        )
