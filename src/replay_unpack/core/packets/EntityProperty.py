import struct

from replay_unpack.core import PrettyPrintObjectMixin
from replay_unpack.core.network.types import BinaryStream

_HDR_STRUCT = struct.Struct("<II")


class EntityProperty(PrettyPrintObjectMixin):
    """Fires when server requests client to change entity's property."""

    __slots__ = ("objectID", "messageId", "data")

    def __init__(self, stream):
        self.objectID, self.messageId = _HDR_STRUCT.unpack(stream.read(8))
        self.data = BinaryStream(stream)
