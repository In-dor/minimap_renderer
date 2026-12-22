"""Deprecated thin wrapper forwarding to tools/update_game_data.py."""

from __future__ import annotations

import sys
import warnings

from tools.update_game_data import main as _update_main


def main(argv: list[str] | None = None) -> int:
    warnings.warn(
        "update_zh.py is deprecated; please invoke tools/update_game_data.py directly.",
        DeprecationWarning,
        stacklevel=2,
    )
    return _update_main(argv)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
