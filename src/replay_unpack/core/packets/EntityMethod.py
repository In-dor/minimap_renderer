import struct

from replay_unpack.core import PrettyPrintObjectMixin
from replay_unpack.core.network.types import BinaryStream

_HDR_STRUCT = struct.Struct("<II")


class EntityMethod(PrettyPrintObjectMixin):
    """Fires when server requests client to call entity's method."""

    __slots__ = ("entityId", "messageId", "data")

    def __init__(self, stream):
        self.entityId, self.messageId = _HDR_STRUCT.unpack(stream.read(8))
        self.data = BinaryStream(stream)
