import json
import logging
import os
import struct
import zlib
from typing import NamedTuple

import numpy as np

try:
    from Cryptodome.Cipher import Blowfish
except ImportError:
    from Crypto.Cipher import Blowfish

BASE_DIR = os.path.dirname(__file__)
WOWS_BLOWFISH_KEY = b"".join(
    [
        b"\x29",
        b"\xB7",
        b"\xC9",
        b"\x09",
        b"\x38",
        b"\x3F",
        b"\x84",
        b"\x88",
        b"\xFA",
        b"\x98",
        b"\xEC",
        b"\x4E",
        b"\x13",
        b"\x19",
        b"\x79",
        b"\xFB",
    ]
)

WOT_BLOWFISH_KEY = b"".join(
    [
        b"\xDE",
        b"\x72",
        b"\xBE",
        b"\xA0",
        b"\xDE",
        b"\x04",
        b"\xBE",
        b"\xB1",
        b"\xDE",
        b"\xFE",
        b"\xBE",
        b"\xEF",
        b"\xDE",
        b"\xAD",
        b"\xBE",
        b"\xEF",
    ]
)

REPLAY_SIGNATURE = b"\x12\x32\x34\x11"

WOWS_REPLAY = "wowsreplay"
WOT_REPLAY = "wotreplay"
TYPE_TO_KEY = {
    "wowsreplay": WOWS_BLOWFISH_KEY,
    "wotreplay": WOT_BLOWFISH_KEY,
}
ALLOWED_TYPES = set(TYPE_TO_KEY.keys())

_INT_STRUCT = struct.Struct("<i")

ReplayInfo = NamedTuple(
    "ReplayInfo",
    [
        ("game", str),
        ("engine_data", dict),
        ("extra_data", list),
        ("decrypted_data", bytes),
    ],
)


def decompress_replay_data(raw_compressed: bytes) -> bytes:
    """Decompress replay payload, salvaging partial data from truncated streams."""
    try:
        return zlib.decompress(raw_compressed)
    except zlib.error as exc:
        decompressor = zlib.decompressobj()
        try:
            salvaged = decompressor.decompress(raw_compressed)
            salvaged += decompressor.flush()
        except zlib.error:
            salvaged = b""
        if salvaged:
            logging.warning(
                "Recovered %d bytes from truncated compressed replay stream (%s)",
                len(salvaged),
                exc,
            )
            return salvaged
        raise


class ReplayReader:
    """
    # Header
    Every replay starts off with an 8 byte header, consisting of the following values:

    magic number - An unsigned 32 bit integer (4 bytes)
    block count - An unsigned 32 bit integer (4 bytes)
    """

    def __init__(self, replay_path, dump_binary=False):
        self._dump_binary_data = dump_binary
        self._replay_path = replay_path
        self._check_replay_exists()

        self._type = self._replay_path.rsplit(".", 1)[-1]
        if self._type not in ALLOWED_TYPES:
            raise ValueError(
                f"Replay must be in following extensions: {ALLOWED_TYPES}"
            )

    def get_replay_data(self) -> ReplayInfo:
        """
        Get open info about replay
        (stored as Json at the beginning of file)
        and closed one
        (after decrypt & decompress).
        """
        with open(self._replay_path, "rb") as f:
            if f.read(4) != REPLAY_SIGNATURE:
                raise ValueError(f"File {self._replay_path} is not a valid replay")

            (blocks_count,) = _INT_STRUCT.unpack(f.read(4))

            (block_size,) = _INT_STRUCT.unpack(f.read(4))
            engine_data = json.loads(f.read(block_size))

            extra_data = []
            for _ in range(max(0, blocks_count - 1)):
                (block_size,) = _INT_STRUCT.unpack(f.read(4))
                raw_block = f.read(block_size)
                try:
                    extra_data.append(json.loads(raw_block))
                except (ValueError, UnicodeDecodeError):
                    extra_data.append(raw_block)

            if self._type == WOWS_REPLAY:
                game = "wows"
            elif self._type == WOT_REPLAY:
                game = "wot"
            else:
                raise ValueError(f"Unsupported replay type: {self._type}")

            decrypted_data = decompress_replay_data(self._decrypt_data(f.read()))

            if self._dump_binary_data:
                self._save_decrypted_data(decrypted_data)

            return ReplayInfo(
                game=game,
                engine_data=engine_data,
                extra_data=extra_data,
                decrypted_data=decrypted_data,
            )

    def _save_decrypted_data(self, decrypted_data):
        """
        Save decrypted data into file named as
        given replay, but with '.hex' postfix.
        """
        try:
            replay_name = os.path.basename(self._replay_path)
            with open(f"{replay_name}.hex", "wb") as df:
                df.write(decrypted_data)
        except OSError as e:
            logging.warning("Cannot dump replay: %s", e)

    def _check_replay_exists(self):
        """
        Check if replay really exists.
        """
        if not os.path.exists(self._replay_path):
            raise FileNotFoundError(f"File does not exists: {self._replay_path}")

    def _decrypt_data(self, dirty_data: bytes) -> bytes:
        """Batch Blowfish-ECB decryption with cumulative 64-bit XOR chaining."""
        if len(dirty_data) <= 8:
            return b""

        # Skip the first 8-byte header chunk and truncate to 8-byte ECB boundary
        raw = memoryview(dirty_data)[8:]
        aligned_len = (len(raw) // 8) * 8
        if aligned_len == 0:
            return b""

        blowfish = Blowfish.new(TYPE_TO_KEY[self._type], Blowfish.MODE_ECB)
        decrypted = blowfish.decrypt(bytes(raw[:aligned_len]))
        blocks = np.frombuffer(decrypted, dtype="<u8")
        return np.bitwise_xor.accumulate(blocks).tobytes()
