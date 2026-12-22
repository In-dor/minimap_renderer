import json
import struct

from replay_unpack.core import PrettyPrintObjectMixin

_LEN_STRUCT = struct.Struct("<I")


class PostBattleResults(PrettyPrintObjectMixin):
    """Post-battle JSON summary packet (packet type 0x22 on WoWS >= 12.6.0)."""

    __slots__ = ("data",)

    def __init__(self, stream):
        self.data = None
        hdr = stream.read(4)
        if len(hdr) < 4:
            return
        (jlen,) = _LEN_STRUCT.unpack(hdr)
        if jlen <= 0:
            return
        payload = stream.read(jlen)
        if len(payload) == jlen and payload.startswith(b"{"):
            try:
                self.data = json.loads(payload.decode("utf-8", errors="replace"))
            except ValueError:
                self.data = None
