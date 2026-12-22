import logging
import math
import struct
from io import BytesIO

from renderer.data import (
    AcousticTorpedo,
    AirDrop,
    BattleResult,
    Building,
    BuildingInfo,
    Consumable,
    ControlPoint,
    DropZone,
    Events,
    Frag,
    Message,
    Minefield,
    Missile,
    OilLeak,
    OwnerTactical,
    ParseConfig,
    Plane,
    PlayerInfo,
    PullTarget,
    ReplayData,
    Score,
    ShellHitDetail,
    Shot,
    Skills,
    Smoke,
    SonarPing,
    Torpedo,
    UniqueTrigger,
    Units,
    Vehicle,
    Ward,
    WeatherSnapshot,
)
from replay_unpack.core import IBattleController
from replay_unpack.core.entity import Entity, SubscriptionRegistry
from replay_unpack.core.entity_def.data_types.nested_types import PyFixedDict
from replay_unpack.utils import (
    restricted_loads,
    unpack_plane_id,
    unpack_values,
)

from .constants import DEATH_TYPES, Category, DamageStatsType, Status, TaskType
from .players_info import PlayersInfo, PlayerType
from .protocol_profiles import ProtocolProfile, VersionLike, get_protocol_profile

_LOGGER = logging.getLogger(__name__)
_U32_STRUCT = struct.Struct("<L")
_U32x2_STRUCT = struct.Struct("<LL")
_U32x4_STRUCT = struct.Struct("<LLLL")
_MINEFIELD_STRUCT = struct.Struct("<BQIBBIfff")
_MINIMAP_PACK_PATTERN = (
    (-2500.0, 2500.0, 11),
    (-2500.0, 2500.0, 11),
    (-3.141592753589793, 3.141592753589793, 8),
)


def _count_alive_planes(planes_health_mask: int) -> int:
    """Count alive planes from the 3-bit-per-plane health bitmask."""
    alive = 0
    mask = int(planes_health_mask)
    while mask > 0:
        if mask & 0x7:
            alive += 1
        mask >>= 3
    return alive


