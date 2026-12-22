import struct

from replay_unpack.core import PrettyPrintObjectMixin

_VEC3_STRUCT = struct.Struct("<fff")


class Vector3(PrettyPrintObjectMixin):
    __slots__ = ("x", "y", "z")

    def __init__(self, stream):
        self.x, self.y, self.z = _VEC3_STRUCT.unpack(stream.read(12))

    @classmethod
    def from_xyz(cls, x: float, y: float, z: float) -> "Vector3":
        obj = cls.__new__(cls)
        obj.x = x
        obj.y = y
        obj.z = z
        return obj
