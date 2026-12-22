"""Compatibility shim for legacy `replay_unpack.clients.wows.versions.<ver>` imports.

All 58 per-version Python copies have been converged into the unified
`BattleController`, `ProtocolProfile`, `PlayersInfo`, and `constants` modules.
This lightweight finder keeps external imports such as
`importlib.import_module("replay_unpack.clients.wows.versions.15_11_0.constants")`
working seamlessly without duplicating Python code across 58 version folders.
"""

import importlib.abc
import importlib.machinery
import os
import sys

from ..battle_controller import BattleController as _UnifiedBattleController
from ..constants import (
    DEATH_TYPES,
    Category,
    DamageStatsType,
    Status,
    TaskType,
    get_property_maps,
)
from ..helper import VERSIONS_DIR, is_version_supported
from ..players_info import PlayersInfo as _UnifiedPlayersInfo
from ..players_info import PlayerType
from ..protocol_profiles import get_protocol_profile

__author__ = "Aleksandr Shyshatsky"

_PREFIX = __name__ + "."


def _make_version_controller_cls(version: str):
    class _VersionBattleController(_UnifiedBattleController):
        def __init__(self, subscriptions=None):
            super().__init__(version=version, subscriptions=subscriptions)

    _VersionBattleController.__name__ = "BattleController"
    _VersionBattleController.__qualname__ = "BattleController"
    return _VersionBattleController


def _make_version_players_info_cls(rev: str):
    class _VersionPlayersInfo(_UnifiedPlayersInfo):
        def __init__(self):
            super().__init__(rev=rev)

    _VersionPlayersInfo.__name__ = "PlayersInfo"
    _VersionPlayersInfo.__qualname__ = "PlayersInfo"
    return _VersionPlayersInfo


class _VersionCompatLoader(importlib.abc.Loader):
    def __init__(self, version: str, submodule: str | None):
        self._version = version
        self._submodule = submodule

    def create_module(self, spec):
        return None

    def exec_module(self, module):
        ver = self._version
        sub = self._submodule
        if sub is None:
            module.BattleController = _make_version_controller_cls(ver)
            module.__all__ = ["BattleController"]
        elif sub == "battle_controller":
            module.BattleController = _make_version_controller_cls(ver)
        elif sub == "constants":
            profile = get_protocol_profile(ver)
            p_map, b_map, o_map, bld_map = get_property_maps(profile.player_map_rev)
            module.id_property_map = p_map
            module.property_id_map = {v: k for k, v in p_map.items()}
            module.id_property_map_bots = b_map
            module.property_id_map_bots = {v: k for k, v in b_map.items()}
            module.id_property_map_observer = o_map
            module.id_property_map_buildings = bld_map
            module.property_id_map_bots_observer = {v: k for k, v in o_map.items()}
            module.DamageStatsType = DamageStatsType
            module.Category = Category
            module.Status = Status
            module.TaskType = TaskType
            module.DEATH_TYPES = DEATH_TYPES
        elif sub == "players_info":
            profile = get_protocol_profile(ver)
            module.PlayerType = PlayerType
            module.PlayersInfo = _make_version_players_info_cls(profile.player_map_rev)


class _VersionCompatFinder(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path, target=None):
        if not fullname.startswith(_PREFIX):
            return None
        rest = fullname[len(_PREFIX):]
        parts = rest.split(".")
        if len(parts) == 1:
            ver = parts[0]
            if not is_version_supported(ver):
                return None
            spec = importlib.machinery.ModuleSpec(
                fullname, _VersionCompatLoader(ver, None), is_package=True
            )
            spec.submodule_search_locations = [os.path.join(VERSIONS_DIR, ver)]
            return spec
        if len(parts) == 2:
            ver, sub = parts
            if sub not in ("battle_controller", "constants", "players_info"):
                return None
            if not is_version_supported(ver):
                return None
            return importlib.machinery.ModuleSpec(
                fullname, _VersionCompatLoader(ver, sub), is_package=False
            )
        return None


if not any(isinstance(f, _VersionCompatFinder) for f in sys.meta_path):
    sys.meta_path.insert(0, _VersionCompatFinder())
