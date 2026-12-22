import struct
from io import BytesIO

_HEADER_STRUCT = struct.Struct("<IIf")


class NetPacket:
    __slots__ = ("size", "type", "time", "raw_data")

    def __init__(self, stream):
        header = stream.read(12)
        if len(header) < 12:
            raise EOFError(
                f"Truncated NetPacket header: expected 12 bytes, got {len(header)}"
            )
        self.size, self.type, self.time = _HEADER_STRUCT.unpack(header)
        payload = stream.read(self.size)
        if len(payload) < self.size:
            raise EOFError(
                f"Truncated NetPacket payload: expected {self.size} bytes, got {len(payload)}"
            )
        self.raw_data = BytesIO(payload)

    def __repr__(self):
        return f"TIME: {self.time} TYPE: {hex(self.type)} SIZE: {self.size} DATA: {self.raw_data}"
