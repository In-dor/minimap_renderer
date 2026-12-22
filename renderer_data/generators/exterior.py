from __future__ import annotations

import json
import os
from pathlib import Path

from renderer_data.gameparams import GameParamsRepository
from renderer_data.utils import LOGGER


def get_flag_exteriors(repo: GameParamsRepository | None = None) -> dict[int, str]:
    """Return mapping of combat signal flag Exterior IDs (species == 'Flags') to name."""
    gp = repo if repo is not None else GameParamsRepository.from_path()
    flags: dict[int, str] = {}
    for exterior in gp.get_by_type("Exterior"):
        species = getattr(getattr(exterior, "typeinfo", None), "species", None)
        if species == "Flags":
            name = getattr(exterior, "name", "") or getattr(exterior, "index", "")
            if name:
                flags[exterior.id] = name
    return flags


def create_exterior_data(
    repo: GameParamsRepository | None = None,
    output_dir: str | os.PathLike[str] | None = None,
) -> dict[int, str]:
    LOGGER.info("Creating exterior data...")
    gp = repo if repo is not None else GameParamsRepository.from_path()
    out_dir = Path(output_dir) if output_dir is not None else Path.cwd() / "generated"
    out_dir.mkdir(parents=True, exist_ok=True)

    list_exterior = gp.get_by_type("Exterior")

    dict_exterior: dict[int, str] = {}

    for exterior in list_exterior:
        name = getattr(exterior, "name", "") or getattr(exterior, "index", "")
        if name:
            dict_exterior[exterior.id] = name

    with open(out_dir / "exteriors.json", "w", encoding="utf-8") as f:
        json.dump(dict_exterior, f)
    return dict_exterior
