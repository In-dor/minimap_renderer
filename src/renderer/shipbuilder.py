from base64 import b64encode
import json
from urllib.parse import quote
import zlib

from renderer.data import PlayerInfo
from renderer.resman import ResourceManager

DEFAULT_CAPTAIN_INDEX = "PCW001"
COMBAT_SIGNAL_PREFIX = "PCEF"


class ShipBuilder:
    def __init__(self, resman: ResourceManager) -> None:
        self._abilities = self._load_json_optional(resman, "abilities.json")
        self._ships = self._load_json_optional(resman, "ships.json")
        self._units = self._load_json_optional(resman, "units.json")
        self._modernizations = self._load_json_optional(
            resman, "modernizations.json"
        )
        self._exteriors = self._load_json_optional(resman, "exteriors.json")
        self._crews = self._load_json_optional(resman, "crews.json")

    @staticmethod
    def _load_json_optional(resman: ResourceManager, filename: str) -> dict:
        try:
            data = resman.load_json(filename)
            return data if isinstance(data, dict) else {}
        except (FileNotFoundError, ModuleNotFoundError, OSError, ValueError):
            return {}

    def _resolve_captain(self, player: PlayerInfo) -> str:
        crew_params_id = getattr(player, "crew_params_id", 0)
        if not crew_params_id or not self._crews:
            return DEFAULT_CAPTAIN_INDEX

        entry = self._crews.get(crew_params_id)
        if entry is None:
            entry = self._crews.get(str(crew_params_id))
        if isinstance(entry, str) and entry:
            return entry
        if isinstance(entry, dict):
            idx = entry.get("index") or entry.get("name")
            if isinstance(idx, str) and idx:
                return idx
        return DEFAULT_CAPTAIN_INDEX

    def get_build(self, player: PlayerInfo) -> tuple[str, str]:
        ship = self._ships.get(player.ship_params_id)
        if not isinstance(ship, dict) or not ship.get("index"):
            raise KeyError(
                f"Unknown ship_params_id={player.ship_params_id!r} in ships.json"
            )

        modern = self._modernizations.get("modernizations")
        if not isinstance(modern, dict):
            modern = {}

        ship_abilities = self._abilities.get(player.ship_params_id)
        abilities = (
            ship_abilities.get("params_id_to_index", {})
            if isinstance(ship_abilities, dict)
            else {}
        )
        if not isinstance(abilities, dict):
            abilities = {}

        name = "renderer"
        ship_index: str = ship["index"]
        ship_nation: str = str(ship.get("nation") or "")

        units = []
        player_units = getattr(player, "units", None)
        if player_units is not None and hasattr(player_units, "_asdict"):
            for v in player_units._asdict().values():
                if v and v in self._units:
                    units.append(self._units[v])

        upgrades = []
        for v in getattr(player, "modernization", ()) or ():
            if not v:
                continue
            mod_entry = modern.get(v)
            if isinstance(mod_entry, dict) and mod_entry.get("index"):
                upgrades.append(mod_entry["index"])

        captain = self._resolve_captain(player)

        species = ship.get("species", "")
        player_skills = getattr(player, "skills", None)
        try:
            skills = (
                list(player_skills.by_species(species))
                if species and player_skills is not None
                else []
            )
        except AttributeError:
            skills = []

        consumables = [
            abilities[v]
            for v in (getattr(player, "abilities", ()) or ())
            if v and v in abilities
        ]

        signals = []
        for v in getattr(player, "signals", ()) or ():
            if not v:
                continue
            ext_name = self._exteriors.get(v)
            if isinstance(ext_name, str) and ext_name.startswith(
                COMBAT_SIGNAL_PREFIX
            ):
                signals.append(ext_name)

        version = 2

        build_data = {
            "BuildName": name,
            "ShipIndex": ship_index,
            "Nation": ship_nation.replace("_", ""),
            "Modules": units,
            "Upgrades": upgrades,
            "Captain": captain,
            "Skills": skills,
            "Consumables": consumables,
            "Signals": signals,
            "BuildVersion": version,
        }
        b_build_data = json.dumps(build_data).encode()
        deflated = self.deflate(b_build_data)
        build_string = b64encode(deflated).decode("ascii")
        build_string = quote(build_string, safe="")
        return ship_index, build_string

    @staticmethod
    def deflate(data, compresslevel=9):
        compress = zlib.compressobj(
            compresslevel,
            zlib.DEFLATED,
            -zlib.MAX_WBITS,
            zlib.DEF_MEM_LEVEL,
            0,
        )
        deflated = compress.compress(data)
        deflated += compress.flush()
        return deflated
