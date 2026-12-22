from __future__ import annotations

import json
import os
from pathlib import Path

from renderer_data.gameparams import GameParamsRepository
from renderer_data.utils import LOGGER


def create_crews_data(
    repo: GameParamsRepository | None = None,
    output_dir: str | os.PathLike[str] | None = None,
) -> dict[int, str]:
    """Extract commander params_id -> index mapping (crews.json) for ShipBuilder."""
    LOGGER.info("Creating crews data...")
    gp = repo if repo is not None else GameParamsRepository.from_path()
    out_dir = Path(output_dir) if output_dir is not None else Path.cwd() / "generated"
    out_dir.mkdir(parents=True, exist_ok=True)

    dict_crews: dict[int, str] = {}
    for crew in gp.get_by_type("Crew"):
        crew_id = getattr(crew, "id", None)
        crew_index = getattr(crew, "index", None)
        if crew_id is not None and isinstance(crew_index, str) and crew_index:
            dict_crews[int(crew_id)] = crew_index

    with open(out_dir / "crews.json", "w", encoding="utf-8") as f:
        json.dump(dict_crews, f)
    return dict_crews
