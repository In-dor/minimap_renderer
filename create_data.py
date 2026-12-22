from __future__ import annotations

import argparse
import time
from pathlib import Path

from renderer_data import (
    create_abilities_data,
    create_achievements_data,
    create_building_data,
    create_crews_data,
    create_exterior_data,
    create_modernization_data,
    create_planes_data,
    create_projectiles_data,
    create_ships_data,
    create_units_data,
)
from renderer_data.gameparams import GameParamsRepository
from renderer_data.utils import LOGGER


def generate_all(
    gp_path: str | Path | None = None,
    output_dir: str | Path | None = None,
    mo_path: str | Path | None = None,
) -> dict[str, dict]:
    """Generate all renderer JSON datasets from a single GameParamsRepository load."""
    t0 = time.perf_counter()
    repo = GameParamsRepository.from_path(gp_path)
    out_dir = Path(output_dir) if output_dir is not None else Path.cwd() / "generated"
    out_dir.mkdir(parents=True, exist_ok=True)

    results = {
        "ships": create_ships_data(repo=repo, output_dir=out_dir, mo_path=mo_path),
        "planes": create_planes_data(repo=repo, output_dir=out_dir),
        "projectiles": create_projectiles_data(repo=repo, output_dir=out_dir),
        "achievements": create_achievements_data(repo=repo, output_dir=out_dir),
        "abilities": create_abilities_data(repo=repo, output_dir=out_dir),
        "modernizations": create_modernization_data(repo=repo, output_dir=out_dir),
        "buildings": create_building_data(repo=repo, output_dir=out_dir),
        "units": create_units_data(repo=repo, output_dir=out_dir),
        "exteriors": create_exterior_data(repo=repo, output_dir=out_dir),
        "crews": create_crews_data(repo=repo, output_dir=out_dir),
    }
    LOGGER.info(
        "Done generating %d datasets to %s in %.2fs.",
        len(results),
        out_dir,
        time.perf_counter() - t0,
    )
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate renderer JSON resources from GameParams.data"
    )
    parser.add_argument("--gameparams", default=None, help="Path to GameParams.data")
    parser.add_argument("--mo", default=None, help="Path to global.mo")
    parser.add_argument(
        "--output-dir", default=None, help="Output directory (default: ./generated)"
    )
    args = parser.parse_args(argv)
    generate_all(gp_path=args.gameparams, output_dir=args.output_dir, mo_path=args.mo)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
