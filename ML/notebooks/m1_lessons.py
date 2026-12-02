"""Small inert fixtures and aggregate-only readers for the M1 lessons."""

from contextlib import closing
import json
import lzma
from pathlib import Path
import sqlite3

from prism_ml.__main__ import main
from prism_ml.data_prep.wamm import SourceSpec, compute_archive_hashes

NORMAL = "000 - Normal"
EXAMPLE = "94 - Code Injection"
LABELS = {NORMAL: ("normal", "Normal"), EXAMPLE: ("code_injection", "Code Injection")}
EXACT = "GET /lesson?id=12 HTTP/1.1\r\nX-Lesson: inert\r\n\r\n"
VARIANT = "get\t/lesson?id=84 HTTP/1.1\nx-lesson:  inert \n\n"
PARTIAL = "inert partial lesson"
FOLDED = "GET /folded HTTP/1.1\nX-Lesson: inert\n continued\n\n"
RETAINED = (
    (EXACT, NORMAL),
    (EXACT, EXAMPLE),
    (VARIANT, NORMAL),
    (PARTIAL, NORMAL),
    (FOLDED, NORMAL),
    ("POST /example HTTP/1.1\n\n" + "x" * 160, EXAMPLE),
    ("GET /another HTTP/1.1", EXAMPLE),
)
REJECTED = (
    (None, NORMAL),
    (b"inert blob", EXAMPLE),
    (" \t", None),
    ("GET /unlabelled HTTP/1.1", None),
)
_REPORT_FILES = frozenset(("dataset_receipt.json", "data_profile.json", "cleaning_report.json"))


def make_archive(root: Path, rows=RETAINED + REJECTED) -> tuple[Path, SourceSpec]:
    """Create an inert SQLite fixture and its fixture-specific pin."""
    root.mkdir()
    database = root / "lesson.db"
    archive = root / "lesson.db.xz"
    with closing(sqlite3.connect(database)) as connection:
        connection.execute("CREATE TABLE lesson (Full_HTTP_Request TEXT, Label TEXT)")
        connection.executemany("INSERT INTO lesson VALUES (?, ?)", rows)
        connection.commit()
    archive.write_bytes(lzma.compress(database.read_bytes()))
    database.unlink()
    source = SourceSpec(
        revision="lesson-fixture",
        expected_git_blob=compute_archive_hashes(archive).git_blob_sha1,
        label_mapping=LABELS,
        schema_policy="logical_columns",
        publisher_reported_counts={NORMAL: 5, EXAMPLE: 6},
    )
    return archive, source


def prepare_fixture(archive: Path, output: Path, source: SourceSpec) -> int:
    return main(["prepare", "--archive", str(archive), "--output-dir", str(output)], source=source)


def read_report(directory: Path, name: str) -> dict:
    """Limit the notebook report reader to known aggregate files."""
    if name not in _REPORT_FILES:
        raise ValueError("Choose an M1 aggregate report")
    return json.loads((directory / name).read_text(encoding="utf-8"))


def publisher_count_rows(receipt: dict, source: SourceSpec) -> list[tuple]:
    comparison = receipt["readme_count_reconciliation"]["per_label"]
    rows = []
    for label in source.label_mapping:
        counts = tuple(comparison[label][key] for key in ("publisher_readme", "sqlite_observed", "delta"))
        if not all(type(count) is int for count in counts):
            raise ValueError("Expected integer publisher counts, measured counts, and deltas")
        rows.append((label, *counts))
    return rows
