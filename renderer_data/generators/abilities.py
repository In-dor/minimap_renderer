from __future__ import annotations

import functools
import json
import os
from pathlib import Path

from renderer_data.gameparams import GameParamsRepository
from renderer_data.utils import LOGGER

REQUIRED = {
    "workTime",
    "logic.regenerationHPSpeed",
    "logic.distShip",
    "logic.artilleryDistCoeff",
    "logic.hydrophoneWaveRadius",
}
# ConsumablesConstants.ConsumableIDsMap
# Verified against 15.11.0 replays (setConsumables / onConsumableUsed / state.buffs):
#   - IDs >= 30 shifted by +1 relative to the legacy map (buff=31, hydrophone=36,
#     fastRudders=37, subsEnergyFreeze=38, submarineLocator=42).
#   - Support BB consumables verified via PCOM910/PCOM911/PCOM912 buff IDs:
#     tacticalBuffHealConsumableReload=60, tacticalBuffGunBoost=61, tacticalBuffAuxBoost=62.
#   - auxTorpBooster=65 verified across 58 ships in 15.11.0 replays.
#   - Event / tactical / shield / smoke-heal types mapped cleanly to prevent KeyError.
ability_type_to_id = {
    "crashCrew": 0,
    "scout": 1,
    "airDefenseDisp": 2,
    "speedBoosters": 3,
    "artilleryBoosters": 4,
    "hangarBoosters": 5,
    "smokeGenerator": 6,
    "regenCrew": 8,
    "fighter": 9,
    "sonar": 10,
    "torpedoReloader": 11,
    "rls": 12,
    "trigger1": 13,
    "trigger2": 14,
    "trigger3": 15,
    "trigger4": 16,
    "trigger5": 17,
    "trigger6": 18,
    "invulnerable": 19,
    "healForsage": 20,
    "callFighters": 21,
    "regenerateHealth": 22,
    "subsOxygenRegen": 23,
    "subsWaveGunBoost": 24,
    "subsFourthState": 25,
    "depthCharges": 26,
    "trigger7": 27,
    "trigger8": 28,
    "trigger9": 29,
    "buff": 31,
    "buffsShift": 32,
    "circleWave": 33,
    "goDeep": 34,
    "weaponReloadBooster": 35,
    "hydrophone": 36,
    "fastRudders": 37,
    "subsEnergyFreeze": 38,
    "groupAuraBuff": 39,
    "affectedBuffAura": 40,
    "invisibilityExtraBuffConsumable": 41,
    "submarineLocator": 42,
    "planeSmokeGenerator": 43,
    "planeMinefield": 44,
    "minefield": 45,
    "tacticalTrigger1": 46,
    "tacticalTrigger2": 47,
    "tacticalTrigger3": 48,
    "tacticalTrigger4": 49,
    "tacticalTrigger5": 50,
    "tacticalTrigger6": 51,
    "reconnaissanceSquad": 52,
    "smokePlane": 53,
    "tacticalBuff": 54,
    "Any": 55,
    "All": 56,
    "Special": 57,
    "tacticalBuffHeal": 59,
    "tacticalBuffHealConsumableReload": 60,
    "tacticalBuffGunBoost": 61,
    "tacticalBuffAuxBoost": 62,
    "tacticalFireExtinguishing": 63,
    "planeTacticalFighters": 64,
    "auxTorpBooster": 65,
    "planeBuff": 66,
    "activeManeuvering": 67,
    "rlsEvent": 68,
    "smokeGeneratorHeal": 69,
    "smokePlaneHeal": 70,
    "shieldRegeneration": 71,
    "allyShieldRegeneration": 72,
}


# https://gist.github.com/wonderbeyond/d293e7a2af1de4873f2d757edd580288
def rgetattr(obj, attr, *args):
    def _getattr(obj, attr):
        return getattr(obj, attr, *args)

    return functools.reduce(_getattr, [obj] + attr.split("."))


def create_abilities_data(
    repo: GameParamsRepository | None = None,
    output_dir: str | os.PathLike[str] | None = None,
) -> dict:
    LOGGER.info("Creating abilities data...")
    gp = repo if repo is not None else GameParamsRepository.from_path()
    out_dir = Path(output_dir) if output_dir is not None else Path.cwd() / "generated"
    out_dir.mkdir(parents=True, exist_ok=True)

    list_ships = gp.get_by_type("Ship")
    list_ability = gp.get_by_type("Ability")

    clan_battles = {}
    ability_entities = {}
    warned_unknown: set[str] = set()

    for ab in list_ability:
        for k, v in vars(ab).items():
            if "ClanBattles" in k and hasattr(v, "consumableType"):
                ctype = v.consumableType
                type_id = ability_type_to_id.get(ctype)
                if type_id is None:
                    if ctype not in warned_unknown:
                        warned_unknown.add(ctype)
                        LOGGER.warning("Unknown ClanBattles consumableType: %s", ctype)
                else:
                    assert (
                        type_id not in clan_battles
                    ), "Duplicate clan battle consumable types"
                    clan_battles[type_id] = ab.name

            sub = ability_entities.setdefault(ab.name, {})
            sub[k] = v  # type: ignore

    _abils: dict = {}

    for ship in list_ships:
        ship_abilities_obj = getattr(ship, "ShipAbilities", None)
        if ship_abilities_obj is None:
            continue
        for abilityslot in [
            getattr(ship_abilities_obj, i)
            for i in dir(ship_abilities_obj)
            if "AbilitySlot" in i
        ]:
            if ship_abilities := getattr(abilityslot, "abils", None):
                at = _abils.setdefault(ship.id, {})
                id_to_type = at.setdefault("id_to_subtype", {})
                id_to_index = at.setdefault("id_to_index", {})
                params_id_to_subtype = at.setdefault("params_id_to_subtype", {})
                params_id_to_index = at.setdefault("params_id_to_index", {})

                for ab_pair in ship_abilities:
                    name, sub_name = ab_pair
                    ability = ability_entities.get(name)
                    if not ability or sub_name not in ability:
                        continue
                    sa = ability[sub_name]
                    ctype = getattr(sa, "consumableType", None)
                    type_id = ability_type_to_id.get(ctype)
                    if type_id is None:
                        if ctype not in warned_unknown:
                            warned_unknown.add(str(ctype))
                            LOGGER.warning(
                                "Unmapped consumableType %r on ship %s (%s.%s)",
                                ctype,
                                ship.name,
                                name,
                                sub_name,
                            )
                        continue
                    id_to_type[type_id] = sub_name
                    id_to_index[type_id] = name
                    params_id_to_subtype[ability["id"]] = sub_name
                    params_id_to_index[ability["id"]] = ability["index"]
                    entry = at.setdefault(f"{name}.{sub_name}", {})
                    for key in REQUIRED:
                        try:
                            val = rgetattr(sa, key)
                        except AttributeError:
                            continue
                        if val is not None:
                            entry[key[key.rfind(".") + 1:]] = val

    _abils["clan"] = clan_battles

    with open(out_dir / "abilities.json", "w", encoding="utf-8") as f:
        json.dump(_abils, f)
    return _abils
