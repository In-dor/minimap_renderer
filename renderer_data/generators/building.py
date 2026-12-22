from __future__ import annotations

import json
import os
from pathlib import Path

from renderer_data.gameparams import GameParamsRepository
from renderer_data.utils import LOGGER


def create_building_data(
    repo: GameParamsRepository | None = None,
    output_dir: str | os.PathLike[str] | None = None,
) -> dict[int, str]:
    LOGGER.info("Creating building data...")
    gp = repo if repo is not None else GameParamsRepository.from_path()
    out_dir = Path(output_dir) if output_dir is not None else Path.cwd() / "generated"
    out_dir.mkdir(parents=True, exist_ok=True)

    list_building = gp.get_by_type("Building")

    dict_buildings: dict[int, str] = {}

    for building in list_building:
        dict_buildings[building.id] = building.typeinfo.species

    with open(out_dir / "buildings.json", "w", encoding="utf-8") as f:
        json.dump(dict_buildings, f)
    return dict_buildings
