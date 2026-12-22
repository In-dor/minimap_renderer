import struct

from replay_unpack.core import PrettyPrintObjectMixin
from replay_unpack.core.network.types import Vector3

_PPOS_STRUCT = struct.Struct("<iiffffff")


class PlayerPosition(PrettyPrintObjectMixin):
    __slots__ = (
        "entityId1",
        "entityId2",
        "position",
        "yaw",
        "pitch",
        "roll",
    )

    def __init__(self, stream):
        (
            self.entityId1,
            self.entityId2,
            px,
            py,
            pz,
            self.yaw,
            self.pitch,
            self.roll,
        ) = _PPOS_STRUCT.unpack(stream.read(32))
        self.position = Vector3.from_xyz(px, py, pz)
