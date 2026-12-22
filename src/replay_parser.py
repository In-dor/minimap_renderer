import json
import logging
import os
import struct
from typing import BinaryIO

from replay_unpack.clients import wows
from replay_unpack.replay_reader import (
    REPLAY_SIGNATURE,
    ReplayInfo,
    ReplayReader,
    decompress_replay_data,
)

_INT_STRUCT = struct.Struct("<i")


class DefaultEncoder(json.JSONEncoder):
    def default(self, o):
        try:
            return o.__dict__
        except AttributeError:
            return str(o)


class CustomReader(ReplayReader):
    # noinspection PyMissingConstructor
    def __init__(self, fp: BinaryIO, dump_binary=False):
        self._dump_binary_data = dump_binary
        self._fp = fp
        self._replay_path = getattr(fp, "name", "<stream>")
        self._type = "wowsreplay"

    def get_replay_data(self) -> ReplayInfo:
        """
        Get open info about replay
        (stored as Json at the beginning of file)
        and closed one
        (after decrypt & decompress).
        """
        if self._fp.read(4) != REPLAY_SIGNATURE:
            raise ValueError(f"File {self._replay_path} is not a valid replay")

        (blocks_count,) = _INT_STRUCT.unpack(self._fp.read(4))

        (block_size,) = _INT_STRUCT.unpack(self._fp.read(4))
        engine_data = json.loads(self._fp.read(block_size))

        extra_blocks: list[bytes] = []
        for _ in range(max(0, blocks_count - 1)):
            (block_size,) = _INT_STRUCT.unpack(self._fp.read(4))
            extra_blocks.append(self._fp.read(block_size))

        decrypted_data = decompress_replay_data(self._decrypt_data(self._fp.read()))

        if self._dump_binary_data:
            self._save_decrypted_data(decrypted_data)

        return ReplayInfo(
            game="wows",
            engine_data=engine_data,
            extra_data=extra_blocks,
            decrypted_data=decrypted_data,
        )


class ReplayParser:
    BASE_PATH = os.path.dirname(__file__)

    def __init__(
        self,
        fp: BinaryIO,
        strict: bool = False,
        raw_data_output=None,
        logging_level: int = logging.ERROR,
        hooks=None,
        parse_config=None,
    ):
        self._fp = fp
        self._is_strict_mode = strict
        self._reader = CustomReader(fp)
        self._raw_data_output = raw_data_output
        self._logging_level = logging_level
        self._hooks = hooks
        self._parse_config = parse_config
        self._last_post_battle = None

    def get_info(self):
        replay = self._reader.get_replay_data()
        self._last_post_battle = None

        error = None
        try:
            hidden_data = self._get_hidden_data(replay)
        except Exception as e:
            if isinstance(e, RuntimeError):
                error = str(e)
            logging.exception(e)
            hidden_data = None

            # raise error in strict mode
            if self._is_strict_mode:
                raise

        return dict(
            open=replay.engine_data,
            extra_data=replay.extra_data,
            extra_blocks=tuple(replay.extra_data),
            hidden=hidden_data,
            post_battle=self._last_post_battle,
            error=error,
        )

    def _get_hidden_data(self, replay: ReplayInfo):
        if replay.game == "wows":
            player = wows.ReplayPlayer(
                replay.engine_data.get("clientVersionFromXml")
                .replace(" ", "")
                .split(","),
                hooks=self._hooks,
                parse_config=self._parse_config,
            )
        else:
            raise NotImplementedError(f"Unsupported replay game: {replay.game}")

        if self._raw_data_output:
            with open(self._raw_data_output, "wb") as fp:
                fp.write(replay.decrypted_data)

        try:
            player.play(replay.decrypted_data, self._is_strict_mode)
        finally:
            self._last_post_battle = getattr(player, "post_battle", None)

        info = player.get_info()
        if isinstance(info, dict) and "replay_data" in info and replay.extra_data:
            rd = info["replay_data"]
            if hasattr(rd, "_replace") and "extra_blocks" in getattr(rd, "_fields", ()):
                info["replay_data"] = rd._replace(
                    extra_blocks=tuple(
                        b if isinstance(b, bytes) else bytes(b)
                        for b in replay.extra_data
                    )
                )
        return info


def main(replay, strict_mode, raw_data_output):
    logging.basicConfig(level=getattr(logging, namespace.log_level))

    with open(replay, "rb") as fp:
        replay_info = ReplayParser(
            fp, strict=strict_mode, raw_data_output=raw_data_output
        ).get_info()

    import pickle

    with open("data.dat", "wb") as f:
        pickle.dump(replay_info["hidden"]["replay_data"], f)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--replay", type=str, required=True)
    parser.add_argument(
        "--log_level",
        choices=["CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG"],
        required=False,
        default="ERROR",
    )
    parser.add_argument("--strict_mode", action="store_true", required=False)
    parser.add_argument(
        "--raw_data_output",
        help="File where raw replay content (decoded and decompressed) will be written",
        required=False,
        default=None,
    )

    namespace = parser.parse_args()
    main(namespace.replay, namespace.strict_mode, namespace.raw_data_output)
