from __future__ import annotations

import json
import os
from pathlib import Path

from renderer_data.gameparams import GameParamsRepository
from renderer_data.utils import LOGGER


def create_modernization_data(
    repo: GameParamsRepository | None = None,
    output_dir: str | os.PathLike[str] | None = None,
) -> dict:
    LOGGER.info("Creating modernization data...")
    gp = repo if repo is not None else GameParamsRepository.from_path()
    out_dir = Path(output_dir) if output_dir is not None else Path.cwd() / "generated"
    out_dir.mkdir(parents=True, exist_ok=True)

    list_modernization = gp.get_by_type("Modernization")
    modernizations: dict = {
        "mb_range_modifiers": [],
        "modernizations": {},
    }

    for modernization in list_modernization:
        if hasattr(modernization.modifiers, "GMMaxDist"):
            modernizations["mb_range_modifiers"].append(modernization.id)
        modernizations["modernizations"][modernization.id] = {
            "modifiers": modernization.modifiers.__dict__,
            "index": modernization.index,
        }

    with open(out_dir / "modernizations.json", "w", encoding="utf-8") as f:
        json.dump(modernizations, f)
    return modernizations
