import functools
import json
import os

from renderer_data.gameparams import get_data
from renderer_data.utils import LOGGER

REQUIRED = {
    "workTime",
    "logic.regenerationHPSpeed",
    "logic.distShip",
    "logic.artilleryDistCoeff",
}
# ConsumablesConstants.ConsumableIDsMap
# Verified against 15.11.0 replays (setConsumables / onConsumableUsed / state.buffs):
#   - IDs >= 30 shifted by +1 relative to the legacy map (buff=31, hydrophone=36,
#     fastRudders=37, subsEnergyFreeze=38, submarineLocator=42).
#   - Support BB consumables verified via PCOM910/PCOM911/PCOM912 buff IDs:
#     tacticalBuffHealConsumableReload=60, tacticalBuffGunBoost=61, tacticalBuffAuxBoost=62.
#   - auxTorpBooster=65 verified across 58 ships in 15.11.0 replays.
ability_type_to_id = {
    'crashCrew': 0,
    'scout': 1,
    'airDefenseDisp': 2,
    'speedBoosters': 3,
    'artilleryBoosters': 4,
    'hangarBoosters': 5,
    'smokeGenerator': 6,
    'regenCrew': 8,
    'fighter': 9,
    'sonar': 10,
    'torpedoReloader': 11,
    'rls': 12,
    'trigger1': 13,
    'trigger2': 14,
    'trigger3': 15,
    'trigger4': 16,
    'trigger5': 17,
    'trigger6': 18,
    'invulnerable': 19,
    'healForsage': 20,
    'callFighters': 21,
    'regenerateHealth': 22,
    'subsOxygenRegen': 23,
    'subsWaveGunBoost': 24,
    'subsFourthState': 25,
    'depthCharges': 26,
    'trigger7': 27,
    'trigger8': 28,
    'trigger9': 29,
    'buff': 31,
    'buffsShift': 32,
    'circleWave': 33,
    'goDeep': 34,
    'weaponReloadBooster': 35,
    'hydrophone': 36,
    'fastRudders': 37,
    'subsEnergyFreeze': 38,
    'groupAuraBuff': 39,
    'affectedBuffAura': 40,
    'invisibilityExtraBuffConsumable': 41,
    'submarineLocator': 42,
    'planeSmokeGenerator': 43,
    'planeMinefield': 44,
    'minefield': 45,
    'tacticalTrigger1': 46,
    'tacticalTrigger2': 47,
    'tacticalTrigger3': 48,
    'tacticalTrigger4': 49,
    'tacticalTrigger5': 50,
    'tacticalTrigger6': 51,
    'reconnaissanceSquad': 52,
    'smokePlane': 53,
    'tacticalBuff': 54,
    'Any': 55,
    'All': 56,
    'Special': 57,
    'tacticalBuffHeal': 59,
    'tacticalBuffHealConsumableReload': 60,
    'tacticalBuffGunBoost': 61,
    'tacticalBuffAuxBoost': 62,
    'auxTorpBooster': 65,
}


# https://gist.github.com/wonderbeyond/d293e7a2af1de4873f2d757edd580288
def rgetattr(obj, attr, *args):
    def _getattr(obj, attr):
        return getattr(obj, attr, *args)
    return functools.reduce(_getattr, [obj] + attr.split('.'))


def create_abilities_data():
    LOGGER.info("Creating abilities data...")
    list_ships = get_data("Ship")
    list_ability = get_data("Ability")

    clan_battles = {}
    ability_entities = {}

    for ab in list_ability:
        for k, v in vars(ab).items():
            if "ClanBattles" in k:
                type_id = ability_type_to_id[v.consumableType]
                assert type_id not in clan_battles, "Duplicate clan battle consumable types"
                clan_battles[type_id] = ab.name

            sub = ability_entities.setdefault(ab.name, {})
            sub[k] = v  # type: ignore

    _abils = {}

    for ship in list_ships:
        for abilityslot in [
            getattr(ship.ShipAbilities, i)
            for i in dir(ship.ShipAbilities)
            if "AbilitySlot" in i
        ]:
            if ship_abilities := abilityslot.abils:
                at = _abils.setdefault(ship.id, {})
                id_to_type = at.setdefault("id_to_subtype", {})
                id_to_index = at.setdefault("id_to_index", {})
                params_id_to_subtype = at.setdefault(
                    "params_id_to_subtype", {}
                )
                params_id_to_index = at.setdefault("params_id_to_index", {})

                for abs in ship_abilities:
                    name, sub_name = abs
                    ability = ability_entities[name]
                    sa = ability[sub_name]
                    id_to_type[
                        ability_type_to_id[sa.consumableType]
                    ] = sub_name
                    id_to_index[ability_type_to_id[sa.consumableType]] = name
                    params_id_to_subtype[ability["id"]] = sub_name
                    params_id_to_index[ability["id"]] = ability["index"]
                    at[f"{name}.{sub_name}"] = {}
                    for key in REQUIRED:
                        try:
                            at.setdefault(f"{name}.{sub_name}", {})[key[key.rfind(".") + 1:]] = rgetattr(sa, key)
                        except AttributeError:
                            pass

    _abils["clan"] = clan_battles

    with open(
            os.path.join(os.getcwd(), "generated", "abilities.json"), "w"
    ) as f:
        json.dump(_abils, f)
