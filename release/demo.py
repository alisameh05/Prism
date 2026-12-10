"""Standardized environment and launcher wrapper for Prism's offline demo configuration."""

from __future__ import annotations

import argparse
import ipaddress
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from typing import Any
from urllib.parse import urlsplit

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.offline_installation import read_current_installation  # noqa: E402

DEFAULT_CONFIG_PATH = PROJECT_ROOT / "release" / "demo-config.json"
API_UNSET_KEYS = ("PRISM_BUNDLE_DIR", "PRISM_SAMPLES_DIR")
WEB_UNSET_KEYS = ("HOSTNAME",)


class DemoConfigError(ValueError):
    """Raised when the locked demo configuration or environment prerequisites fail validation."""


def _is_loopback_host(host: str) -> bool:
    normalized = host.strip().lower()
    if normalized == "localhost":
        return True
    try:
        return ipaddress.ip_address(normalized.strip("[]")).is_loopback
    except ValueError:
        return False


def _validate_endpoint(section: Any, name: str) -> tuple[str, int, str]:
    if not isinstance(section, dict):
        raise DemoConfigError(f"Demo config '{name}' section must be an object.")
    host = section.get("host")
    port = section.get("port")
    origin = section.get("origin")
    if not isinstance(host, str) or not _is_loopback_host(host):
        raise DemoConfigError(f"Demo config '{name}.host' must be a loopback address.")
    if not isinstance(port, int) or isinstance(port, bool) or not 1 <= port <= 65535:
        raise DemoConfigError(f"Demo config '{name}.port' must be an integer between 1 and 65535.")
    if not isinstance(origin, str):
        raise DemoConfigError(f"Demo config '{name}.origin' must be a valid HTTP origin.")
    parsed = urlsplit(origin)
    expected_host = f"[{host}]" if ":" in host and not host.startswith("[") else host
    if (
        parsed.scheme != "http"
        or parsed.hostname is None
        or not _is_loopback_host(parsed.hostname)
        or parsed.netloc.lower() != f"{expected_host}:{port}".lower()
        or parsed.path
        or parsed.query
        or parsed.fragment
    ):
        raise DemoConfigError(f"Demo config '{name}.origin' must match http://{expected_host}:{port}.")
    return host.strip(), port, origin.strip()


def _resolve_repo_path(raw: Any, field: str, root: Path) -> Path:
    if not isinstance(raw, str) or not raw.strip():
        raise DemoConfigError(f"Demo config '{field}' must be a non-empty path.")
    candidate = Path(raw.strip())
    return (candidate if candidate.is_absolute() else root / candidate).resolve()


