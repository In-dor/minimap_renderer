import struct
from io import BytesIO

from replay_unpack.core import PrettyPrintObjectMixin

_LEN_STRUCT = struct.Struct("<I")


class BinaryStream(PrettyPrintObjectMixin):
    __slots__ = ("_length", "value")

    def __init__(self, stream):
        (self._length,) = _LEN_STRUCT.unpack(stream.read(4))
        self.value = stream.read(self._length)

    def io(self):
        return BytesIO(self.value)
