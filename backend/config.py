"""Environment-backed settings for the local API process."""

from __future__ import annotations

from dataclasses import dataclass
import ipaddress
import os
from pathlib import Path
from typing import Mapping
from urllib.parse import urlsplit

from core.offline_installation import BUNDLE_DIRECTORY, SAMPLES_DIRECTORY, read_current_installation


PROJECT_ROOT = Path(__file__).resolve().parent.parent
MAX_REQUEST_TEXT_BYTES = 64 * 1024


def nonblank_utf8_byte_length(value: object, *, field_name: str = "value") -> int:
    """Return UTF-8 byte length for nonblank text, raising ValueError if invalid or unencodable."""

    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must contain a non-whitespace character")
    try:
        return len(value.encode("utf-8"))
    except UnicodeEncodeError as exc:
        raise ValueError(f"{field_name} must be valid UTF-8 text") from exc


def _is_loopback_host(host: str) -> bool:
    if host.strip().lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _parse_bool(name: str, value: str) -> bool:
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"{name} must be a boolean value")


@dataclass(frozen=True)
class Settings:
    host: str = "127.0.0.1"
    port: int = 8000
    allowed_origin: str = "http://127.0.0.1:3000"
    db_path: Path = PROJECT_ROOT / "data" / "prism.sqlite3"
    bundle_dir: Path = PROJECT_ROOT / "artifacts" / "bundle_v1"
    samples_dir: Path = PROJECT_ROOT / "artifacts" / "samples"
    allow_mocks: bool = False

    def __post_init__(self) -> None:
        if not _is_loopback_host(self.host):
            raise ValueError("PRISM_HOST must be a loopback address")
        if not 1 <= self.port <= 65535:
            raise ValueError("PRISM_PORT must be between 1 and 65535")
        try:
            origin = urlsplit(self.allowed_origin)
            valid_port = origin.port is None or 1 <= origin.port <= 65535
        except ValueError:
            valid_port = False
            origin = None
        if (
            origin is None
            or origin.scheme not in {"http", "https"}
            or not origin.hostname
            or origin.username is not None
            or origin.password is not None
            or origin.path
            or origin.query
            or origin.fragment
            or not valid_port
        ):
            raise ValueError("PRISM_ALLOWED_ORIGIN must be a valid HTTP origin")


def load_settings(environ: Mapping[str, str] | None = None) -> Settings:
    """Read the documented PRISM_* environment variables."""

    env = os.environ if environ is None else environ
    host = env.get("PRISM_HOST", "127.0.0.1").strip()
    raw_port = env.get("PRISM_PORT", "8000")
    try:
        port = int(raw_port)
    except ValueError as exc:
        raise ValueError("PRISM_PORT must be an integer") from exc

    install_dir = env.get("PRISM_INSTALL_DIR")
    explicit_paths = "PRISM_BUNDLE_DIR" in env or "PRISM_SAMPLES_DIR" in env
    if install_dir is not None and explicit_paths:
        raise ValueError("PRISM_INSTALL_DIR requires both component paths to come from the installation")
    artifacts = PROJECT_ROOT / "artifacts"
    if install_dir is not None:
        generation = read_current_installation(Path(install_dir))
    elif not explicit_paths:
        generation = read_current_installation(artifacts, required=False)
    else:
        generation = None
    component_root = generation if generation is not None else artifacts

    return Settings(
        host=host,
        port=port,
        allowed_origin=env.get("PRISM_ALLOWED_ORIGIN", "http://127.0.0.1:3000").strip(),
        db_path=Path(env.get("PRISM_DB_PATH", str(PROJECT_ROOT / "data" / "prism.sqlite3"))),
        bundle_dir=Path(env.get("PRISM_BUNDLE_DIR", str(component_root / BUNDLE_DIRECTORY))),
        samples_dir=Path(env.get("PRISM_SAMPLES_DIR", str(component_root / SAMPLES_DIRECTORY))),
        allow_mocks=_parse_bool("PRISM_ALLOW_MOCKS", env.get("PRISM_ALLOW_MOCKS", "false")),
    )
