"""Backward-compatible entry point forwarding to :mod:`renderer.cli`."""

from renderer.cli import build_parser, main, resolution

__all__ = ["build_parser", "main", "resolution"]

if __name__ == "__main__":
    raise SystemExit(main())
