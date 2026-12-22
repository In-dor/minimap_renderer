import struct

from replay_unpack.core import PrettyPrintObjectMixin
from replay_unpack.core.network.types import Vector3

_POS_STRUCT = struct.Struct("<iifffffffffb")


class Position(PrettyPrintObjectMixin):
    __slots__ = (
        "entityId",
        "vehicleId",
        "position",
        "positionError",
        "yaw",
        "pitch",
        "roll",
        "is_error",
    )

    def __init__(self, stream):
        (
            self.entityId,
            self.vehicleId,
            px,
            py,
            pz,
            ex,
            ey,
            ez,
            self.yaw,
            self.pitch,
            self.roll,
            self.is_error,
        ) = _POS_STRUCT.unpack(stream.read(45))
        self.position = Vector3.from_xyz(px, py, pz)
        self.positionError = Vector3.from_xyz(ex, ey, ez)
