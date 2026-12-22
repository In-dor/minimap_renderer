import logging
from abc import ABC
from io import BytesIO

from replay_unpack.core.entity import SubscriptionRegistry

from .net_packet import NetPacket

_LOGGER = logging.getLogger(__name__)


class PlayerBase:
    def __init__(self, version: list[str]):
        self._version = tuple(int(i) for i in version)
        self._definitions = self._get_definitions(version)
        self._mapping = self._get_packets_mapping()

    def _get_definitions(self, version):
        raise NotImplementedError

    def _get_packets_mapping(self):
        raise NotImplementedError

    def _deserialize_packet(self, packet: NetPacket):
        packet_cls = self._mapping.get(packet.type)
        if packet_cls is not None:
            return packet_cls(packet.raw_data)
        if _LOGGER.isEnabledFor(logging.INFO):
            _LOGGER.info(
                "unknown packet %s %s",
                hex(packet.type),
                packet.raw_data.read().hex(),
            )
        return None

    def _process_packet(self, packet, t: float):
        raise NotImplementedError

    def play(self, replay_data, strict_mode=False):
        io = BytesIO(replay_data)
        data_len = len(replay_data)
        while io.tell() < data_len:
            packet = None
            try:
                packet = NetPacket(io)
                deserialized = self._deserialize_packet(packet)
                if deserialized is not None:
                    self._process_packet(deserialized, packet.time)
            except Exception:
                if packet is not None:
                    logging.exception(
                        "Problem with packet %s:%s:%s",
                        packet.time,
                        packet.type,
                        self._mapping.get(packet.type),
                    )
                else:
                    logging.exception(
                        "Problem reading NetPacket at offset %s/%s",
                        io.tell(),
                        data_len,
                    )
                if strict_mode:
                    raise
                if packet is None:
                    # Stream truncated mid-header or mid-payload; stop cleanly
                    # so already-parsed frames remain intact.
                    break


class ControlledPlayerBase(PlayerBase, ABC):
    def __init__(self, version, hooks=None):
        self._subscriptions = SubscriptionRegistry()
        self._battle_controller = self._get_controller(version)
        if hooks is not None:
            self._subscriptions.apply_hooks(hooks)

        super().__init__(version)

    @property
    def subscriptions(self) -> SubscriptionRegistry:
        return self._subscriptions

    def _get_controller(self, version):
        raise NotImplementedError

    def get_info(self):
        return self._battle_controller.get_info()
