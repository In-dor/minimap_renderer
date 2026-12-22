from __future__ import annotations

import json
import os
from pathlib import Path

from renderer_data.gameparams import GameParamsRepository
from renderer_data.utils import LOGGER


def create_achievements_data(
    repo: GameParamsRepository | None = None,
    output_dir: str | os.PathLike[str] | None = None,
) -> dict[int, str]:
    LOGGER.info("Creating achievement data...")
    gp = repo if repo is not None else GameParamsRepository.from_path()
    out_dir = Path(output_dir) if output_dir is not None else Path.cwd() / "generated"
    out_dir.mkdir(parents=True, exist_ok=True)

    list_achievement = gp.get_by_type("Achievement")

    dict_achievement: dict[int, str] = {}

    for achievement in list_achievement:
        dict_achievement[achievement.id] = achievement.uiName

    with open(out_dir / "achievements.json", "w", encoding="utf-8") as f:
        json.dump(dict_achievement, f)
    return dict_achievement
