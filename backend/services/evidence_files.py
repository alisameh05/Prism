"""Resolve downloadable files from the verified benchmark's private index."""

from collections import Counter
from dataclasses import dataclass
import os
from pathlib import Path, PurePosixPath
import re
from stat import S_ISREG
from typing import Mapping

from backend.config import nonblank_utf8_byte_length
from backend.services.benchmark_records import EVIDENCE_ID_PATTERN
from backend.services.readiness import ReadinessReason
from core.bundle_loader import resolve_contained_file


EVIDENCE_FILES_URL = "/api/v1/evidence/files"
EVIDENCE_FILE_UNAVAILABLE = ReadinessReason(
    "EVIDENCE_FILE_UNAVAILABLE", "The requested evidence file is unavailable.",
)
ATTACHMENT_MEDIA_TYPES = {
    ".csv": "text/csv",
    ".ipynb": "application/json",
    ".json": "application/json",
    ".md": "text/plain",
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".ps1": "text/plain",
    ".py": "text/plain",
    ".sh": "text/plain",
    ".tsv": "text/tab-separated-values",
    ".txt": "text/plain",
}


@dataclass(frozen=True)
class EvidenceAttachment:
    content: bytes
    filename: str
    media_type: str


@dataclass(frozen=True)
class _FileEntry:
    title: str
    relative_path: str | None

    def resolve(self, root: Path | None) -> Path | None:
        if root is None or self.relative_path is None:
            return None
        try:
            return resolve_contained_file(root, self.relative_path, missing_code=EVIDENCE_FILE_UNAVAILABLE.code)
        except (OSError, RuntimeError, ValueError):
            return None


@dataclass(frozen=True)
class EvidenceFileIndex:
    _bundle_root: Path
    _entries: Mapping[str, _FileEntry]

    @classmethod
    def from_verified_artifact(cls, bundle_root: Path, files: object) -> "EvidenceFileIndex":
        candidates = []
        if isinstance(files, list):
            for value in files:
                if isinstance(value, dict):
                    file_id = value.get("file_id")
                    if isinstance(file_id, str) and re.fullmatch(EVIDENCE_ID_PATTERN, file_id):
                        candidates.append((file_id, value))

        counts = Counter(file_id for file_id, _ in candidates)
        entries = {}
        for file_id, value in candidates:
            title = value.get("title")
            if counts[file_id] != 1 or not isinstance(title, str):
                continue
            try:
                nonblank_utf8_byte_length(title)
            except ValueError:
                continue
            relative_path = value.get("relative_path")
            entries[file_id] = _FileEntry(title, relative_path if isinstance(relative_path, str) else None)
        return cls(bundle_root, entries)

    def _evidence_root(self) -> Path | None:
        try:
            root = (self._bundle_root / "evidence").resolve(strict=True)
            if root != self._bundle_root and root.is_relative_to(self._bundle_root) and root.is_dir():
                return root
        except (OSError, RuntimeError, ValueError):
            pass
        return None

    def _read_entry(self, entry: _FileEntry, root: Path | None, size: int = -1) -> bytes | None:
        path = entry.resolve(root)
        if path is None:
            return None
        try:
            expected = path.stat(follow_symlinks=False)
            if not S_ISREG(expected.st_mode):
                return None
            with path.open("rb") as source:
                # Confirm the opened file still matches the contained file before reading.
                opened = os.fstat(source.fileno())
                if (
                    not S_ISREG(opened.st_mode)
                    or not os.path.samestat(expected, opened)
                    or entry.resolve(self._evidence_root()) != path
                ):
                    return None
                return source.read(size)
        except OSError:
            return None

    def public_entries(self) -> list[dict[str, str | None]]:
        if not self._entries:
            return []
        root = self._evidence_root()
        entries = []
        for file_id, entry in self._entries.items():
            available = self._read_entry(entry, root, size=1) is not None
            entries.append({
                "file_id": file_id,
                "title": entry.title,
                "availability": "available" if available else "unavailable",
                "url": f"{EVIDENCE_FILES_URL}/{file_id}" if available else None,
            })
        return entries

    def download(self, file_id: str) -> EvidenceAttachment | None:
        # Only the artifact's validated, unique IDs are present in this mapping.
        entry = self._entries.get(file_id)
        if entry is None or entry.relative_path is None:
            return None
        content = self._read_entry(entry, self._evidence_root())
        if content is None:
            return None

        basename = PurePosixPath(entry.relative_path)
        filename = re.sub(r"[^A-Za-z0-9._-]", "_", basename.name).strip(".") or "evidence"
        media_type = ATTACHMENT_MEDIA_TYPES.get(basename.suffix.lower(), "application/octet-stream")
        return EvidenceAttachment(content, filename, media_type)