def _decode_name(raw) -> str:
    if isinstance(raw, bytes):
        return raw.decode("utf-8", errors="replace")
    if not isinstance(raw, str):
        return str(raw)
    try:
        return raw.encode("ISO8859-1").decode("UTF-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return raw


def _pack_shot_id(owner_id: int, shot_id: int) -> int:
    return (int(owner_id) << 16) | int(shot_id)


class BattleController(IBattleController):
    """Unified WoWS BattleController driven by ProtocolProfile."""

    def __init__(
        self,
        version: VersionLike = "15_11_0",
        profile: ProtocolProfile | None = None,
        subscriptions: SubscriptionRegistry | None = None,
        parse_config: ParseConfig | None = None,
    ):
        self._profile = (
            profile if profile is not None else get_protocol_profile(version)
        )
        self._subscriptions = (
            subscriptions if subscriptions is not None else SubscriptionRegistry()
        )
        self._parse_config = (
            parse_config if parse_config is not None else ParseConfig()
        )

        self._entities: dict[int, Entity] = {}
        self._battle_logic: Entity | None = None
        self._achievements: dict[int, dict[int, int]] = {}
        self._ribbons: dict[int, dict[int, int]] = {}
        self._players = PlayersInfo(rev=self._profile.player_map_rev)
        self._battle_result = None
        self._damage_maps: dict[str, dict[int, tuple]] = {
            name: {} for name in DamageStatsType.ids
        }
        self._shots_damage_map: dict[int, dict[int, int]] = {}
        self._death_map: list[tuple[int, int, int]] = []
        self._map = ""
        self._player_id: int | None = None
        self._arena_id: int = 0
        self._dead_planes: dict[int, int] = {}

        # Dirty-tracked snapshots to eliminate per-second copy.deepcopy
        self._damage_maps_dirty = True
        self._damage_maps_snapshot: dict[str, dict[int, tuple]] = {}
        self._ribbons_dirty = True
        self._ribbons_snapshot: dict[int, dict[int, int]] = {}
        self._achievements_dirty = True
        self._achievements_snapshot: dict[int, dict[int, int]] = {}

        #######################################################################
        self._owner: dict = {}
        self._durations: list[int] = []
        self._time_left: int = 0
        self._battle_stage: int = -1
        self._dict_info: dict[int, PlayerInfo] = {}
        self._dict_building_info: dict[int, BuildingInfo] = {}
        self._dict_vehicle: dict[int, Vehicle] = {}
        self._dict_building: dict[int, Building] = {}
        self._pending_building_updates: dict[int, dict] = {}
        self._dict_smoke: dict[int, Smoke] = {}
        self._dict_plane: dict[int, Plane] = {}
        self._dict_ward: dict[int, Ward] = {}
        self._dict_score: dict[int, Score] = {}
        self._dict_control: dict[int, ControlPoint] = {}
        self._vehicle_to_id: dict[int, int] = {}
        self._dict_events: dict[int, Events] = {}
        self._version: str = ""
        self._battle_type: int = 0
        self._win_score: int = 1000
        self._packet_time: float = 0.0
        self._battle_result_nt: BattleResult = BattleResult(-1, -1)

        # ACCUMULATORS #
        self._acc_shots: list[Shot] = []
        self._acc_torpedoes: dict[int, Torpedo] = {}
        self._acc_hits: list[int] = []
        self._acc_consumables: dict[int, list[Consumable]] = {}
        self._acc_frags: list[Frag] = []
        self._acc_message: list[Message] = []
        self._acc_acoustic_torpedoes: dict[int, AcousticTorpedo] = {}

        # Wave 2 A1-A7 & B1-B6 state and accumulators
        self._squadron_hp: dict[int, tuple[float, int]] = {}
        self._squadron_hp_dirty: bool = False
        self._squadron_hp_snapshot: dict[int, tuple[float, int]] | None = None
        self._acc_sonar_pings: list[SonarPing] = []
        self._acc_oil_leaks: list[OilLeak] = []
        self._acc_air_drops: list[AirDrop] = []
        self._acc_missiles: list[Missile] = []
        self._acc_unique_triggers: list[UniqueTrigger] = []
        self._acc_consumable_ends: list[tuple[int, int]] = []
        self._dict_minefields: dict[int, Minefield] = {}
        self._minefields_dirty: bool = False
        self._minefields_snapshot: dict[int, Minefield] | None = None
        self._weather_snapshot: WeatherSnapshot | None = None
        self._drops_dirty: bool = False
        self._drops_snapshot: tuple[DropZone, ...] = ()
        self._airships_dirty: bool = False
        self._airships_snapshot: tuple[PullTarget, ...] = ()
        self._airship_paths: dict[int, tuple[tuple[float, float], ...]] = {}
        self._vehicle_buffs: dict[int, tuple[tuple[int, int], ...]] = {}
        self._attention_markers: list[dict] = []
        self._torpedo_chasing: dict[int, bool] = {}
        self._shell_info: list[ShellHitDetail] = []

        # Owner tactical state (A5/B3/B4)
        self._has_owner_tactical: bool = False
        self._owner_tactical_dirty: bool = False
        self._owner_tactical_snapshot: OwnerTactical | None = None
        self._spotted_ids: tuple[int, ...] = ()
        self._vis_ship: float = 0.0
        self._vis_plane: float = 0.0
        self._vis_smoke: float = 0.0
        self._rpf_sector: int = -1
        self._priority_target_cnt: int = 0
        self._acc_artillery_alerts: list[int] = []
        self._missile_tubes_ready: int = -1

        self._register_subscriptions()

    def _register_subscriptions(self) -> None:
        sub = self._subscriptions
        prof = self._profile

        # Avatar & Vehicle core methods
        sub.subscribe_method_call("Avatar", "onBattleEnd", self.onBattleEnd)
        sub.subscribe_method_call(
            "Avatar", "onArenaStateReceived", self.onArenaStateReceived
        )
        sub.subscribe_method_call(
            "Avatar", "onGameRoomStateChanged", self.onPlayerInfoUpdate
        )
        sub.subscribe_method_call(
            "Avatar", "receiveVehicleDeath", self.receiveVehicleDeath
        )
        sub.subscribe_method_call("Vehicle", "setConsumables", self.onSetConsumable)
        sub.subscribe_method_call(
            "Avatar", "onAchievementEarned", self.onAchievementEarned
        )
        sub.subscribe_method_call(
            "Avatar", "receiveDamageStat", self.receiveDamageStat
        )
        sub.subscribe_method_call(
            "Avatar", "receive_planeDeath", self.receive_planeDeath
        )
        sub.subscribe_method_call(
            "Avatar",
            "onNewPlayerSpawnedInBattle",
            self.onNewPlayerSpawnedInBattle,
        )
        sub.subscribe_method_call(
            "Avatar", "onBuildingSpawned", self.onBuildingSpawned
        )
        sub.subscribe_method_call(
            "Avatar", "onBuildingsDataChanged", self.onBuildingsDataChanged
        )
        sub.subscribe_method_call(
            "Vehicle", "receiveDamagesOnShip", self.g_receiveDamagesOnShip
        )

        # BattleLogic properties
        sub.subscribe_property_change("BattleLogic", "timeLeft", self._update)
        sub.subscribe_property_change("BattleLogic", "duration", self._set_durations)
        sub.subscribe_property_change(
            "BattleLogic", "battleStage", self._set_battle_stage
        )
        if prof.battle_result_mode == "battle_logic_prop":
            sub.subscribe_property_change(
                "BattleLogic", "battleResult", self._set_battle_result
            )
        sub.subscribe_property_change("BattleLogic", "state", self._set_state)
        sub.subscribe_property_change(
            "BattleLogic", "battleType", self._set_battle_type
        )
        sub.subscribe_nested_property_change(
            "BattleLogic", "state.missions.teamsScore", self._set_score
        )

        # Vehicle properties & methods
        sub.subscribe_property_change("Vehicle", "health", self._set_health)
        sub.subscribe_property_change("Vehicle", "isAlive", self._set_is_alive)
        sub.subscribe_property_change("Vehicle", "isInvisible", self._set_is_invisible)
        sub.subscribe_property_change("Vehicle", "shipConfig", self._modernization)
        sub.subscribe_property_change(
            "Vehicle", "crewModifiersCompactParams", self._crew_skills
        )
        sub.subscribe_property_change(
            "Vehicle", "visibilityFlags", self._set_visibility_flag
        )
        sub.subscribe_property_change(
            "Vehicle", "regeneratedHealth", self._set_regenerated_health
        )
        sub.subscribe_property_change(
            "Vehicle", "regenCrewHpLimit", self._set_regen_crew_hp_limit
        )
        sub.subscribe_property_change(
            "Vehicle", "regenerationHealth", self._set_regeneration_health
        )
        sub.subscribe_property_change(
            "Vehicle", "burningFlags", self._set_burning_flags
        )
        if prof.has_max_health_prop:
            sub.subscribe_property_change("Vehicle", "maxHealth", self._set_max_health)

        # Consumable used method name depends on version
        if prof.consumable_mode == "legacy_method":
            sub.subscribe_method_call(
                "Vehicle", "consumableUsed", self._on_consumable_used
            )
        else:
            sub.subscribe_method_call(
                "Vehicle", "onConsumableUsed", self._on_consumable_used
            )

        # Ribbons
        if prof.ribbon_mode == "avatar_method":
            sub.subscribe_method_call("Avatar", "onRibbon", self.onRibbon)
        elif prof.ribbon_mode == "vehicle_method":
            sub.subscribe_method_call("Vehicle", "onRibbon", self.onRibbon)
        else:
            sub.subscribe_nested_property_change(
                "Avatar", "privateVehicleState.ribbons", self._update_ribbons
            )

        # Control points
        if prof.cap_mode == "battle_logic_state":
            sub.subscribe_nested_property_change(
                "BattleLogic", "state.controlPoints", self._set_control_points
            )
        else:
            sub.subscribe_property_change(
                "InteractiveZone", "componentsState", self._set_caps
            )
            sub.subscribe_nested_property_change(
                "InteractiveZone", "componentsState.captureLogic", self._update_caps
            )

        # Minimap, shots, torpedoes, planes, wards, smokes, chat, buildings
        sub.subscribe_method_call(
            "Avatar", "updateMinimapVisionInfo", self._update_position
        )
        sub.subscribe_method_call("Avatar", "receiveArtilleryShots", self._r_shots)
        sub.subscribe_method_call("Avatar", "receiveTorpedoes", self._receiveTorpedoes)
        sub.subscribe_method_call("Avatar", "receiveShotKills", self._set_hits)
        sub.subscribe_method_call(
            "Avatar", "receive_addMinimapSquadron", self._add_plane
        )
        sub.subscribe_method_call(
            "Avatar", "receive_updateMinimapSquadron", self._update_plane
        )
        sub.subscribe_method_call(
            "Avatar", "receive_removeMinimapSquadron", self._remove_plane
        )
        sub.subscribe_method_call("Avatar", "receive_wardAdded", self._add_ward)
        sub.subscribe_method_call("Avatar", "receive_wardRemoved", self._remove_ward)
        sub.subscribe_nested_property_change(
            "SmokeScreen", "points", self._set_smoke_points
        )
        sub.subscribe_method_call("Avatar", "onChatMessage", self._on_chat_message)
        sub.subscribe_property_change(
            "Building", "isSuppressed", self._is_suppressed
        )
        sub.subscribe_property_change("Building", "isAlive", self._is_alive)
        sub.subscribe_method_call(
            "Avatar", "receiveTorpedoDirection", self._receive_torpedo_dir
        )

        cfg = self._parse_config
        if cfg.enable_a_mechanics or cfg.enable_b_mechanics:
            sub.subscribe_property_change("Vehicle", "state", self._set_vehicle_state)

        # A1-A7 mechanics (enabled by default)
        if cfg.enable_a_mechanics:
            # A1: Submarines (depth, oil leak, battery)
            sub.subscribe_property_change(
                "Vehicle", "buoyancyCurrentState", self._set_buoyancy_state
            )
            sub.subscribe_property_change(
                "Vehicle", "oilLeakState", self._set_oil_leak_state
            )
            sub.subscribe_method_call(
                "Avatar", "receiveOilLeakPosition", self._receive_oil_leak_pos
            )
            sub.subscribe_nested_property_change(
                "Vehicle", "state.battery", self._set_vehicle_battery
            )

            # A2: ASW & sonar pings
            sub.subscribe_method_call(
                "Avatar", "receivePingerShots", self._receive_pinger_shots
            )
            if prof.has_pinger_launch_pos:
                sub.subscribe_method_call(
                    "Avatar",
                    "receivePingerLaunchPosition",
                    self._receive_pinger_launch_pos,
                )
            if prof.has_depth_charges_packs:
                sub.subscribe_method_call(
                    "Avatar", "receiveDepthChargesPacks", self._receive_depth_charges
                )

            # A3: CV squadron HP & air-dropped ordnance
            sub.subscribe_method_call(
                "Avatar", "receive_addSquadron", self._on_add_squadron
            )
            sub.subscribe_method_call(
                "Avatar", "receive_squadronHealth", self._on_squadron_health
            )
            sub.subscribe_method_call(
                "Avatar",
                "receive_squadronPlanesHealth",
                self._on_squadron_planes_health,
            )
            sub.subscribe_method_call(
                "Avatar", "receive_removeSquadron", self._on_remove_squadron
            )
            sub.subscribe_method_call(
                "Avatar", "receivePlaneProjectilePack", self._receive_plane_bombs
            )
            sub.subscribe_method_call(
                "Avatar", "receivePlaneRocketPacks", self._receive_plane_rockets
            )
            sub.subscribe_method_call(
                "Avatar", "receivePlaneSkipBombPacks", self._receive_plane_skip_bombs
            )

            # A4: Supership / specialized combat instructions
            sub.subscribe_property_change(
                "Vehicle", "isInRageMode", self._set_is_rage_mode
            )

            # A5: Owner real-time concealment & spotted list
            sub.subscribe_property_change(
                "Avatar", "visibilityDistances", self._set_visibility_distances
            )
            sub.subscribe_property_change(
                "Avatar", "spottedEntities", self._set_spotted_entities
            )

            # A6: Special mode battlefield state (weather, drops, buffs, airships, tasks)
            sub.subscribe_nested_property_change(
                "BattleLogic", "state.weather", self._on_weather_update
            )
            sub.subscribe_nested_property_change(
                "BattleLogic", "state.drop", self._on_drop_update
            )
            sub.subscribe_nested_property_change(
                "BattleLogic", "state.missions.pullTargets", self._on_pull_targets_update
            )
            sub.subscribe_nested_property_change(
                "BattleLogic",
                "state.attentionMarkers",
                self._on_attention_markers_update,
            )
            sub.subscribe_nested_property_change(
                "Vehicle", "state.buffs", self._on_vehicle_buffs_update
            )

            # A7: Consumable interrupt / pause
            sub.subscribe_method_call(
                "Vehicle", "onConsumableInterrupted", self._on_consumable_ended
            )
            if prof.has_consumable_paused:
                sub.subscribe_method_call(
                    "Vehicle", "onConsumablePaused", self._on_consumable_ended
                )

        # B1-B5 optional mechanics (version-gated, zero overhead when disabled)
        if cfg.enable_b_mechanics:
            # B1: Firing detection penalty timer (>=15.2.0)
            if prof.has_visibility_time:
                sub.subscribe_property_change(
                    "Vehicle", "visibilityTime", self._set_visibility_time
                )

            # B2: Legendary commander unique trigger
            sub.subscribe_method_call(
                "Vehicle", "uniqueTriggerActivated", self._on_unique_trigger
            )

            # B3: RPF / Priority Target / Incoming Fire Alert (OWN_CLIENT)
            sub.subscribe_method_call(
                "Avatar", "setIntuitionAngle", self._on_intuition_angle
            )
            sub.subscribe_method_call(
                "Avatar", "hideIntuitionIndicator", self._on_hide_intuition
            )
            sub.subscribe_method_call(
                "Avatar", "capturedAsAGoal", self._on_captured_as_goal
            )
            sub.subscribe_method_call(
                "Avatar", "artilleryAlert", self._on_artillery_alert
            )

            # B4: Missiles, minefields, shields
            if prof.has_missiles:
                sub.subscribe_method_call(
                    "Avatar", "receiveMissile", self._on_receive_missile
                )
                sub.subscribe_nested_property_change(
                    "Avatar", "privateVehicleState.missiles", self._on_pvs_missiles
                )
            if prof.has_minefield_add:
                sub.subscribe_method_call(
                    "Avatar", "addMinefield", self._on_add_minefield
                )
            sub.subscribe_method_call(
                "Avatar", "receiveMines", self._on_receive_mines
            )
            sub.subscribe_method_call(
                "Avatar", "killMinefield", self._on_kill_minefield
            )
            sub.subscribe_nested_property_change(
                "Vehicle", "state.shield", self._on_vehicle_shield
            )

            # B5: Acoustic torpedo state machine synchronization
            sub.subscribe_method_call(
                "Avatar", "receiveTorpedoSynchronization", self._on_torpedo_sync
            )
            sub.subscribe_method_call(
                "Avatar",
                "receiveTorpedoChasingSwitch",
                self._on_torpedo_chasing_switch,
            )
            sub.subscribe_method_call(
                "Avatar", "receiveTorpedoManeuverEnd", self._on_torpedo_maneuver_end
            )

        # B6: Detailed shell hit info (off by default, JSON/report analysis only)
        if cfg.enable_shell_info:
            sub.subscribe_method_call(
                "Avatar", "receiveShellInfo", self._on_receive_shell_info
            )

    ###########################################################################

    def _team_relation(self, team_id: int) -> int:
        if not self._owner or team_id == -1:
            return -1
        owner_team = self._owner.get("teamId")
        if owner_team is None:
            return -1
        return 0 if team_id == owner_team else 1

    def _score_relation(self, team_id: int) -> int:
        if not self._owner:
            return 0 if team_id == 0 else 1
        owner_team = self._owner.get("teamId")
        if owner_team is None:
            return 0 if team_id == 0 else 1
        return 0 if team_id == owner_team else 1

    def _update_caps(self, entity: Entity, cp_l):
        if not cp_l:
            return
        cp = entity.properties["client"]
        comp_state = cp.get("componentsState")
        if not comp_state:
            return
        ctrl = comp_state.get("controlPoint")
        if not ctrl:
            return

        team_id = cp.get("teamId", -1)
        cid = ctrl["index"]
        self._dict_control[cid] = ControlPoint(
            position=(round(entity.position.x), round(entity.position.z)),
            radius=cp.get("radius", 0),
            team_id=team_id,
            invader_team=cp_l["invaderTeam"],
            control_point_type=ctrl["type"],
            progress=cp_l["progress"],
            both_inside=cp_l["bothInside"],
            has_invaders=cp_l["hasInvaders"],
            capture_time=cp_l["captureTime"],
            capture_speed=cp_l["captureSpeed"],
            relation=self._team_relation(team_id),
            is_visible=cp_l["isVisible"],
        )

    def _set_caps(self, entity: Entity, state):
        if not state:
            return
        ctrl = state.get("controlPoint")
        cp_l = state.get("captureLogic")
        if not ctrl or not cp_l:
            return

        cp = entity.properties["client"]
        team_id = cp.get("teamId", -1)
        cid = ctrl["index"]

        self._dict_control[cid] = ControlPoint(
            position=(round(entity.position.x), round(entity.position.z)),
            radius=cp.get("radius", 0),
            team_id=team_id,
            invader_team=cp_l["invaderTeam"],
            control_point_type=ctrl["type"],
            progress=cp_l["progress"],
            both_inside=cp_l["bothInside"],
            has_invaders=cp_l["hasInvaders"],
            capture_time=cp_l["captureTime"],
            capture_speed=cp_l["captureSpeed"],
            relation=self._team_relation(team_id),
            is_visible=cp_l["isVisible"],
        )

    def _set_control_points(self, ent, cp):
        if not cp or "position" not in cp:
            return
        team_id = cp.get("teamId", -1)
        relation = self._team_relation(team_id)
        cid = hash(tuple(cp["position"])) & 1000000000
        existing = self._dict_control.get(cid)
        if existing is not None:
            self._dict_control[cid] = existing._replace(
                position=tuple(map(round, cp["position"])),
                radius=cp["radius"],
                team_id=team_id,
                invader_team=cp["invaderTeam"],
                control_point_type=cp["controlPointType"],
                progress=round(cp["progress"], 1),
                both_inside=bool(cp["bothInside"]),
                has_invaders=bool(cp["hasInvaders"]),
                capture_time=cp["captureTime"],
                capture_speed=cp["captureSpeed"],
                relation=relation,
                is_visible=bool(cp["isVisible"]),
            )
        else:
            self._dict_control[cid] = ControlPoint(
                position=tuple(map(round, cp["position"])),
                radius=cp["radius"],
                team_id=team_id,
                invader_team=cp["invaderTeam"],
                control_point_type=cp["controlPointType"],
                progress=round(cp["progress"], 1),
                both_inside=bool(cp["bothInside"]),
                has_invaders=bool(cp["hasInvaders"]),
                capture_time=cp["captureTime"],
                capture_speed=cp["captureSpeed"],
                relation=relation,
                is_visible=bool(cp["isVisible"]),
            )

    def _set_max_health(self, entity: Entity, max_health):
        pid = self._vehicle_to_id.get(entity.id)
        if pid is None or pid not in self._dict_info:
            return
        self._dict_info[pid] = self._dict_info[pid]._replace(max_health=max_health)

    def _receive_torpedo_dir(
        self,
        entity: Entity,
        vehicle_id: int,
        shot_id: int,
        pos: tuple,
        t_yaw,
        t_depth,
        speed_coef,
        cur_yaw_speed,
        cur_pitch_speed,
        can_reach_depth,
    ):
        x, y = round(pos[0]), round(pos[2])
        packed_id = _pack_shot_id(vehicle_id, shot_id)
        self._acc_acoustic_torpedoes[packed_id] = AcousticTorpedo(
            vehicle_id,
            packed_id,
            x,
            y,
            t_yaw,
            cur_yaw_speed,
        )

    def _default_building(self, building_info: BuildingInfo) -> Building:
        return Building(
            is_alive=building_info.is_alive,
            is_suppressed=building_info.is_suppressed,
            is_visible=False,
            x=-2500,
            y=-2500,
            yaw=-180,
        )

    def _building_relation(self, team_id: int) -> int:
        return self._team_relation(team_id)

    def _register_building_entity(self, entity: Entity):
        building_id = entity.id
        props = entity.properties["client"]
        params_id = props.get("paramsId", 0)
        team_id = props.get("teamId", -1)

        building_info = BuildingInfo(
            id=building_id,
            is_alive=bool(props.get("isAlive", True)),
            is_hidden=False,
            is_suppressed=bool(props.get("isSuppressed", False)),
            name=f"Building {building_id}",
            params_id=params_id,
            team_id=team_id,
            unique_id=building_id,
            relation=self._building_relation(team_id),
            ship_params_id=params_id,
        )

        self._dict_building_info.setdefault(building_id, building_info)

        building = self._dict_building.get(
            building_id, self._default_building(building_info)
        )
        pending_updates = self._pending_building_updates.pop(building_id, None)
        if pending_updates:
            building = building._replace(**pending_updates)

        self._dict_building[building_id] = building

    def _refresh_building_relations(self):
        if not self._owner:
            return
        for building_id, building_info in self._dict_building_info.items():
            new_rel = self._building_relation(building_info.team_id)
            if building_info.relation != new_rel:
                self._dict_building_info[building_id] = building_info._replace(
                    relation=new_rel
                )

    def _refresh_control_relations(self):
        if not self._owner:
            return
        for cid, ctrl in self._dict_control.items():
            new_rel = self._team_relation(ctrl.team_id)
            if ctrl.relation != new_rel:
                self._dict_control[cid] = ctrl._replace(relation=new_rel)

    def _get_or_create_building(self, building_id: int, source: str):
        building = self._dict_building.get(building_id)
        if building is not None:
            return building

        building_info = self._dict_building_info.get(building_id)
        if building_info is None:
            return None

        building = self._default_building(building_info)
        pending_updates = self._pending_building_updates.pop(building_id, None)
        if pending_updates:
            building = building._replace(**pending_updates)

        self._dict_building[building_id] = building
        return building

    def _update_building(self, building_id: int, source: str, **updates):
        building = self._get_or_create_building(building_id, source)
        if building is None:
            self._pending_building_updates.setdefault(building_id, {}).update(updates)
            return False

        self._dict_building[building_id] = building._replace(**updates)
        return True

    def _sync_building_from_dict(
        self, building_id: int, record: dict, delta: dict | None = None
    ):
        existing_info = self._dict_building_info.get(building_id)
        team_id = record.get(
            "teamId", existing_info.team_id if existing_info is not None else -1
        )
        params_id = record.get(
            "paramsId", existing_info.params_id if existing_info is not None else 0
        )
        raw_name = record.get("name")
        if raw_name is not None:
            name = _decode_name(raw_name)
        elif existing_info is not None:
            name = existing_info.name
        else:
            name = f"Building {building_id}"

        bi = BuildingInfo(
            id=building_id,
            is_alive=bool(
                record.get(
                    "isAlive",
                    existing_info.is_alive if existing_info is not None else True,
                )
            ),
            is_hidden=bool(
                record.get(
                    "isHidden",
                    existing_info.is_hidden if existing_info is not None else False,
                )
            ),
            is_suppressed=bool(
                record.get(
                    "isSuppressed",
                    existing_info.is_suppressed if existing_info is not None else False,
                )
            ),
            name=name,
            params_id=params_id,
            team_id=team_id,
            unique_id=record.get(
                "uniqueId",
                existing_info.unique_id if existing_info is not None else building_id,
            ),
            relation=self._building_relation(team_id),
            ship_params_id=params_id,
        )
        self._dict_building_info[building_id] = bi

        building = self._dict_building.get(building_id)
        if building is None:
            building = self._default_building(bi)
            pending_updates = self._pending_building_updates.pop(building_id, None)
            if pending_updates:
                building = building._replace(**pending_updates)
        elif delta:
            updates = {}
            if "isAlive" in delta:
                updates["is_alive"] = bool(delta["isAlive"])
            if "isSuppressed" in delta:
                updates["is_suppressed"] = bool(delta["isSuppressed"])
            if updates:
                building = building._replace(**updates)

        self._dict_building[building_id] = building

    def onBuildingSpawned(self, avatar: Entity, packedData: bytes):
        deltas = self._players.create_or_update_players(
            restricted_loads(packedData, encoding="latin1"),
            PlayerType.BUILDING,
        )
        players_map = self._players.get_info()
        for delta in deltas:
            bid = delta["id"]
            self._sync_building_from_dict(bid, players_map[bid], delta=delta)

    def onBuildingsDataChanged(self, avatar: Entity, blob: bytes):
        deltas = self._players.create_or_update_players(
            restricted_loads(blob, encoding="latin1"),
            PlayerType.BUILDING,
        )
        players_map = self._players.get_info()
        for delta in deltas:
            bid = delta["id"]
            self._sync_building_from_dict(bid, players_map[bid], delta=delta)

    def _is_suppressed(self, entity: Entity, val):
        self._update_building(entity.id, "_is_suppressed", is_suppressed=bool(val))

    def _is_alive(self, entity: Entity, val):
        self._update_building(entity.id, "_is_alive", is_alive=bool(val))

    def _on_chat_message(self, entity: Entity, player_id, namespace, message, unk):
        if player_id in (0, -1):
            return

        self._acc_message.append(
            Message(player_id=player_id, namespace=namespace, message=message)
        )

    def set_packet_time(self, t: float):
        self._packet_time = t

    def _set_burning_flags(self, entity, flags):
        vehicle = self._dict_vehicle.get(entity.id)
        if vehicle is None:
            return
        self._dict_vehicle[entity.id] = vehicle._replace(burn_flags=flags)

    def _set_regenerated_health(self, entity, health):
        vehicle = self._dict_vehicle.get(entity.id)
        if vehicle is None:
            return
        self._dict_vehicle[entity.id] = vehicle._replace(regenerated_health=health)

    def _set_regen_crew_hp_limit(self, entity, health):
        vehicle = self._dict_vehicle.get(entity.id)
        if vehicle is None:
            return
        self._dict_vehicle[entity.id] = vehicle._replace(regen_crew_hp_limit=health)

    def _set_regeneration_health(self, entity, health):
        vehicle = self._dict_vehicle.get(entity.id)
        if vehicle is None:
            return
        self._dict_vehicle[entity.id] = vehicle._replace(regeneration_health=health)

    def _set_score(self, entity, score):
        if not isinstance(score, dict) or "teamId" not in score or "score" not in score:
            return
        relation = self._score_relation(score["teamId"])
        existing = self._dict_score.get(relation)
        if existing is not None:
            self._dict_score[relation] = existing._replace(score=score["score"])
        else:
            self._dict_score[relation] = Score(relation, score["score"])

    def _set_battle_type(self, entity, battle_type):
        self._battle_type = battle_type

    def _set_state(self, entity, state):
        if not state:
            return
        missions = state.get("missions")
        if missions:
            if "teamWinScore" in missions:
                self._win_score = missions["teamWinScore"]
            for team_score in missions.get("teamsScore") or ():
                relation = self._score_relation(team_score["teamId"])
                self._dict_score[relation] = Score(relation, team_score["score"])

        if self._profile.cap_mode == "battle_logic_state":
            for cp in state.get("controlPoints") or ():
                team_id = cp.get("teamId", -1)
                relation = self._team_relation(team_id)
                cid = hash(tuple(cp["position"])) & 1000000000
                self._dict_control[cid] = ControlPoint(
                    position=tuple(map(round, cp["position"])),
                    radius=cp["radius"],
                    team_id=team_id,
                    invader_team=cp["invaderTeam"],
                    control_point_type=cp["controlPointType"],
                    progress=cp["progress"],
                    both_inside=bool(cp["bothInside"]),
                    has_invaders=bool(cp["hasInvaders"]),
                    capture_time=cp["captureTime"],
                    capture_speed=cp["captureSpeed"],
                    relation=relation,
                    is_visible=cp["isVisible"],
                )

        if self._parse_config.enable_a_mechanics:
            if "weather" in state:
                self._sync_weather(state.get("weather"))
            if state.get("drop"):
                self._drops_dirty = True
            if missions and missions.get("pullTargets"):
                self._capture_airship_paths(missions["pullTargets"])
                self._airships_dirty = True
            if state.get("attentionMarkers"):
                self._sync_attention_markers(state["attentionMarkers"])

    def _add_ward(self, entity, *args, **kwargs):
        if kwargs:
            plane_id = kwargs["squadronId"]
            position = kwargs["position"]
            radius = kwargs.get("radius") or 60
            owner_id = kwargs["ownerId"]
            team_id = kwargs.get("teamId", -1)
        elif len(args) >= 6:
            plane_id, position, radius, _duration, team_id, owner_id = args[:6]
            radius = radius if radius else 60
        else:
            return

        pid = self._vehicle_to_id.get(owner_id)
        if pid is not None and pid in self._dict_info:
            relation = self._dict_info[pid].relation
        else:
            relation = self._team_relation(team_id)

        self._dict_ward[plane_id] = Ward(
            plane_id=plane_id,
            position=(round(position[0]), round(position[2])),
            radius=radius,
            relation=relation,
            vehicle_id=owner_id,
        )

    def _remove_ward(self, entity, plane_id):
        self._dict_ward.pop(plane_id, None)

    @staticmethod
    def _time_to_win(reward, period, score_left):
        if not reward:
            return -1
        return period * score_left / reward

    def _times_to_win(self):
        if not self._time_left:
            return None

        battle_logic = self.battle_logic
        if battle_logic is None:
            return None

        if 0 not in self._dict_score or 1 not in self._dict_score:
            return None

        try:
            mission = battle_logic.properties["client"]["state"]["missions"]["hold"][0]
            reward, period = mission["reward"], mission["period"]
        except (TypeError, IndexError, KeyError, StopIteration):
            return None

        ally_tick, enemy_tick = 0, 0
        if self._profile.cap_mode == "battle_logic_state":
            owner_team = self._owner.get("teamId") if self._owner else None
            for cap in self._getCapturePointsInfo():
                if (
                    cap.get("isEnabled")
                    and not cap.get("bothInside")
                    and cap.get("teamId", -1) != -1
                ):
                    if owner_team is not None and cap["teamId"] == owner_team:
                        ally_tick += reward
                    else:
                        enemy_tick += reward
        else:
            for cap in self._dict_control.values():
                if not cap.both_inside and cap.team_id != -1:
                    if cap.relation == 0:
                        ally_tick += reward
                    else:
                        enemy_tick += reward

        ally_ttw = self._time_to_win(
            ally_tick, period, self._win_score - self._dict_score[0].score
        )
        enemy_ttw = self._time_to_win(
            enemy_tick, period, self._win_score - self._dict_score[1].score
        )
        return ally_ttw, enemy_ttw

    def _get_damage_maps_snapshot(self) -> dict[str, dict[int, tuple]]:
        if self._damage_maps_dirty:
            self._damage_maps_snapshot = {
                name: dict(entries) for name, entries in self._damage_maps.items()
            }
            self._damage_maps_dirty = False
        return self._damage_maps_snapshot

    def _get_ribbons_snapshot(self) -> dict[int, dict[int, int]]:
        if self._ribbons_dirty:
            self._ribbons_snapshot = {
                k: dict(v) for k, v in self._ribbons.items()
            }
            self._ribbons_dirty = False
        return self._ribbons_snapshot

    def _get_achievements_snapshot(self) -> dict[int, dict[int, int]]:
        if self._achievements_dirty:
            self._achievements_snapshot = {
                k: dict(v) for k, v in self._achievements.items()
            }
            self._achievements_dirty = False
        return self._achievements_snapshot

    def _get_squadron_hp_snapshot(self) -> dict[int, tuple[float, int]] | None:
        if not self._squadron_hp:
            self._squadron_hp_snapshot = None
            self._squadron_hp_dirty = False
            return None
        if self._squadron_hp_dirty:
            self._squadron_hp_snapshot = dict(self._squadron_hp)
            self._squadron_hp_dirty = False
        return self._squadron_hp_snapshot

    def _get_minefields_snapshot(self) -> dict[int, Minefield] | None:
        if not self._dict_minefields:
            self._minefields_snapshot = None
            self._minefields_dirty = False
            return None
        if self._minefields_dirty:
            self._minefields_snapshot = dict(self._dict_minefields)
            self._minefields_dirty = False
        return self._minefields_snapshot

    def _get_drops_snapshot(self) -> tuple[DropZone, ...]:
        if not self._drops_dirty:
            return self._drops_snapshot
        self._drops_dirty = False
        bl = self.battle_logic
        if bl is None:
            self._drops_snapshot = ()
            return ()
        state = bl.properties["client"].get("state")
        drop_obj = state.get("drop") if isinstance(state, dict) else None
        raw_drops = drop_obj.get("data") if isinstance(drop_obj, dict) else drop_obj
        if not raw_drops:
            self._drops_snapshot = ()
            return ()
        out = []
        for item in raw_drops:
            if not isinstance(item, dict):
                continue
            zone_id = int(item.get("zoneId", 0) or 0)
            x, y, radius = 0.0, 0.0, 0.0
            zone_ent = self._entities.get(zone_id)
            if zone_ent is not None:
                pos = zone_ent.volatiles.get("position")
                if pos is not None:
                    if hasattr(pos, "x"):
                        x = float(pos.x)
                        y = float(pos.z)
                    else:
                        x = float(pos[0])
                        y = float(pos[2] if len(pos) > 2 else pos[1])
                radius = float(zone_ent.properties["client"].get("radius", 0.0) or 0.0)
            out.append(
                DropZone(
                    drop_id=int(item.get("id", 0) or 0),
                    params_id=int(item.get("paramsId", 0) or 0),
                    zone_id=zone_id,
                    x=round(x, 2),
                    y=round(y, 2),
                    radius=round(radius, 2),
                    start_time=int(item.get("startTime", 0) or 0),
                    is_contested=bool(item.get("isContested", 0)),
                    visual_id=int(item.get("visualId", 0) or 0),
                )
            )
        self._drops_snapshot = tuple(out)
        return self._drops_snapshot

    def _get_airships_snapshot(self) -> tuple[PullTarget, ...]:
        if not self._airships_dirty:
            return self._airships_snapshot
        self._airships_dirty = False
        bl = self.battle_logic
        if bl is None:
            self._airships_snapshot = ()
            return ()
        state = bl.properties["client"].get("state")
        missions = state.get("missions") if isinstance(state, dict) else None
        pull_targets = missions.get("pullTargets") if isinstance(missions, dict) else None
        if not pull_targets:
            self._airships_snapshot = ()
            return ()
        out = []
        for idx, pt in enumerate(pull_targets):
            if not isinstance(pt, dict):
                continue
            defenders_team = int(pt.get("defendersTeamId", -1))
            path_len = float(pt.get("pathLength", 0.0) or 0.0)
            t_states = pt.get("targetStates") or ()
            for ts in t_states:
                if not isinstance(ts, dict):
                    continue
                out.append(
                    PullTarget(
                        target_id=int(ts.get("targetId", idx) or idx),
                        progress=float(ts.get("progress", 0.0) or 0.0),
                        state=int(ts.get("state", 0) or 0),
                        allies_in_zone=int(ts.get("alliesInZone", 0) or 0),
                        enemies_in_zone=int(ts.get("enemiesInZone", 0) or 0),
                        speed=float(ts.get("speed", 0.0) or 0.0),
                        defenders_team_id=defenders_team,
                        path_length=path_len,
                    )
                )
        self._airships_snapshot = tuple(out)
        return self._airships_snapshot

    def _get_owner_tactical_snapshot(self, last_frame: bool) -> OwnerTactical | None:
        if not self._has_owner_tactical:
            return None
        alerts = tuple(self._acc_artillery_alerts)
        if not last_frame and self._acc_artillery_alerts:
            self._acc_artillery_alerts = []
        if alerts:
            # Transient alert for this second; next second rebuilds cleanly without it.
            self._owner_tactical_dirty = True
            return OwnerTactical(
                spotted_ids=self._spotted_ids,
                vis_ship=self._vis_ship,
                vis_plane=self._vis_plane,
                vis_smoke=self._vis_smoke,
                rpf_sector=self._rpf_sector,
                priority_target_cnt=self._priority_target_cnt,
                artillery_alert_from=alerts,
                missile_tubes_ready=self._missile_tubes_ready,
            )
        if self._owner_tactical_dirty or self._owner_tactical_snapshot is None:
            self._owner_tactical_snapshot = OwnerTactical(
                spotted_ids=self._spotted_ids,
                vis_ship=self._vis_ship,
                vis_plane=self._vis_plane,
                vis_smoke=self._vis_smoke,
                rpf_sector=self._rpf_sector,
                priority_target_cnt=self._priority_target_cnt,
                artillery_alert_from=(),
                missile_tubes_ready=self._missile_tubes_ready,
            )
            self._owner_tactical_dirty = False
        return self._owner_tactical_snapshot

    def _build_event_snapshot(self, last_frame: bool = False) -> Events:
        evt_control = (
            dict(self._dict_control)
            if self._profile.cap_mode == "battle_logic_state"
            else dict(sorted(self._dict_control.items()))
        )
        if last_frame:
            evt_shot = list(self._acc_shots)
            evt_torpedo = dict(self._acc_torpedoes)
            evt_hits = list(self._acc_hits)
            evt_consumable = {k: list(v) for k, v in self._acc_consumables.items()}
            evt_frag = list(self._acc_frags)
            evt_chat = list(self._acc_message)
            evt_acoustic_torpedo = dict(self._acc_acoustic_torpedoes)
            evt_sonar_pings = tuple(self._acc_sonar_pings)
            evt_oil_leaks = tuple(self._acc_oil_leaks)
            evt_air_drops = tuple(self._acc_air_drops)
            evt_missiles = tuple(self._acc_missiles)
            evt_unique_triggers = tuple(self._acc_unique_triggers)
            evt_consumable_ends = tuple(self._acc_consumable_ends)
        else:
            evt_shot = self._acc_shots
            evt_torpedo = self._acc_torpedoes
            evt_hits = self._acc_hits
            evt_consumable = self._acc_consumables
            evt_frag = self._acc_frags
            evt_chat = self._acc_message
            evt_acoustic_torpedo = self._acc_acoustic_torpedoes
            evt_sonar_pings = tuple(self._acc_sonar_pings) if self._acc_sonar_pings else ()
            evt_oil_leaks = tuple(self._acc_oil_leaks) if self._acc_oil_leaks else ()
            evt_air_drops = tuple(self._acc_air_drops) if self._acc_air_drops else ()
            evt_missiles = tuple(self._acc_missiles) if self._acc_missiles else ()
            evt_unique_triggers = (
                tuple(self._acc_unique_triggers) if self._acc_unique_triggers else ()
            )
            evt_consumable_ends = (
                tuple(self._acc_consumable_ends) if self._acc_consumable_ends else ()
            )

            self._acc_shots = []
            self._acc_torpedoes = {}
            self._acc_hits = []
            self._acc_consumables = {}
            self._acc_frags = []
            self._acc_message = []
            self._acc_acoustic_torpedoes = {}
            if self._acc_sonar_pings:
                self._acc_sonar_pings = []
            if self._acc_oil_leaks:
                self._acc_oil_leaks = []
            if self._acc_air_drops:
                self._acc_air_drops = []
            if self._acc_missiles:
                self._acc_missiles = []
            if self._acc_unique_triggers:
                self._acc_unique_triggers = []
            if self._acc_consumable_ends:
                self._acc_consumable_ends = []

        return Events(
            time_left=self._time_left,
            evt_vehicle=dict(self._dict_vehicle),
            evt_building=dict(self._dict_building),
            evt_smoke=dict(self._dict_smoke),
            evt_shot=evt_shot,
            evt_torpedo=evt_torpedo,
            evt_hits=evt_hits,
            evt_consumable=evt_consumable,
            evt_plane=dict(self._dict_plane),
            evt_ward=dict(self._dict_ward),
            evt_control=evt_control,
            evt_score=dict(self._dict_score),
            evt_damage_maps=self._get_damage_maps_snapshot(),
            evt_frag=evt_frag,
            evt_ribbon=self._get_ribbons_snapshot(),
            evt_times_to_win=self._times_to_win(),
            evt_achievement=self._get_achievements_snapshot(),
            evt_chat=evt_chat,
            evt_acoustic_torpedo=evt_acoustic_torpedo,
            last_frame=last_frame,
            evt_squadron_hp=self._get_squadron_hp_snapshot(),
            evt_sonar_pings=evt_sonar_pings,
            evt_oil_leaks=evt_oil_leaks,
            evt_air_drops=evt_air_drops,
            evt_missiles=evt_missiles,
            evt_minefields=self._get_minefields_snapshot(),
            evt_weather=self._weather_snapshot,
            evt_drops=self._get_drops_snapshot(),
            evt_airships=self._get_airships_snapshot(),
            evt_owner_tactical=self._get_owner_tactical_snapshot(last_frame),
            evt_unique_triggers=evt_unique_triggers,
            evt_consumable_ends=evt_consumable_ends,
        )

    def _update(self, entity, time_left):
        self._time_left = time_left

        if self._battle_stage != 0:
            return

        duration = self._durations[-1] if self._durations else 0
        battle_time = duration - self._time_left
        self._dict_events[battle_time] = self._build_event_snapshot(last_frame=False)

    def _add_plane(self, entity: Entity, plane_id: int, team_id, params_id, pos, unk):
        owner_id, index, purpose, departures = unpack_plane_id(plane_id)

        pid = self._vehicle_to_id.get(owner_id)
        if pid is not None and pid in self._dict_info:
            relation = self._dict_info[pid].relation
        else:
            relation = self._team_relation(team_id)

        self._dict_plane[plane_id] = Plane(
            plane_id=plane_id,
            owner_id=owner_id,
            params_id=params_id,
            index=index,
            purpose=purpose,
            departures=departures,
            relation=relation,
            position=(round(pos[0]), round(pos[1])),
        )

    def _update_plane(self, entity: Entity, plane_id: int, pos):
        plane = self._dict_plane.get(plane_id)
        if plane is None:
            return
        self._dict_plane[plane_id] = plane._replace(
            position=(round(pos[0]), round(pos[1]))
        )

    def _remove_plane(self, entity: Entity, plane_id: int):
        self._dict_plane.pop(plane_id, None)
        if plane_id in self._squadron_hp:
            del self._squadron_hp[plane_id]
            self._squadron_hp_dirty = True

    def _on_consumable_used(self, entity: Entity, *args, **kwargs):
        consumable_type = kwargs.get("consumableType")
        work_time_left = kwargs.get("workTimeLeft")

        if consumable_type is None and "consumableUsageParams" in kwargs:
            usage_params = kwargs["consumableUsageParams"]
            if isinstance(usage_params, bytes | bytearray):
                if len(usage_params) >= 2:
                    # Wire format (>=15.2.0): [tag, consumable_id, ...]
                    # tag=0x01 for self consumables, tag=0x03 for targeted support consumables.
                    consumable_type = usage_params[1]
                elif len(usage_params) == 1:
                    consumable_type = usage_params[0]
                else:
                    consumable_type = 0
            else:
                consumable_type = 0
        elif consumable_type is None and len(args) >= 2:
            consumable_type, work_time_left = args[0], args[1]
        elif consumable_type is None:
            consumable_type = 0

        if work_time_left is None:
            work_time_left = args[1] if len(args) >= 2 else 0

        consumables = self._acc_consumables.setdefault(entity.id, [])
        consumables.append(
            Consumable(
                ship_id=entity.id,
                consumable_id=consumable_type,
                duration=work_time_left,
            )
        )

    def _set_visibility_flag(self, entity: Entity, flag: int):
        vehicle = self._dict_vehicle.get(entity.id)
        if vehicle is None:
            return
        self._dict_vehicle[entity.id] = vehicle._replace(visibility_flag=flag)

    def _set_hits(self, entity: Entity, data):
        for item in data:
            owner_id = item["ownerID"]
            for kill in item["kills"]:
                self._acc_hits.append(_pack_shot_id(owner_id, kill["shotID"]))

    def _receiveTorpedoes(self, entity: Entity, shots):
        for shot in shots:
            owner_id = shot["ownerID"]
            params_id = shot["paramsID"]
            for torpedo in shot["torpedoes"]:
                pos = torpedo["pos"]
                direction = torpedo["dir"]
                x, y = round(pos[0]), round(pos[2])
                a, b = direction[0], direction[2]
                yaw = math.atan2(a, b)
                speed_bw = math.hypot(a, b)
                packed_id = _pack_shot_id(owner_id, torpedo["shotID"])
                self._acc_torpedoes[packed_id] = Torpedo(
                    params_id=params_id,
                    owner_id=owner_id,
                    origin=(x, y),
                    shot_id=packed_id,
                    yaw=yaw,
                    speed_bw=speed_bw,
                )

    def _crew_skills(self, entity: Entity, params):
        pid = self._vehicle_to_id.get(entity.id)
        if pid is None or pid not in self._dict_info or not isinstance(params, dict):
            return

        learned = params.get("learnedSkills")
        crew_params_id = int(params.get("paramsId", 0) or 0)
        updates = {"crew_params_id": crew_params_id}
        if learned is not None:
            n_fields = len(Skills._fields)
            skill_cols = tuple(tuple(col) for col in learned[:n_fields])
            updates["skills"] = Skills(*skill_cols)

        self._dict_info[pid] = self._dict_info[pid]._replace(**updates)

    def _parse_ship_config(self, config: bytes) -> dict | None:
        if not config:
            return None
        if isinstance(config, str):
            config = config.encode("latin1")
        if len(config) < 16:
            return None

        prof = self._profile
        with BytesIO(config) as bio:
            _unknown_1, _ship_params_id, _unknown_2, d = _U32x4_STRUCT.unpack(
                bio.read(16)
            )
            units = struct.unpack(f"<{d}L", bio.read(4 * d))
            max_units = len(Units._fields)
            u = Units(*units[:max_units])
            extra_units = tuple(units[max_units:])
            hull_unit = units[0] if units else None

            if prof.ship_cfg_ext:
                bio.read(4)  # >= 13.2.0 (applied external config)

            (e,) = _U32_STRUCT.unpack(bio.read(4))  # modernization slot len
            if prof.ship_cfg_nested_mod:
                modern_list = []
                for _ in range(e):
                    mod_id, avail_len = _U32x2_STRUCT.unpack(bio.read(8))
                    if avail_len:
                        bio.read(4 * avail_len)
                    modern_list.append(mod_id)
                modern = tuple(modern_list)
            else:
                modern = struct.unpack(f"<{e}L", bio.read(4 * e))

            (f,) = _U32_STRUCT.unpack(bio.read(4))
            signals = struct.unpack(f"<{f}L", bio.read(4 * f))

            _supply_state, h = _U32x2_STRUCT.unpack(bio.read(8))
            if h:
                bio.read(8 * h)  # camo + camo_scheme pairs

            if prof.ship_cfg_post_camo:
                bio.read(4)  # >= 15.9.0 extra uint32 after camo loop

            (i,) = _U32_STRUCT.unpack(bio.read(4))
            abilities = struct.unpack(f"<{i}L", bio.read(4 * i))

        return {
            "abilities": abilities,
            "hull": hull_unit,
            "modernization": modern,
            "units": u,
            "signals": signals,
            "extra_units": extra_units,
        }

    def _modernization(self, entity: Entity, config: bytes):
        parsed = self._parse_ship_config(config)
        if not parsed:
            return

        pid = self._vehicle_to_id.get(entity.id)
        if pid is not None and pid in self._dict_info:
            self._dict_info[pid] = self._dict_info[pid]._replace(**parsed)

    def _r_shots(self, entity: Entity, shots: list):
        for shot in shots:
            owner_id = shot["ownerID"]
            params_id = shot["paramsID"]
            for projectile in shot["shots"]:
                t_time = round(projectile["serverTimeLeft"] / 2.75)
                pos = projectile["pos"]
                tar_pos = projectile["tarPos"]
                self._acc_shots.append(
                    Shot(
                        owner_id,
                        params_id,
                        (round(pos[0]), round(pos[2])),
                        (round(tar_pos[0]), round(tar_pos[2])),
                        _pack_shot_id(owner_id, projectile["shotID"]),
                        t_time,
                    )
                )

    def _set_durations(self, entity, duration):
        self._durations.append(duration)

    def _set_battle_stage(self, entity, battle_stage):
        self._battle_stage = battle_stage

    def _set_health(self, entity: Entity, health):
        vehicle = self._dict_vehicle.get(entity.id)
        if vehicle is None:
            return
        self._dict_vehicle[entity.id] = vehicle._replace(health=health)

    def _set_is_alive(self, entity: Entity, is_alive):
        vehicle = self._dict_vehicle.get(entity.id)
        if vehicle is None:
            return
        self._dict_vehicle[entity.id] = vehicle._replace(is_alive=bool(is_alive))

    def _set_is_invisible(self, entity: Entity, is_invisible):
        vehicle = self._dict_vehicle.get(entity.id)
        if vehicle is None:
            return
        self._dict_vehicle[entity.id] = vehicle._replace(
            not_in_range=bool(is_invisible)
        )

    def _update_position(
        self, entity: Entity, ships_minimap_diff, buildings_minimap_diff
    ):
        for e in buildings_minimap_diff:
            vehicle_id = e["vehicleID"]
            x, y, yaw = unpack_values(e["packedData"], _MINIMAP_PACK_PATTERN)
            x, y, yaw = round(x), round(y), round(math.degrees(yaw))
            is_visible = x != -2500 or y != -2500

            if is_visible:
                self._update_building(
                    vehicle_id,
                    "_update_position",
                    x=x,
                    y=y,
                    yaw=yaw,
                    is_visible=is_visible,
                )
            else:
                self._update_building(
                    vehicle_id,
                    "_update_position",
                    is_visible=is_visible,
                )

        for e in ships_minimap_diff:
            vehicle_id = e["vehicleID"]
            x, y, yaw = unpack_values(e["packedData"], _MINIMAP_PACK_PATTERN)
            x, y, yaw = round(x), round(y), round(math.degrees(yaw))

            is_visible = x != -2500 or y != -2500
            vehicle = self._dict_vehicle.get(vehicle_id)
            if vehicle is None:
                _LOGGER.debug(
                    "Missing ship vehicle_id: %s in _update_position", vehicle_id
                )
                continue

            if is_visible:
                self._dict_vehicle[vehicle_id] = vehicle._replace(
                    x=x, y=y, yaw=yaw, is_visible=is_visible
                )
            else:
                self._dict_vehicle[vehicle_id] = vehicle._replace(
                    is_visible=is_visible
                )

    def _extract_smoke_points(self, points) -> list:
        if self._profile.v13_2_formats:
            return [(p[0], p[2]) for p in points]
        return list(points)

    def _set_smoke_points(self, entity: Entity, points):
        smoke = self._dict_smoke.get(entity.id)
        if smoke is None:
            return
        self._dict_smoke[entity.id] = smoke._replace(
            points=self._extract_smoke_points(points)
        )

    def _create_player_vehicle_data(self):
        if not self._owner:
            for player in self._players.get_info().values():
                if player.get("avatarId") == self._player_id:
                    self._owner = player
                    break

        if not self._owner:
            return

        owner_team = self._owner.get("teamId")
        owner_avatar_id = self._owner.get("avatarId")

        for player in self._players.get_info().values():
            ptype = player.get("playerType")
            if ptype == PlayerType.OBSERVER:
                continue

            team_id = player.get("teamId", -1)
            is_ally = owner_team == team_id

            if "avatarId" in player:
                is_owner = owner_avatar_id == player["avatarId"]
            else:
                is_owner = owner_avatar_id == player.get("id")

            if is_ally and not is_owner:
                relation = 0
            elif not is_ally and not is_owner:
                relation = 1
            else:
                relation = -1

            if ptype in (PlayerType.PLAYER, PlayerType.BOT):
                ship_id = player.get("shipId")
                if ship_id is None:
                    continue

                pid = player["id"]
                if pid not in self._dict_info:
                    cfg = None
                    raw_cfg = player.get("shipConfigDump")
                    if raw_cfg:
                        try:
                            cfg = self._parse_ship_config(raw_cfg)
                        except struct.error:
                            cfg = None
                    pi = PlayerInfo(
                        id=pid,
                        account_db_id=player.get("accountDBID", 0),
                        clan_color=player.get("clanColor", 0),
                        clan_id=player.get("clanID", 0),
                        clan_tag=player.get("clanTag", ""),
                        max_health=player.get("maxHealth", 0),
                        name=_decode_name(player.get("name", "")),
                        realm=player.get("realm", ""),
                        ship_id=ship_id,
                        team_id=team_id,
                        is_bot=bool(player.get("isBot", ptype == PlayerType.BOT)),
                        ship_params_id=player.get("shipParamsId", 0),
                        relation=relation,
                        hull=cfg["hull"] if cfg else None,
                        abilities=cfg["abilities"] if cfg else (),
                        modernization=cfg["modernization"] if cfg else (),
                        skills=Skills(),
                        units=cfg["units"] if cfg else Units(),
                        signals=cfg["signals"] if cfg else (),
                        extra_units=cfg["extra_units"] if cfg else (),
                        ship_components=player.get("shipComponents", {}),
                    )
                    self._dict_info[pid] = pi

                self._vehicle_to_id.setdefault(ship_id, pid)

                if ship_id not in self._dict_vehicle:
                    self._dict_vehicle[ship_id] = Vehicle(
                        player_id=pid,
                        vehicle_id=ship_id,
                        health=player.get("maxHealth", 0),
                        is_alive=True,
                        x=-2500,
                        y=-2500,
                        yaw=-180,
                        relation=relation,
                        is_visible=False,
                        not_in_range=False,
                        visibility_flag=0,
                        burn_flags=0,
                        consumables_state={},
                    )

            elif ptype == PlayerType.BUILDING:
                self._sync_building_from_dict(player["id"], player)

        self._refresh_building_relations()
        self._refresh_control_relations()

    ###########################################################################

    def onSetConsumable(self, vehicle, blob):
        vehicle_state = self._dict_vehicle.get(vehicle.id)
        if vehicle_state is None:
            return
        loaded = restricted_loads(blob, encoding="latin1")
        entries = (
            loaded.get("consumablesDict", ())
            if isinstance(loaded, dict)
            else loaded
        )
        consumables = {cid: state for cid, state in entries}
        self._dict_vehicle[vehicle.id] = vehicle_state._replace(
            consumables_state=consumables
        )

    @property
    def entities(self):
        return self._entities

    @property
    def battle_logic(self):
        if self._battle_logic is not None:
            return self._battle_logic
        for e in self._entities.values():
            if e.get_name() == "BattleLogic":
                self._battle_logic = e
                return e
        return None

    def create_entity(self, entity: Entity):
        self._entities[entity.id] = entity
        ent_name = entity.get_name()

        if ent_name == "BattleLogic":
            self._battle_logic = entity
        elif ent_name == "Building":
            self._register_building_entity(entity)
        elif ent_name == "Avatar":
            props = entity.properties["client"]
            if self._parse_config.enable_a_mechanics:
                if "visibilityDistances" in props:
                    self._set_visibility_distances(entity, props["visibilityDistances"])
                if "spottedEntities" in props:
                    self._set_spotted_entities(entity, props["spottedEntities"])
            if self._parse_config.enable_b_mechanics and self._profile.has_missiles:
                pvs = props.get("privateVehicleState")
                if isinstance(pvs, dict) and pvs.get("missiles") is not None:
                    self._on_pvs_missiles(entity, pvs["missiles"])
        elif ent_name == "SmokeScreen":
            props = entity.properties["client"]
            radius = props.get("radius", 0)
            points = self._extract_smoke_points(props.get("points") or ())

            if entity.id not in self._dict_smoke:
                self._dict_smoke[entity.id] = Smoke(
                    entity_id=entity.id, radius=radius, points=points
                )
            else:
                self._dict_smoke[entity.id] = self._dict_smoke[entity.id]._replace(
                    radius=radius, points=points
                )

    def destroy_entity(self, entity: Entity):
        self._entities.pop(entity.id, None)
        if self._battle_logic is entity:
            self._battle_logic = None

    def leave_entity(self, entity_id):
        self._dict_smoke.pop(entity_id, None)

    def on_player_enter_world(self, entity_id: int):
        self._player_id = entity_id

    def get_info(self):
        # Force snapshot of last frame to handle subsecond trailing events
        duration = self._durations[-1] if self._durations else 0
        battle_time = duration - self._time_left + 1
        self._dict_events[battle_time] = self._build_event_snapshot(last_frame=True)

        # Shallow-copy player records so adding planesCount does not mutate internal dicts
        players = {}
        for k, player in self._players.get_info().items():
            p_copy = dict(player)
            p_copy["planesCount"] = self._dead_planes.get(p_copy.get("shipId", 0), 0)
            players[k] = p_copy

        owner_avatar_id = self._owner.get("avatarId", self._player_id or 0)
        owner_vehicle_id = self._owner.get("shipId", 0)
        owner_id = self._owner.get("id", 0)

        tasks_list = list(self._getTasksInfo())
        rd = ReplayData(
            game_arena_id=self._arena_id,
            game_version=self._version[:-2].replace(",", "_"),
            game_map=self._map,
            game_battle_type=self._battle_type,
            game_win_score=self._win_score,
            game_result=self._battle_result_nt,
            owner_avatar_id=owner_avatar_id,
            owner_vehicle_id=owner_vehicle_id,
            owner_id=owner_id,
            player_info=self._dict_info,
            building_info=self._dict_building_info,
            events=self._dict_events,
            airship_paths=tuple(self._airship_paths.items()),
            tasks_final=tuple(tasks_list),
            schema_version=2,
        )

        return dict(
            achievements=self._achievements,
            ribbons=self._ribbons,
            players=players,
            battle_result=self._battle_result,
            damage_maps=self._damage_maps,
            shots_damage_map=self._shots_damage_map,
            death_map=self._death_map,
            death_info=self._getDeathsInfo(),
            map=self._map,
            player_id=self._player_id,
            control_points=self._getCapturePointsInfo(),
            tasks=tasks_list,
            skills={},
            arena_id=self._arena_id,
            replay_data=rd,
            vehicle_buffs=dict(self._vehicle_buffs),
            attention_markers=list(self._attention_markers),
            shell_info=tuple(self._shell_info),
        )

    def _getDeathsInfo(self):
        deaths = {}
        for killedVehicleId, fraggerVehicleId, typeDeath in self._death_map:
            death_type = DEATH_TYPES.get(typeDeath)
            if death_type is None:
                _LOGGER.warning("Unknown death type %s", typeDeath)
                continue

            deaths[killedVehicleId] = {
                "killer_id": fraggerVehicleId,
                "icon": death_type["icon"],
                "name": death_type["name"],
            }
        return deaths

    def _getCapturePointsInfo(self):
        battle_logic = self.battle_logic
        if battle_logic is None:
            return []
        state = battle_logic.properties["client"].get("state")
        if not state:
            return []
        return state.get("controlPoints", [])

    def _getTasksInfo(self):
        battle_logic = self.battle_logic
        if battle_logic is None:
            return
        state = battle_logic.properties["client"].get("state")
        if not state:
            return
        tasks = state.get("tasks", [])
        for task in tasks:
            if not isinstance(task, dict):
                continue
            cat = task.get("category", 0)
            st = task.get("status", 0)
            tt = task.get("type", 0)
            yield {
                "id": task.get("id", ""),
                "category": Category.names.get(cat, str(cat)),
                "status": Status.names.get(st, str(st)),
                "name": task.get("name", ""),
                "type": TaskType.names.get(tt, str(tt)),
                "current_value": task.get("currentValue", 0),
                "target_value": task.get("targetValue", 0),
            }

    def onBattleEnd(self, avatar, *args):
        if self._profile.battle_result_mode == "on_battle_end_args" and len(args) >= 2:
            team_id, state = args[0], args[1]
            self._battle_result_nt = self._battle_result_nt._replace(
                team_id=team_id, victory_type=state
            )
            self._battle_result = dict(winner_team_id=team_id, victory_type=state)

    def _set_battle_result(self, entity, battle_result):
        if not battle_result:
            return
        self._battle_result_nt = self._battle_result_nt._replace(
            team_id=battle_result["winnerTeamId"],
            victory_type=battle_result["finishReason"],
        )
        self._battle_result = dict(
            winner_team_id=battle_result["winnerTeamId"],
            victory_type=battle_result["finishReason"],
        )

    def onNewPlayerSpawnedInBattle(self, entity, playersData, botsData, observersData):
        self._players.create_or_update_players(
            restricted_loads(playersData, encoding="latin1"), PlayerType.PLAYER
        )
        self._players.create_or_update_players(
            restricted_loads(botsData, encoding="latin1"), PlayerType.BOT
        )
        self._players.create_or_update_players(
            restricted_loads(observersData, encoding="latin1"),
            PlayerType.OBSERVER,
        )
        self._create_player_vehicle_data()

    def onArenaStateReceived(
        self,
        avatar,
        arenaUniqueId,
        teamBuildTypeId,
        preBattlesInfo,
        playersStates,
        botsStates,
        observersState,
        buildingsInfo,
    ):
        self._arena_id = arenaUniqueId
        self._players.create_or_update_players(
            restricted_loads(playersStates, encoding="latin1"),
            PlayerType.PLAYER,
        )
        self._players.create_or_update_players(
            restricted_loads(botsStates, encoding="latin1"), PlayerType.BOT
        )
        self._players.create_or_update_players(
            restricted_loads(buildingsInfo, encoding="latin1"),
            PlayerType.BUILDING,
        )
        self._players.create_or_update_players(
            restricted_loads(observersState, encoding="latin1"),
            PlayerType.OBSERVER,
        )

        self._create_player_vehicle_data()

    def onPlayerInfoUpdate(self, avatar, playersData, botsData, observersData):
        self._players.create_or_update_players(
            restricted_loads(playersData, encoding="latin1"), PlayerType.PLAYER
        )
        self._players.create_or_update_players(
            restricted_loads(botsData, encoding="latin1"), PlayerType.BOT
        )
        self._players.create_or_update_players(
            restricted_loads(observersData, encoding="latin1"),
            PlayerType.OBSERVER,
        )

    def receiveDamageStat(self, avatar, blob):
        normalized_map: dict[str, dict] = {}

        for (type_, bool_), value in restricted_loads(blob).items():
            name = DamageStatsType.names[bool_]
            bucket = normalized_map.setdefault(name, {})
            bucket[type_] = tuple(value)

        for name, normalized in normalized_map.items():
            self._damage_maps[name].update(normalized)
        if normalized_map:
            self._damage_maps_dirty = True

    def onRibbon(self, entity, ribbon_id):
        bucket = self._ribbons.setdefault(entity.id, {})
        bucket[ribbon_id] = bucket.get(ribbon_id, 0) + 1
        self._ribbons_dirty = True

    def _update_ribbons(self, avatar, ribbons_state):
        bucket = self._ribbons.setdefault(avatar.id, {})
        if isinstance(ribbons_state, PyFixedDict):
            bucket[ribbons_state["ribbonId"]] = ribbons_state["count"]
        else:
            for s in ribbons_state:
                if s is not None:
                    bucket[s["ribbonId"]] = s["count"]
        self._ribbons_dirty = True

    def onAchievementEarned(self, avatar, avatar_id, achievement_id):
        bucket = self._achievements.setdefault(avatar_id, {})
        bucket[achievement_id] = bucket.get(achievement_id, 0) + 1
        self._achievements_dirty = True

    def receiveVehicleDeath(self, avatar, killedVehicleId, fraggerVehicleId, typeDeath):
        self._acc_frags.append(
            Frag(
                killed_id=killedVehicleId,
                fragger_id=fraggerVehicleId,
                death_type=typeDeath,
            )
        )
        self._death_map.append((killedVehicleId, fraggerVehicleId, typeDeath))

    def g_receiveDamagesOnShip(self, vehicle, damages):
        bucket = self._shots_damage_map.setdefault(vehicle.id, {})
        for damage_info in damages:
            vid = damage_info["vehicleID"]
            bucket[vid] = bucket.get(vid, 0) + damage_info["damage"]

    def receive_planeDeath(self, avatar, squadronID, planeIDs, reason, attackerId):
        self._dead_planes[attackerId] = self._dead_planes.get(attackerId, 0) + len(
            planeIDs
        )

    # ------------------------------------------------------------------
    # Wave 2: A1-A7 & B1-B6 protocol handlers
    # ------------------------------------------------------------------

    def _set_vehicle_state(self, entity: Entity, state):
        if not isinstance(state, dict):
            return
        if self._parse_config.enable_a_mechanics:
            batt = state.get("battery")
            if batt is not None:
                self._set_vehicle_battery(entity, batt)
            buffs = state.get("buffs")
            if buffs is not None:
                self._on_vehicle_buffs_update(entity, buffs)
        if self._parse_config.enable_b_mechanics:
            shield = state.get("shield")
            if shield is not None:
                self._on_vehicle_shield(entity, shield)

    def _set_buoyancy_state(self, entity: Entity, state):
        vehicle = self._dict_vehicle.get(entity.id)
        if vehicle is None:
            return
        val = int(state or 0)
        if vehicle.buoyancy_state != val:
            self._dict_vehicle[entity.id] = vehicle._replace(buoyancy_state=val)

    def _set_oil_leak_state(self, entity: Entity, state):
        vehicle = self._dict_vehicle.get(entity.id)
        if vehicle is None:
            return
        val = int(state or 0)
        if vehicle.oil_leak_state != val:
            self._dict_vehicle[entity.id] = vehicle._replace(oil_leak_state=val)

    def _receive_oil_leak_pos(self, entity: Entity, vehicle_id, pos):
        if pos is None:
            return
        self._acc_oil_leaks.append(
            OilLeak(
                vehicle_id=int(vehicle_id),
                x=round(float(pos[0]), 2),
                y=round(float(pos[1]), 2),
            )
        )

    def _set_vehicle_battery(self, entity: Entity, battery):
        vehicle = self._dict_vehicle.get(entity.id)
        if vehicle is None:
            return
        energy = None
        if isinstance(battery, dict):
            energy = battery.get("energy")
        elif isinstance(battery, int | float):
            energy = battery
        else:
            st = entity.properties["client"].get("state")
            if isinstance(st, dict) and isinstance(st.get("battery"), dict):
                energy = st["battery"].get("energy")
        if energy is None:
            return
        val = round(float(energy), 1)
        if vehicle.battery_energy < 0.0 or abs(val - vehicle.battery_energy) >= 0.05:
            self._dict_vehicle[entity.id] = vehicle._replace(battery_energy=val)

    def _receive_pinger_shots(self, entity: Entity, shots):
        for s in shots or ():
            if not isinstance(s, dict):
                continue
            pos = s.get("pos")
            if pos is None or len(pos) < 3:
                continue
            owner_id = int(s.get("ownerID", 0))
            shot_id = int(s.get("shotID", 0))
            self._acc_sonar_pings.append(
                SonarPing(
                    owner_id=owner_id,
                    x=round(float(pos[0]), 2),
                    y=round(float(pos[2]), 2),
                    yaw=float(s.get("yaw", 0.0)),
                    width=float(s.get("width", 0.0)),
                    speed=float(s.get("speed", 0.0)),
                    distance=float(s.get("distance", 0.0)),
                    shot_id=_pack_shot_id(owner_id, shot_id),
                    is_launch_marker=False,
                )
            )

    def _receive_pinger_launch_pos(self, entity: Entity, *args, **kwargs):
        if kwargs:
            vid = kwargs.get("vehicleId", 0)
            pos = kwargs.get("position")
            yaw = kwargs.get("yaw", 0.0)
        elif len(args) >= 3:
            vid, pos, yaw = args[0], args[1], args[2]
        else:
            return
        if pos is None or len(pos) < 2:
            return
        self._acc_sonar_pings.append(
            SonarPing(
                owner_id=int(vid),
                x=round(float(pos[0]), 2),
                y=round(float(pos[1]), 2),
                yaw=float(yaw),
                is_launch_marker=True,
            )
        )

    def _receive_depth_charges(self, entity: Entity, packs):
        for pack in packs or ():
            if not isinstance(pack, dict):
                continue
            owner_id = int(pack.get("ownerID", 0))
            params_id = int(pack.get("paramsID", 0))
            for dc in pack.get("depthCharges") or ():
                if not isinstance(dc, dict):
                    continue
                pos = dc.get("pos")
                if pos is None or len(pos) < 3:
                    continue
                self._acc_air_drops.append(
                    AirDrop(
                        owner_id=owner_id,
                        kind="depth_charge",
                        params_id=params_id,
                        x=round(float(pos[0]), 2),
                        y=round(float(pos[2]), 2),
                        fall_time=round(float(dc.get("serverTimeLeft", 0.0)), 2),
                        squadron_id=0,
                    )
                )

    def _on_add_squadron(self, entity: Entity, *args, **kwargs):
        if kwargs:
            total_num = kwargs.get("totalNumPlanes", 0)
            sq_state = kwargs.get("squadronState")
            hp_part = kwargs.get("squadronHealthPart", 1.0)
            planes_hp = kwargs.get("planeHealth", 0)
        else:
            total_num = args[1] if len(args) > 1 else 0
            sq_state = args[2] if len(args) > 2 else None
            hp_part = args[5] if len(args) > 5 else 1.0
            planes_hp = args[6] if len(args) > 6 else 0
        if not isinstance(sq_state, dict) or "planeID" not in sq_state:
            return
        plane_id = int(sq_state["planeID"])
        alive = (
            _count_alive_planes(planes_hp)
            if planes_hp
            else int(sq_state.get("numPlanes", total_num) or 0)
        )
        ratio = round(float(hp_part if hp_part is not None else 1.0), 4)
        self._squadron_hp[plane_id] = (ratio, alive)
        self._squadron_hp_dirty = True

    def _on_squadron_health(self, entity: Entity, plane_id, hp_ratio):
        pid = int(plane_id)
        prev_alive = self._squadron_hp[pid][1] if pid in self._squadron_hp else 0
        new_ratio = round(float(hp_ratio), 4)
        if self._squadron_hp.get(pid) != (new_ratio, prev_alive):
            self._squadron_hp[pid] = (new_ratio, prev_alive)
            self._squadron_hp_dirty = True

    def _on_squadron_planes_health(self, entity: Entity, plane_id, planes_health):
        pid = int(plane_id)
        prev_ratio = self._squadron_hp[pid][0] if pid in self._squadron_hp else 1.0
        alive = _count_alive_planes(planes_health)
        if self._squadron_hp.get(pid) != (prev_ratio, alive):
            self._squadron_hp[pid] = (prev_ratio, alive)
            self._squadron_hp_dirty = True

    def _on_remove_squadron(self, entity: Entity, plane_id):
        pid = int(plane_id)
        if pid in self._squadron_hp:
            del self._squadron_hp[pid]
            self._squadron_hp_dirty = True

    def _record_plane_drops(self, packs, kind: str):
        for pack in packs or ():
            if not isinstance(pack, dict):
                continue
            sq_id = int(pack.get("squadronId", 0) or 0)
            owner_id = unpack_plane_id(sq_id)[0] if sq_id else 0
            params_id = int(pack.get("bombParamsId", 0) or 0)
            fall_time = round(float(pack.get("fallTime", 0.0) or 0.0), 2)
            for proj in pack.get("projectiles") or ():
                if not isinstance(proj, dict):
                    continue
                ip = proj.get("impactPoint")
                if ip is None or len(ip) < 3:
                    continue
                self._acc_air_drops.append(
                    AirDrop(
                        owner_id=owner_id,
                        kind=kind,
                        params_id=params_id,
                        x=round(float(ip[0]), 2),
                        y=round(float(ip[2]), 2),
                        fall_time=fall_time,
                        squadron_id=sq_id,
                    )
                )

    def _receive_plane_bombs(self, entity: Entity, packs):
        self._record_plane_drops(packs, "bomb")

    def _receive_plane_rockets(self, entity: Entity, packs):
        self._record_plane_drops(packs, "rocket")

    def _receive_plane_skip_bombs(self, entity: Entity, packs):
        self._record_plane_drops(packs, "skip_bomb")

    def _set_is_rage_mode(self, entity: Entity, is_rage):
        vehicle = self._dict_vehicle.get(entity.id)
        if vehicle is None:
            return
        val = bool(is_rage)
        if vehicle.is_rage_mode != val:
            self._dict_vehicle[entity.id] = vehicle._replace(is_rage_mode=val)

    def _set_visibility_distances(self, entity: Entity, dists):
        if not isinstance(dists, dict):
            return
        by_ship = round(float(dists.get("byShip", 0.0) or 0.0), 2)
        by_plane = round(float(dists.get("byPlane", 0.0) or 0.0), 2)
        by_smoke = round(float(dists.get("bySmoke", 0.0) or 0.0), 2)
        if (
            not self._has_owner_tactical
            or by_ship != self._vis_ship
            or by_plane != self._vis_plane
            or by_smoke != self._vis_smoke
        ):
            self._has_owner_tactical = True
            self._vis_ship = by_ship
            self._vis_plane = by_plane
            self._vis_smoke = by_smoke
            self._owner_tactical_dirty = True

    def _set_spotted_entities(self, entity: Entity, spotted):
        new_ids = tuple(int(e) for e in (spotted or ()))
        if not self._has_owner_tactical or new_ids != self._spotted_ids:
            self._has_owner_tactical = True
            self._spotted_ids = new_ids
            self._owner_tactical_dirty = True

    def _sync_weather(self, weather):
        if not isinstance(weather, dict):
            return
        main_w = int(weather.get("mainWeather", 0) or 0)
        gw = weather.get("globalWeather") or {}
        global_param = int(gw.get("param", 0) or 0) if isinstance(gw, dict) else 0
        notif = gw.get("notification") if isinstance(gw, dict) else None
        if isinstance(notif, dict):
            notif_param = int(notif.get("param", 0) or 0)
            notif_time = int(notif.get("time", 0) or 0)
        else:
            notif_param = 0
            notif_time = 0
        zones = []
        for lw in weather.get("localWeather") or ():
            if not isinstance(lw, dict):
                continue
            pos = lw.get("position")
            if pos is None or len(pos) < 2:
                continue
            zones.append(
                (
                    str(lw.get("name", "")),
                    round(float(pos[0]), 2),
                    round(float(pos[1]), 2),
                    round(float(lw.get("radius", 0.0) or 0.0), 2),
                    int(lw.get("paramsId", 0) or 0),
                )
            )
        self._weather_snapshot = WeatherSnapshot(
            main_weather=main_w,
            global_param=global_param,
            notification_param=notif_param,
            notification_time=notif_time,
            local_zones=tuple(zones),
        )

    def _on_weather_update(self, entity: Entity, _val):
        state = entity.properties["client"].get("state")
        if isinstance(state, dict) and "weather" in state:
            self._sync_weather(state["weather"])

    def _on_drop_update(self, entity: Entity, _val):
        self._drops_dirty = True

    def _capture_airship_paths(self, pull_targets):
        if not pull_targets:
            return
        for idx, pt in enumerate(pull_targets):
            if not isinstance(pt, dict):
                continue
            raw_path = pt.get("path")
            if not raw_path:
                continue
            t_states = pt.get("targetStates") or ()
            if t_states and isinstance(t_states[0], dict) and "targetId" in t_states[0]:
                tid = int(t_states[0]["targetId"])
            else:
                tid = idx
            if tid not in self._airship_paths:
                self._airship_paths[tid] = tuple(
                    (round(float(p[0]), 2), round(float(p[1]), 2))
                    for p in raw_path
                    if len(p) >= 2
                )

    def _on_pull_targets_update(self, entity: Entity, _val):
        state = entity.properties["client"].get("state")
        if isinstance(state, dict):
            missions = state.get("missions")
            if isinstance(missions, dict) and missions.get("pullTargets"):
                self._capture_airship_paths(missions["pullTargets"])
        self._airships_dirty = True

    def _sync_attention_markers(self, markers):
        out = []
        for m in markers or ():
            if not isinstance(m, dict):
                continue
            pos = m.get("position")
            pos_t = (
                (round(float(pos[0]), 2), round(float(pos[1]), 2))
                if pos is not None and len(pos) >= 2
                else (0.0, 0.0)
            )
            out.append(
                {
                    "name": str(m.get("name", "")),
                    "marker_type": int(m.get("markerType", 0) or 0),
                    "sub_type": int(m.get("subType", 0) or 0),
                    "position": pos_t,
                    "owner_id": int(m.get("ownerId", 0) or 0),
                    "owner_team": int(m.get("ownerTeam", -1)),
                    "linked_task": str(m.get("linkedTaskName", "")),
                }
            )
        self._attention_markers = out

    def _on_attention_markers_update(self, entity: Entity, _val):
        state = entity.properties["client"].get("state")
        if isinstance(state, dict) and "attentionMarkers" in state:
            self._sync_attention_markers(state["attentionMarkers"])

    def _on_vehicle_buffs_update(self, entity: Entity, buffs):
        items = None
        if isinstance(buffs, dict):
            items = buffs.get("buffItems")
        elif isinstance(buffs, list | tuple):
            items = buffs
        else:
            st = entity.properties["client"].get("state")
            if isinstance(st, dict) and isinstance(st.get("buffs"), dict):
                items = st["buffs"].get("buffItems")
        if items is None:
            return
        self._vehicle_buffs[entity.id] = tuple(
            (int(b.get("paramsId", 0) or 0), int(b.get("level", 1) or 1))
            for b in items
            if isinstance(b, dict)
        )

    def _on_consumable_ended(self, entity: Entity, *args, **kwargs):
        cid = kwargs.get("consumableType")
        if cid is None and args:
            cid = args[0]
        if cid is None:
            return
        self._acc_consumable_ends.append((entity.id, int(cid)))

    # --- B1-B6 handlers ---

    def _set_visibility_time(self, entity: Entity, vis_time):
        vehicle = self._dict_vehicle.get(entity.id)
        if vehicle is None:
            return
        if not isinstance(vis_time, dict):
            end_t = 0.0
        else:
            start = float(vis_time.get("startTime", 0.0) or 0.0)
            dur = float(vis_time.get("duration", 0.0) or 0.0)
            end_t = round(start + dur, 2) if dur > 0.0 else 0.0
        if vehicle.fire_penalty_end != end_t:
            self._dict_vehicle[entity.id] = vehicle._replace(fire_penalty_end=end_t)

    def _on_unique_trigger(self, entity: Entity, *args, **kwargs):
        skill_id = kwargs.get("uniqueSkillId", "")
        if not skill_id and args and isinstance(args[0], str):
            skill_id = args[0]
        sort_index = int(kwargs.get("sortIndex", 0) or 0)
        self._acc_unique_triggers.append(
            UniqueTrigger(
                vehicle_id=entity.id,
                skill_id=str(skill_id or ""),
                sort_index=sort_index,
            )
        )

    def _on_intuition_angle(self, entity: Entity, sector):
        val = int(sector)
        if not self._has_owner_tactical or self._rpf_sector != val:
            self._has_owner_tactical = True
            self._rpf_sector = val
            self._owner_tactical_dirty = True

    def _on_hide_intuition(self, entity: Entity):
        if self._rpf_sector != -1:
            self._rpf_sector = -1
            self._owner_tactical_dirty = True

    def _on_captured_as_goal(self, entity: Entity, count):
        val = int(count)
        if not self._has_owner_tactical or self._priority_target_cnt != val:
            self._has_owner_tactical = True
            self._priority_target_cnt = val
            self._owner_tactical_dirty = True

    def _on_artillery_alert(self, entity: Entity, shooter_id):
        self._has_owner_tactical = True
        self._acc_artillery_alerts.append(int(shooter_id))

    def _on_receive_missile(self, entity: Entity, *args, **kwargs):
        data = kwargs.get("missileData")
        if data is None and args:
            data = args[0]
        if not isinstance(data, dict):
            return
        pos = data.get("pos") or (0.0, 0.0, 0.0)
        aim = data.get("launchAimPosition") or (0.0, 0.0, 0.0)
        self._acc_missiles.append(
            Missile(
                shot_id=int(data.get("shotID", 0) or 0),
                owner_id=int(data.get("ownerID", 0) or 0),
                team_id=int(data.get("teamId", -1)),
                params_id=int(data.get("paramsID", 0) or 0),
                x=round(float(pos[0]), 2),
                y=round(float(pos[2] if len(pos) > 2 else pos[1]), 2),
                yaw=float(data.get("yaw", 0.0) or 0.0),
                target_x=round(float(aim[0]), 2),
                target_y=round(float(aim[2] if len(aim) > 2 else aim[1]), 2),
                state_id=int(data.get("currentStateId", 0) or 0),
                health=int(data.get("currentHealth", 0) or 0),
            )
        )

    def _on_pvs_missiles(self, entity: Entity, missiles_state):
        if not isinstance(missiles_state, dict):
            pvs = entity.properties["client"].get("privateVehicleState")
            missiles_state = pvs.get("missiles") if isinstance(pvs, dict) else None
        if not isinstance(missiles_state, dict):
            return
        shots_cnt = int(missiles_state.get("shotsCount", -1))
        if not self._has_owner_tactical or self._missile_tubes_ready != shots_cnt:
            self._has_owner_tactical = True
            self._missile_tubes_ready = shots_cnt
            self._owner_tactical_dirty = True

    def _on_add_minefield(self, entity: Entity, *args, **kwargs):
        blob = kwargs.get("minefieldInfo")
        if blob is None and args:
            blob = args[0]
        if not isinstance(blob, bytes | bytearray) or len(blob) < _MINEFIELD_STRUCT.size:
            return
        (
            _flag,
            field_id,
            owner_id,
            team_id,
            _state,
            params_id,
            start_time,
            x,
            z,
        ) = _MINEFIELD_STRUCT.unpack_from(blob, 0)
        existing = self._dict_minefields.get(field_id)
        mines = existing.mines if existing is not None else ()
        self._dict_minefields[field_id] = Minefield(
            field_id=field_id,
            owner_id=owner_id,
            team_id=team_id,
            params_id=params_id,
            x=round(float(x), 2),
            y=round(float(z), 2),
            start_time=round(float(start_time), 2),
            mines=mines,
        )
        self._minefields_dirty = True

    def _on_receive_mines(self, entity: Entity, *args, **kwargs):
        field_packs = kwargs.get("fieldPacks")
        if field_packs is None and len(args) == 1 and isinstance(args[0], list):
            field_packs = args[0]
        if field_packs is not None:
            for pack in field_packs:
                if not isinstance(pack, dict):
                    continue
                fid = int(pack.get("fieldId", 0) or 0)
                new_pts = []
                for layer in pack.get("layers") or ():
                    if not isinstance(layer, dict):
                        continue
                    for obj in layer.get("objects") or ():
                        if len(obj) >= 2:
                            new_pts.append(
                                (round(float(obj[0]), 2), round(float(obj[1]), 2))
                            )
                if not new_pts:
                    continue
                existing = self._dict_minefields.get(fid)
                if existing is not None:
                    self._dict_minefields[fid] = existing._replace(
                        mines=existing.mines + tuple(new_pts)
                    )
                else:
                    self._dict_minefields[fid] = Minefield(
                        field_id=fid,
                        owner_id=0,
                        team_id=-1,
                        params_id=0,
                        x=new_pts[0][0],
                        y=new_pts[0][1],
                        mines=tuple(new_pts),
                    )
                self._minefields_dirty = True
            return

        # Legacy <12.6.0 signature: (mines: list[Vector2], fieldID: uint8)
        mines = kwargs.get("mines") if "mines" in kwargs else (args[0] if len(args) > 0 else None)
        fid = kwargs.get("fieldID") if "fieldID" in kwargs else (args[1] if len(args) > 1 else None)
        if mines is None or fid is None:
            return
        fid = int(fid)
        new_pts = tuple(
            (round(float(p[0]), 2), round(float(p[1]), 2)) for p in mines if len(p) >= 2
        )
        if not new_pts:
            return
        existing = self._dict_minefields.get(fid)
        if existing is not None:
            self._dict_minefields[fid] = existing._replace(mines=existing.mines + new_pts)
        else:
            self._dict_minefields[fid] = Minefield(
                field_id=fid,
                owner_id=0,
                team_id=-1,
                params_id=0,
                x=new_pts[0][0],
                y=new_pts[0][1],
                mines=new_pts,
            )
        self._minefields_dirty = True

    def _on_kill_minefield(self, entity: Entity, *args, **kwargs):
        fid = kwargs.get("fieldId")
        if fid is None and args:
            fid = args[0]
        if fid is not None and int(fid) in self._dict_minefields:
            del self._dict_minefields[int(fid)]
            self._minefields_dirty = True

    def _on_vehicle_shield(self, entity: Entity, shield):
        vehicle = self._dict_vehicle.get(entity.id)
        if vehicle is None:
            return
        hp = None
        if isinstance(shield, dict):
            hp = shield.get("remainingHP")
        elif isinstance(shield, int | float):
            hp = shield
        else:
            st = entity.properties["client"].get("state")
            if isinstance(st, dict) and isinstance(st.get("shield"), dict):
                hp = st["shield"].get("remainingHP")
        if hp is None:
            return
        val = int(hp)
        if vehicle.shield_hp != val:
            self._dict_vehicle[entity.id] = vehicle._replace(shield_hp=val)

    def _on_torpedo_sync(self, entity: Entity, *args, **kwargs):
        if kwargs:
            owner_id = kwargs.get("ownerID", 0)
            shot_id = kwargs.get("shotID", 0)
            pos = kwargs.get("serverPos")
        elif len(args) >= 3:
            owner_id, shot_id, pos = args[0], args[1], args[2]
        else:
            return
        if pos is None or len(pos) < 3:
            return
        packed_id = _pack_shot_id(owner_id, shot_id)
        x, y = round(pos[0]), round(pos[2])
        existing = self._acc_acoustic_torpedoes.get(packed_id)
        if existing is not None:
            self._acc_acoustic_torpedoes[packed_id] = existing._replace(x=x, y=y)
        else:
            # yaw=2*pi (360 deg) signals position-only sync to LayerTorpedoBase
            self._acc_acoustic_torpedoes[packed_id] = AcousticTorpedo(
                owner_id=int(owner_id),
                shot_id=packed_id,
                x=x,
                y=y,
                yaw=math.tau,
                yaw_speed=0.0,
            )

    def _on_torpedo_chasing_switch(self, entity: Entity, owner_id, shot_id, is_chasing):
        packed_id = _pack_shot_id(owner_id, shot_id)
        chasing = bool(is_chasing)
        self._torpedo_chasing[packed_id] = chasing
        if not chasing and packed_id in self._acc_acoustic_torpedoes:
            self._acc_acoustic_torpedoes[packed_id] = self._acc_acoustic_torpedoes[
                packed_id
            ]._replace(yaw_speed=0.0)

    def _on_torpedo_maneuver_end(
        self, entity: Entity, owner_id, shot_id, pos, yaw, *rest
    ):
        if pos is None or len(pos) < 3:
            return
        packed_id = _pack_shot_id(owner_id, shot_id)
        self._acc_acoustic_torpedoes[packed_id] = AcousticTorpedo(
            owner_id=int(owner_id),
            shot_id=packed_id,
            x=round(pos[0]),
            y=round(pos[2]),
            yaw=float(yaw),
            yaw_speed=0.0,
        )

    def _on_receive_shell_info(self, entity: Entity, *args):
        if len(args) < 5:
            return
        self._shell_info.append(
            ShellHitDetail(
                time=round(self._packet_time, 3),
                shell_params_id=int(args[0]),
                hit_type=int(args[1]),
                victim_id=int(args[3]),
                damage=int(args[4]),
                raw=tuple(args),
            )
        )

    @property
    def map(self):
        raise NotImplementedError()

    @map.setter
    def map(self, value: str):
        self._map = value.removeprefix("spaces/")
