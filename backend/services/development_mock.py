"""Versioned classifier fixture for development without trained artifacts."""

from hashlib import sha256

from core.contracts import ClassDefinition, LabelMap


# Increment the fixture revision when its classes or prediction behavior changes.
MOCK_FIXTURE_VERSION = "v1"
MOCK_LABEL_MAP = LabelMap(
    label_schema_version=1,
    classes=(
        ClassDefinition(0, "normal", "Normal", ("Normal",)),
        ClassDefinition(1, "malicious", "Malicious", ("Malicious",)),
    ),
)


def predict_mock(request_text: str) -> tuple[int, float]:
    """Produce a repeatable fixture outcome from inert request text."""
    digest = sha256(request_text.encode("utf-8", errors="surrogatepass")).digest()
    class_index = digest[0] % 2
    return class_index, (0.88, 0.91)[class_index]
