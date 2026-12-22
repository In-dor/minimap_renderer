from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from renderer_data.gameparams import GameParamsRepository
from renderer_data.utils import LOGGER

EXTRA_PROJECTILE_SPECIES = frozenset(
    {
        "Missile",
        "DepthCharge",
        "Bomb",
        "Rocket",
        "SkipBomb",
        "Mine",
        "PlaneSeaMine",
        "Laser",
        "Wave",
        "PlaneDrop",
    }
)


def create_projectiles_data(
    repo: GameParamsRepository | None = None,
    output_dir: str | os.PathLike[str] | None = None,
) -> dict[int, Any]:
    LOGGER.info("Creating projectile data...")
    gp = repo if repo is not None else GameParamsRepository.from_path()
    out_dir = Path(output_dir) if output_dir is not None else Path.cwd() / "generated"
    out_dir.mkdir(parents=True, exist_ok=True)

    dict_projectile: dict[int, Any] = {}
    list_projectile = gp.get_by_type("Projectile")

    for projectile in list_projectile:
        species = getattr(getattr(projectile, "typeinfo", None), "species", None)
        if species == "Artillery":
            dict_projectile[projectile.id] = projectile.ammoType
        elif species == "Torpedo":
            dict_projectile[projectile.id] = (
                round(projectile.speed / 1.94384),
                round(projectile.maxDist * 0.03),
            )
        elif species in EXTRA_PROJECTILE_SPECIES:
            entry: dict[str, Any] = {
                "species": species,
                "ammoType": getattr(projectile, "ammoType", None),
            }
            speed = getattr(projectile, "speed", None)
            if isinstance(speed, int | float):
                entry["speed"] = round(float(speed), 2)
            max_dist = getattr(projectile, "maxDist", None)
            if isinstance(max_dist, int | float):
                entry["maxDist"] = round(float(max_dist), 2)
            alpha = getattr(projectile, "alphaDamage", None)
            if isinstance(alpha, int | float):
                entry["alphaDamage"] = round(float(alpha), 1)
            dict_projectile[projectile.id] = entry

    with open(out_dir / "projectiles.json", "w", encoding="utf-8") as f:
        json.dump(dict_projectile, f)
    return dict_projectile
