import logging
from io import BytesIO
from typing import Any

from renderer.data import ParseConfig
from replay_unpack.core import Entity
from replay_unpack.core.network.net_packet import NetPacket
from replay_unpack.core.network.player import ControlledPlayerBase

from .battle_controller import BattleController
from .helper import get_definitions, is_version_supported
from .network.packets import (
    PACKETS_MAPPING,
    PACKETS_MAPPING_12_6_0,
    BasePlayerCreate,
    CellPlayerCreate,
    EntityCreate,
    EntityEnter,
    EntityLeave,
    EntityMethod,
    EntityProperty,
    Map,
    NestedProperty,
    PlayerPosition,
    Position,
    PostBattleResults,
    Version,
)

_LOGGER = logging.getLogger(__name__)
_MAX_QUICK_CMD_BYTES = 64


class ReplayPlayer(ControlledPlayerBase):
    def __init__(self, version, hooks=None, parse_config: ParseConfig | None = None):
        self._current_packet_time: float = 0.0
        self._battle_start_time: float | None = None
        self._quick_commands: list[tuple[float, int, Any]] = []
        self._post_battle: dict[str, Any] | None = None
        self._parse_config = (
            parse_config if parse_config is not None else ParseConfig()
        )
        super().__init__(version, hooks=hooks)
        self._subscriptions.subscribe_method_call(
            "Avatar", "receive_CommonCMD", self._on_common_cmd
        )
        self._packet_handlers = {
            Version: self._handle_version,
            Map: self._handle_map,
            BasePlayerCreate: self._handle_base_player_create,
            CellPlayerCreate: self._handle_cell_player_create,
            EntityEnter: self._handle_entity_enter,
            EntityLeave: self._handle_entity_leave,
            EntityCreate: self._handle_entity_create,
            Position: self._handle_position,
            PlayerPosition: self._handle_player_position,
            EntityMethod: self._handle_entity_method,
            EntityProperty: self._handle_entity_property,
            NestedProperty: self._handle_nested_property,
            PostBattleResults: self._handle_post_battle,
        }

    @property
    def post_battle(self) -> dict[str, Any] | None:
        return self._post_battle

    @property
    def quick_commands(self) -> list[tuple[float, int, Any]]:
        return self._quick_commands

    def _on_common_cmd(self, entity: Entity, *args, **kwargs):
        # Legacy 0.11.6..12.6.0 signature:
        # (BOOL sub_flag, PLAYER_ID sender_id, UINT8 cid, UINT32 arg3, UINT64 arg4)
        if len(args) == 5 and not kwargs:
            sub_flag, sender_id, cid, arg3, arg4 = args
            self._quick_commands.append(
                (
                    self._current_packet_time,
                    int(sender_id),
                    ("legacy5", bool(sub_flag), int(cid), int(arg3), int(arg4)),
                )
            )
            return

        # Modern 12.7+ signature: (playerId: PLAYER_ID, command: QUICK_COMMAND bytes)
        cmd_blob = kwargs.get("command")
        if cmd_blob is None and len(args) > 1:
            cmd_blob = args[1]
        p_id = kwargs.get("playerId")
        if p_id is None and len(args) > 0:
            p_id = args[0]

        if isinstance(cmd_blob, bytes | bytearray):
            if len(cmd_blob) > _MAX_QUICK_CMD_BYTES:
                _LOGGER.warning(
                    "Truncating oversized CommonCMD blob (%d bytes) to %d bytes",
                    len(cmd_blob),
                    _MAX_QUICK_CMD_BYTES,
                )
            self._quick_commands.append(
                (
                    self._current_packet_time,
                    int(p_id or 0),
                    bytes(cmd_blob[:_MAX_QUICK_CMD_BYTES]),
                )
            )
        elif cmd_blob is not None:
            _LOGGER.warning(
                "Ignoring unexpected CommonCMD payload type: %s",
                type(cmd_blob).__name__,
            )

    def get_info(self):
        info = super().get_info()
        if isinstance(info, dict):
            info["quick_commands"] = list(self._quick_commands)
            info["battle_start_time"] = self._battle_start_time
        return info

    def _deserialize_packet(self, packet: NetPacket):
        packet_cls = self._mapping.get(packet.type)
        if packet_cls is not None:
            return packet_cls(packet.raw_data)

        if _LOGGER.isEnabledFor(logging.DEBUG) and packet.size <= 1024:
            _LOGGER.debug(
                "unknown packet %s %s",
                hex(packet.type),
                packet.raw_data.read().hex(),
            )
        return None

    def _get_definitions(self, version):
        try:
            return get_definitions("_".join(version[:4]))
        except RuntimeError:
            return get_definitions("_".join(version[:3]))

    def _get_controller(self, version):
        for ver_str in ("_".join(version[:4]), "_".join(version[:3])):
            if is_version_supported(ver_str):
                return BattleController(
                    version=ver_str,
                    subscriptions=self._subscriptions,
                    parse_config=self._parse_config,
                )
        raise RuntimeError(
            f"version {'_'.join(version[:3])} is not supported currently"
        )

    def _get_packets_mapping(self):
        # Since client 12.6.0, packet indices shifted and 0x22 carries post-battle JSON.
        if self._version[:3] >= (12, 6, 0):
            return PACKETS_MAPPING_12_6_0
        return PACKETS_MAPPING

    def _handle_version(self, packet: Version):
        self._battle_controller._version = packet.version

    def _handle_map(self, packet: Map):
        if _LOGGER.isEnabledFor(logging.DEBUG):
            _LOGGER.debug("Welcome to map %s: %s", packet.name, packet.arenaId)
        self._battle_controller.map = packet.name

    def _handle_base_player_create(self, packet: BasePlayerCreate):
        if packet.entityId in self._battle_controller.entities:
            base_player = self._battle_controller.entities[packet.entityId]
        else:
            base_player = Entity(
                id_=packet.entityId,
                spec=self._definitions.get_entity_def_by_name("Avatar"),
                subscriptions=self._subscriptions,
            )

        # Base properties are internal, stored in XML definition order
        io = BytesIO(packet.value.value)
        for index in range(len(base_player.base_properties)):
            base_player.set_base_property(index, io)

        self._battle_controller.create_entity(base_player)
        self._battle_controller.on_player_enter_world(packet.entityId)

    def _handle_cell_player_create(self, packet: CellPlayerCreate):
        if packet.entityId in self._battle_controller.entities:
            cell_player = self._battle_controller.entities[packet.entityId]
        else:
            cell_player = Entity(
                id_=packet.entityId,
                spec=self._definitions.get_entity_def_by_name("Avatar"),
                subscriptions=self._subscriptions,
            )

        # Cell properties are internal, stored in XML definition order
        io = packet.value.io()
        for index in range(len(cell_player.client_properties_internal)):
            cell_player.set_client_property_internal(index, io)
        self._battle_controller.create_entity(cell_player)

    def _handle_entity_enter(self, packet: EntityEnter):
        self._battle_controller.entities[packet.entityId].is_in_aoi = True

    def _handle_entity_leave(self, packet: EntityLeave):
        self._battle_controller.entities[packet.entityId].is_in_aoi = False
        self._battle_controller.leave_entity(packet.entityId)

    def _handle_entity_create(self, packet: EntityCreate):
        entity = Entity(
            id_=packet.entityID,
            spec=self._definitions.get_entity_def_by_index(packet.type),
            subscriptions=self._subscriptions,
        )
        entity.position = packet.position

        # Decode all initial properties first (notify=False), register entity in controller,
        # then dispatch property-change callbacks in original packet order.
        values = packet.state.io()
        values_count = values.read(1)[0]
        deferred_props = []
        for _ in range(values_count):
            idx = values.read(1)[0]
            res = entity.set_client_property(idx, values, notify=False)
            if res is not None:
                deferred_props.append(res)
        assert values.read() == b""

        self._battle_controller.create_entity(entity)

        for prop_name, value in deferred_props:
            entity.notify_client_property(prop_name, value)

    def _handle_position(self, packet: Position):
        entity = self._battle_controller.entities[packet.entityId]
        entity.position = packet.position
        entity.yaw = packet.yaw
        entity.pitch = packet.pitch
        entity.roll = packet.roll

    def _handle_player_position(self, packet: PlayerPosition):
        try:
            if packet.entityId2 != 0:
                # Link slave (entityId1) position to master (entityId2), e.g. Avatar -> Vehicle
                master_entity = self._battle_controller.entities[packet.entityId2]
                slave_entity = self._battle_controller.entities[packet.entityId1]

                slave_entity.position = master_entity.position
                slave_entity.yaw = master_entity.yaw
                slave_entity.pitch = master_entity.pitch
                slave_entity.roll = master_entity.roll
            elif packet.entityId1 != 0:
                # Regular position update for entityId1 without a secondary linked entity
                e = self._battle_controller.entities[packet.entityId1]
                e.position = packet.position
                e.yaw = packet.yaw
                e.pitch = packet.pitch
                e.roll = packet.roll
        except KeyError:
            # Entity not yet created
            pass

    def _handle_entity_method(self, packet: EntityMethod):
        entity = self._battle_controller.entities[packet.entityId]
        entity.call_client_method(packet.messageId, packet.data.io())

    def _handle_entity_property(self, packet: EntityProperty):
        entity = self._battle_controller.entities[packet.objectID]
        entity.set_client_property(packet.messageId, packet.data.io())

    def _handle_nested_property(self, packet: NestedProperty):
        e = self._battle_controller.entities[packet.entity_id]
        if _LOGGER.isEnabledFor(logging.DEBUG):
            _LOGGER.debug(
                "nested property request for id=%s isSlice=%s packet=%s",
                e.id,
                packet.is_slice,
                packet.payload.hex(),
            )
        packet.read_and_apply(e)

    def _handle_post_battle(self, packet: PostBattleResults):
        if packet.data is not None:
            self._post_battle = packet.data

    def _process_packet(self, packet, t: float):
        self._current_packet_time = t
        self._battle_controller.set_packet_time(t)
        if (
            self._battle_start_time is None
            and getattr(self._battle_controller, "_battle_stage", -1) == 0
        ):
            self._battle_start_time = t

        handler = self._packet_handlers.get(type(packet))
        if handler is not None:
            handler(packet)
