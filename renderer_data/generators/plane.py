from __future__ import annotations

import json
import os
from pathlib import Path

from renderer_data.gameparams import GameParamsRepository
from renderer_data.utils import LOGGER


def create_planes_data(
    repo: GameParamsRepository | None = None,
    output_dir: str | os.PathLike[str] | None = None,
) -> dict[int, tuple[str, str | None]]:
    LOGGER.info("Creating planes data...")
    gp = repo if repo is not None else GameParamsRepository.from_path()
    out_dir = Path(output_dir) if output_dir is not None else Path.cwd() / "generated"
    out_dir.mkdir(parents=True, exist_ok=True)

    list_projectile = gp.get_by_type("Projectile")
    list_aircraft = gp.get_by_type("Aircraft")

    dict_projectile = {p.name: p for p in list_projectile}
    dict_planes: dict[int, tuple[str, str | None]] = {}

    for aircraft in list_aircraft:
        if bn := getattr(aircraft, "bombName", None):
            try:
                at = dict_projectile[bn].ammoType
            except (KeyError, AttributeError):
                at = None
        else:
            at = None

        dict_planes[aircraft.id] = (aircraft.typeinfo.species, at)

    with open(out_dir / "planes.json", "w", encoding="utf-8") as f:
        json.dump(dict_planes, f)
    return dict_planes