def _is_relative_to(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def load_demo_environment(
    config_path: Path = DEFAULT_CONFIG_PATH,
    *,
    root: Path = PROJECT_ROOT,
    require_install: bool = False,
) -> dict[str, dict[str, Any]]:
    """Load and validate the locked demo configuration and compute per-process environments."""
    try:
        raw_text = Path(config_path).read_text(encoding="utf-8")
        config = json.loads(raw_text)
    except (OSError, json.JSONDecodeError) as exc:
        raise DemoConfigError(f"Could not read demo configuration: {config_path}") from exc

    if not isinstance(config, dict) or config.get("schema_version") != 1:
        raise DemoConfigError("Demo config must declare schema_version 1.")

    api_host, api_port, api_origin = _validate_endpoint(config.get("api"), "api")
    dash_host, dash_port, dash_origin = _validate_endpoint(config.get("dashboard"), "dashboard")

    if config.get("allow_mocks") is not False:
        raise DemoConfigError("Demo config must disable development mocks (allow_mocks: false).")
    if config.get("next_telemetry_disabled") != "1":
        raise DemoConfigError("Demo config must set next_telemetry_disabled to '1'.")

    openblas_threads = config.get("openblas_num_threads", "1")
    if not isinstance(openblas_threads, str) or not openblas_threads.isdigit() or int(openblas_threads) < 1:
        raise DemoConfigError("Demo config 'openblas_num_threads' must be a positive integer string.")

    install_dir = _resolve_repo_path(config.get("install_dir"), "install_dir", root)
    db_path = _resolve_repo_path(config.get("db_path"), "db_path", root)

    disallowed_db_roots = [
        (root / "data").resolve(),
        (root / "backend" / "tests").resolve(),
        (root / "core" / "tests").resolve(),
        (root / "web" / "tests").resolve(),
        (root / "ML" / "tests").resolve(),
        Path(tempfile.gettempdir()).resolve(),
    ]
    if any(_is_relative_to(db_path, disallowed) for disallowed in disallowed_db_roots):
        raise DemoConfigError("Demo database path must stay outside development (data/) and test directories.")

    if require_install:
        try:
            read_current_installation(install_dir, required=True)
        except (FileNotFoundError, ValueError) as exc:
            raise DemoConfigError(
                f"I1-qualified installation not found at {install_dir}. Restore or install before launching."
            ) from exc

    api_env = {
        "PRISM_HOST": api_host,
        "PRISM_PORT": str(api_port),
        "PRISM_ALLOWED_ORIGIN": dash_origin,
        "PRISM_INSTALL_DIR": str(install_dir),
        "PRISM_DB_PATH": str(db_path),
        "PRISM_ALLOW_MOCKS": "false",
        "OPENBLAS_NUM_THREADS": openblas_threads,
    }
    web_env = {
        "NEXT_TELEMETRY_DISABLED": "1",
        "PRISM_ALLOWED_ORIGIN": dash_origin,
        "PRISM_BACKEND_URL": api_origin,
        "PORT": str(dash_port),
    }
    return {
        "api": {
            "host": api_host,
            "port": api_port,
            "origin": api_origin,
            "cwd": str(root.resolve()),
            "env": api_env,
            "unset": list(API_UNSET_KEYS),
        },
        "web": {
            "host": dash_host,
            "port": dash_port,
            "origin": dash_origin,
            "cwd": str((root / "web").resolve()),
            "env": web_env,
            "unset": list(WEB_UNSET_KEYS),
        },
    }


def _apply_environment(spec: dict[str, Any]) -> dict[str, str]:
    env = os.environ.copy()
    for key in spec["unset"]:
        env.pop(key, None)
    env.update(spec["env"])
    return env


def _find_pnpm() -> str:
    pnpm = shutil.which("pnpm")
    if pnpm is None:
        raise DemoConfigError("pnpm executable was not found on PATH.")
    return pnpm


def _run_foreground(command: list[str], *, cwd: str, env: dict[str, str]) -> int:
    completed = subprocess.run(command, cwd=cwd, env=env, check=False)
    return completed.returncode


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Prism offline demo configuration launcher")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH, help="Path to locked demo config JSON.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    show_parser = subparsers.add_parser("show-env", help="Validate and print standardized environment settings.")
    show_parser.add_argument("--target", choices=("all", "api", "web"), default="all")
    show_parser.add_argument("--format", choices=("json", "text"), default="text")
    show_parser.add_argument("--require-install", action="store_true")

    subparsers.add_parser("api", help="Start the local Prism API with the locked demo environment.")
    subparsers.add_parser("web-build", help="Build the production Next.js dashboard with telemetry disabled.")
    subparsers.add_parser("web-start", help="Start the production Next.js dashboard on loopback.")

    args = parser.parse_args(argv)
    try:
        if args.command == "show-env":
            payload = load_demo_environment(args.config, require_install=args.require_install)
            selected = payload if args.target == "all" else {args.target: payload[args.target]}
            if args.format == "json":
                print(json.dumps(selected, indent=2))
            else:
                for section_name, section in selected.items():
                    print(f"[{section_name}] cwd={section['cwd']}")
                    for key, value in section["env"].items():
                        print(f"  {key}={value}")
                    if section["unset"]:
                        print(f"  unset={','.join(section['unset'])}")
            return 0

        if args.command == "api":
            spec = load_demo_environment(args.config, require_install=True)["api"]
            return _run_foreground([sys.executable, "-m", "backend"], cwd=spec["cwd"], env=_apply_environment(spec))

        if args.command == "web-build":
            spec = load_demo_environment(args.config)["web"]
            return _run_foreground([_find_pnpm(), "build"], cwd=spec["cwd"], env=_apply_environment(spec))

        if args.command == "web-start":
            spec = load_demo_environment(args.config)["web"]
            build_id = Path(spec["cwd"]) / ".next" / "BUILD_ID"
            if not build_id.is_file():
                raise DemoConfigError(f"Production dashboard build missing at {build_id}. Run web-build first.")
            return _run_foreground([_find_pnpm(), "start"], cwd=spec["cwd"], env=_apply_environment(spec))
    except DemoConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
