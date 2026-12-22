from __future__ import annotations

import json
import os
from pathlib import Path

from renderer_data.gameparams import GameParamsRepository
from renderer_data.utils import LOGGER


def create_units_data(
    repo: GameParamsRepository | None = None,
    output_dir: str | os.PathLike[str] | None = None,
) -> dict[int, str]:
    LOGGER.info("Creating units data...")
    gp = repo if repo is not None else GameParamsRepository.from_path()
    out_dir = Path(output_dir) if output_dir is not None else Path.cwd() / "generated"
    out_dir.mkdir(parents=True, exist_ok=True)

    list_units = gp.get_by_type("Unit")

    dict_units: dict[int, str] = {}

    for unit in list_units:
        dict_units[unit.id] = unit.name

    with open(out_dir / "units.json", "w", encoding="utf-8") as f:
        json.dump(dict_units, f)
    return dict_units
