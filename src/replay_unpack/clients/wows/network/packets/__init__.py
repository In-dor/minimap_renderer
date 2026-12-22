from replay_unpack.core.packets import (
    BasePlayerCreate,
    EntityControl,
    EntityEnter,
    EntityLeave,
    EntityMethod,
    EntityProperty,
    NestedProperty,
    Position,
    Version,
)

from .CellPlayerCreate import CellPlayerCreate
from .EntityCreate import EntityCreate
from .Map import Map
from .PlayerPosition import PlayerPosition
from .PostBattleResults import PostBattleResults

PACKETS_MAPPING = {
    0x0: BasePlayerCreate,
    0x1: CellPlayerCreate,
    0x2: EntityControl,
    0x3: EntityEnter,
    0x4: EntityLeave,
    0x5: EntityCreate,
    # 0x6
    0x7: EntityProperty,
    0x8: EntityMethod,
    0x27: Map,
    0x22: NestedProperty,
    0x0A: Position,
    0x16: Version,
    0x2B: PlayerPosition,
}

PACKETS_MAPPING_12_6_0 = {
    0x0: BasePlayerCreate,
    0x1: CellPlayerCreate,
    0x2: EntityControl,
    0x3: EntityEnter,
    0x4: EntityLeave,
    0x5: EntityCreate,
    # 0x6
    0x7: EntityProperty,
    0x8: EntityMethod,
    0x22: PostBattleResults,
    0x28: Map,
    0x23: NestedProperty,
    0x0A: Position,
    0x16: Version,
    0x2C: PlayerPosition,
}


__all__ = [
    "EntityMethod",
    "Map",
    "Position",
    "EntityCreate",
    "EntityEnter",
    "EntityLeave",
    "EntityControl",
    "BasePlayerCreate",
    "EntityProperty",
    "CellPlayerCreate",
    "NestedProperty",
    "PlayerPosition",
    "PostBattleResults",
    "Version",
    "PACKETS_MAPPING",
    "PACKETS_MAPPING_12_6_0",
]
