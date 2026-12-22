from __future__ import annotations

import io
import os
import pickle
import zlib
from collections import defaultdict
from pathlib import Path
from typing import Any


class RenameUnpickler(pickle.Unpickler):
    def find_class(self, module, name):
        renamed_module = module
        if module == "GameParams":
            renamed_module = "renderer_data.gameparams.GameParams"
        return super().find_class(renamed_module, name)


_REPO_CACHE: dict[tuple[str, int, int], GameParamsRepository] = {}


def _default_gp_path() -> Path:
    return Path.cwd() / "resources" / "GameParams.data"


class GameParamsRepository:
    """Single-deserialization, type-indexed cache over WoWS GameParams.data."""

    def __init__(self, gp_path: str | os.PathLike[str] | None = None):
        path = Path(gp_path) if gp_path is not None else _default_gp_path()
        self.path = path.resolve()
        with open(self.path, "rb") as f:
            raw = f.read()
        # Slice reversal is ~45x faster than struct.pack("B" * N, *raw[::-1])
        decompressed = zlib.decompress(raw[::-1])
        loaded = RenameUnpickler(io.BytesIO(decompressed), encoding="latin1").load()
        self._entries: dict[str, Any] = (
            loaded[""] if isinstance(loaded, dict) and "" in loaded else loaded
        )

        by_type: dict[str, list[Any]] = defaultdict(list)
        for entry in self._entries.values():
            typeinfo = getattr(entry, "typeinfo", None)
            gp_type = getattr(typeinfo, "type", None)
            if gp_type:
                by_type[gp_type].append(entry)
        self._by_type: dict[str, list[Any]] = dict(by_type)

    @classmethod
    def from_path(
        cls, gp_path: str | os.PathLike[str] | None = None
    ) -> GameParamsRepository:
        path = (Path(gp_path) if gp_path is not None else _default_gp_path()).resolve()
        st = path.stat()
        key = (str(path), st.st_mtime_ns, st.st_size)
        repo = _REPO_CACHE.get(key)
        if repo is None:
            repo = cls(path)
            _REPO_CACHE[key] = repo
        return repo

    def get_by_type(self, gp_type: str) -> list[Any]:
        return list(self._by_type.get(gp_type, ()))

    def get_data(self, gp_type: str) -> list[Any]:
        return self.get_by_type(gp_type)

    def types(self) -> tuple[str, ...]:
        return tuple(self._by_type.keys())

    def all_entries(self) -> dict[str, Any]:
        return self._entries


def clear_cache() -> None:
    """Clear the cached GameParamsRepository instances."""
    _REPO_CACHE.clear()


def get_data(gp_type: str, gp_path: str | os.PathLike[str] | None = None):
    """Backward-compatible helper delegating to cached GameParamsRepository."""
    return GameParamsRepository.from_path(gp_path).get_by_type(gp_type)
