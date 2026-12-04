"""Resolve the bundle and sample directories selected by one offline publication."""

from pathlib import Path
import re
from stat import S_ISREG


CURRENT_INSTALLATION = "current"
GENERATIONS = "generations"
BUNDLE_DIRECTORY = "bundle_v1"
SAMPLES_DIRECTORY = "samples"
_POINTER = re.compile(rb"[0-9a-f]{64}\n")


def read_current_installation(root: Path, *, required: bool = True) -> Path | None:
    """Read the pointer once so a process can pin both readers to the same generation."""
    message = "Could not resolve a published Prism offline installation."
    try:
        root = root.resolve()
        pointer = root / CURRENT_INSTALLATION
        try:
            if not S_ISREG(pointer.lstat().st_mode):
                raise ValueError(message)
            with pointer.open("rb") as stream:
                value = stream.read(66)
        except FileNotFoundError:
            if not required:
                return None
            raise
        if _POINTER.fullmatch(value) is None:
            raise ValueError(message)

        generation = root / GENERATIONS / value[:-1].decode("ascii")
        for directory in (generation / BUNDLE_DIRECTORY, generation / SAMPLES_DIRECTORY):
            # Component availability is reported independently by the runtime readers.
            if directory.resolve() != directory:
                raise ValueError(message)
        return generation
    except (OSError, RuntimeError):
        raise ValueError(message) from None
