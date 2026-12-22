from __future__ import annotations

import json
import os
from pathlib import Path

from renderer_data.gameparams import GameParamsRepository
from renderer_data.generators.i18n_strings import load_mo_catalog
from renderer_data.utils import LOGGER


def create_ships_data(
    repo: GameParamsRepository | None = None,
    output_dir: str | os.PathLike[str] | None = None,
    mo_path: str | os.PathLike[str] | None = None,
) -> dict[int, dict]:
    LOGGER.info("Creating ships data...")
    gp = repo if repo is not None else GameParamsRepository.from_path()
    out_dir = Path(output_dir) if output_dir is not None else Path.cwd() / "generated"
    out_dir.mkdir(parents=True, exist_ok=True)

    list_ships = gp.get_by_type("Ship")
    list_units = gp.get_by_type("Unit")
    list_projectile = gp.get_by_type("Projectile")
    units_name_to_id = {unit.name: unit.id for unit in list_units}
    dict_projectiles = {v.name: v.id for v in list_projectile}
    dict_ships = {ship.id: ship for ship in list_ships}

    mo_file = Path(mo_path) if mo_path is not None else Path.cwd() / "resources" / "global.mo"
    dict_strings: dict[str, str] = {}
    if mo_file.is_file():
        dict_strings = load_mo_catalog(mo_file)
    else:
        LOGGER.warning("global.mo not found at %s; falling back to ship.name", mo_file)

    dict_ships_info: dict[int, dict] = {}

    for ship in dict_ships.values():
        hulls = {}
        components = {}

        for key, value in ship.ShipUpgradeInfo.__dict__.items():
            try:
                if value.ucType == "_Hull":
                    hull_name = value.components["hull"][0]
                    hull = getattr(ship, hull_name)
                    if key in units_name_to_id:
                        hulls[units_name_to_id[key]] = [
                            len(hull.burnNodes),
                            len(hull.floodNodes),
                        ]
                    if atbas := value.components.get("atba"):
                        for atba in atbas:
                            ammo_list = components.setdefault(atba, [])
                            if atba_comp := getattr(ship, atba, None):
                                for _k, v in vars(atba_comp).items():
                                    if hasattr(v, "typeinfo"):
                                        if v.typeinfo.species == "Secondary":
                                            for ammo in v.ammoList:
                                                if ammo in dict_projectiles:
                                                    ammo_list.append(
                                                        dict_projectiles[ammo]
                                                    )
                            components[atba] = {
                                "ammo_list": list(set(components[atba]))
                            }
                elif value.ucType == "_Artillery":
                    for comp in value.components["artillery"]:
                        ammo_list = components.setdefault(comp, [])

                        for _k, v in vars(getattr(ship, comp)).items():
                            if hasattr(v, "typeinfo"):
                                if v.typeinfo.species == "Main":
                                    for ammo in v.ammoList:
                                        if ammo in dict_projectiles:
                                            ammo_list.append(dict_projectiles[ammo])

                        components[comp] = {
                            "maxDist": getattr(ship, comp).maxDist,
                            "ammo_list": list(set(ammo_list)),
                        }
                elif value.ucType == "_Suo":
                    for comp in value.components["fireControl"]:
                        components[comp] = {
                            "maxDistCoef": getattr(ship, comp).maxDistCoef
                        }

            except AttributeError:
                continue

        localized = dict_strings.get(f"IDS_{ship.index}") or ship.name
        si = {
            "index": ship.index,
            "name": localized.upper(),
            "species": ship.typeinfo.species,
            "level": ship.level,
            "hulls": hulls,
            "components": components,
            "nation": ship.typeinfo.nation,
        }

        dict_ships_info[ship.id] = si

    with open(out_dir / "ships.json", "w", encoding="utf-8") as f:
        json.dump(dict_ships_info, f)
    return dict_ships_info
