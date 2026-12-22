"""Backward-compatible entry point forwarding to :mod:`renderer.cli`."""

from renderer.cli import (
    build_parser,
    discover_replays,
    get_package_version,
    main,
    parse_timestamp,
    resolution,
    resolve_cli_resolution,
)

__all__ = [
    "build_parser",
    "discover_replays",
    "get_package_version",
    "main",
    "parse_timestamp",
    "resolution",
    "resolve_cli_resolution",
]

if __name__ == "__main__":
    raise SystemExit(main())
