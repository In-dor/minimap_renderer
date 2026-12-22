from typing import Any, NamedTuple


class ParseConfig(NamedTuple):
    """Feature flags controlling optional protocol extraction layers."""

    enable_a_mechanics: bool = True
    enable_b_mechanics: bool = False
    enable_shell_info: bool = False


class Units(NamedTuple):
    hull: int = 0
    artillery: int = 0
    torpedoes: int = 0
    suo: int = 0
    engine: int = 0
    flight_control: int = 0
    fighter: int = 0
    torpedo_bomber: int = 0
    dive_bomber: int = 0
    hydrophone: int = 0
    skip_bomber: int = 0
    primary_weapons: int = 0
    secondary_weapons: int = 0
    abilities: int = 0
    shield_unit: int = 0


class Skills(NamedTuple):
    AirCarrier: tuple[int, ...] = ()
    Battleship: tuple[int, ...] = ()
    Cruiser: tuple[int, ...] = ()
    Destroyer: tuple[int, ...] = ()
    Auxiliary: tuple[int, ...] = ()
    Submarine: tuple[int, ...] = ()

    def by_species(self, species: str) -> tuple[int, ...]:
        return getattr(self, species)


class PlayerInfo(NamedTuple):
    """Player information"""

    account_db_id: int
    id: int
    clan_color: int
    clan_id: int
    clan_tag: str
    max_health: int
    name: str
    realm: str
    ship_id: int
    team_id: int
    is_bot: bool
    ship_params_id: int
    relation: int
    hull: int | None
    abilities: tuple
    modernization: tuple
    ship_components: dict
    skills: Skills = Skills()
    units: Units = Units()
    signals: tuple = ()
    crew_params_id: int = 0
    extra_units: tuple[int, ...] = ()


class Vehicle(NamedTuple):
    """Vehicle data."""

    player_id: int
    vehicle_id: int
    health: int
    is_alive: bool
    x: int
    y: int
    yaw: float
    relation: int
    is_visible: bool
    not_in_range: bool
    visibility_flag: int
    burn_flags: int
    consumables_state: dict[int, tuple]
    regenerated_health: float = 0.0
    regen_crew_hp_limit: float = 0.0
    regeneration_health: float = 0.0
    buoyancy_state: int = 0
    is_rage_mode: bool = False
    oil_leak_state: int = 0
    fire_penalty_end: float = 0.0
    battery_energy: float = -1.0
    shield_hp: int = -1

    def __lt__(self, other):
        if isinstance(other, self.__class__):
            return (self.is_alive, self.is_visible) < (
                other.is_alive,
                other.is_visible,
            )
        return NotImplemented


class BuildingInfo(NamedTuple):
    """Building information"""

    id: int
    is_alive: bool
    is_hidden: bool
    is_suppressed: bool
    name: str
    params_id: int
    team_id: int
    unique_id: int
    relation: int
    ship_params_id: int
    clan_tag: str = ""


class Building(NamedTuple):
    is_alive: bool
    is_suppressed: bool
    is_visible: bool
    x: int
    y: int
    yaw: int


class Smoke(NamedTuple):
    """Smoke data."""

    entity_id: int
    radius: float
    points: list[tuple[int, int]]


class Shot(NamedTuple):
    """Shot data."""

    owner_id: int
    params_id: int
    origin: tuple[int, int]
    destination: tuple[int, int]
    shot_id: int
    t_time: int


class Torpedo(NamedTuple):
    """Torpedo data."""

    owner_id: int
    params_id: int
    origin: tuple[int, int]
    # direction: tuple[float, float]
    yaw: float
    speed_bw: float
    shot_id: int


class AcousticTorpedo(NamedTuple):
    """Acoustic torpedo data."""

    owner_id: int
    shot_id: int
    x: int
    y: int
    yaw: float
    yaw_speed: float


class Consumable(NamedTuple):
    """Consumable data."""

    ship_id: int
    consumable_id: int
    duration: float


class Plane(NamedTuple):
    """Plane data."""

    plane_id: int
    owner_id: int
    params_id: int
    index: int
    purpose: int
    departures: int
    relation: int
    position: tuple[int, int]


class Ward(NamedTuple):
    """Ward data."""

    plane_id: int
    vehicle_id: int
    position: tuple[int, int]
    radius: int
    relation: int


class ControlPoint(NamedTuple):
    position: tuple[int, int]
    radius: int
    team_id: int
    invader_team: int
    control_point_type: int
    progress: float
    both_inside: bool
    has_invaders: bool
    capture_time: int
    capture_speed: float
    relation: int
    is_visible: bool


class Score(NamedTuple):
    relation: int
    score: int


class Frag(NamedTuple):
    killed_id: int
    fragger_id: int
    death_type: int


class Message(NamedTuple):
    player_id: int
    namespace: str
    message: str


class BattleResult(NamedTuple):
    team_id: int
    victory_type: int


class SonarPing(NamedTuple):
    """Submarine sonar ping wave or launch position (A2)."""

    owner_id: int
    x: float
    y: float
    yaw: float
    width: float = 0.0
    speed: float = 0.0
    distance: float = 0.0
    shot_id: int = 0
    is_launch_marker: bool = False


class OilLeak(NamedTuple):
    """Submarine oil leak position ping (A1)."""

    vehicle_id: int
    x: float
    y: float


class AirDrop(NamedTuple):
    """Air-dropped ordnance: bomb, rocket, skip_bomb, or depth_charge (A2/A3)."""

    owner_id: int
    kind: str
    params_id: int
    x: float
    y: float
    fall_time: float = 0.0
    squadron_id: int = 0


class Missile(NamedTuple):
    """Guided missile launch / state snapshot (B4, >=14.10.0)."""

    shot_id: int
    owner_id: int
    team_id: int
    params_id: int
    x: float
    y: float
    yaw: float
    target_x: float = 0.0
    target_y: float = 0.0
    state_id: int = 0
    health: int = 0


class Minefield(NamedTuple):
    """Active naval minefield with deployed mine positions (B4)."""

    field_id: int
    owner_id: int
    team_id: int
    params_id: int
    x: float
    y: float
    start_time: float = 0.0
    mines: tuple[tuple[float, float], ...] = ()


class WeatherSnapshot(NamedTuple):
    """Global & local weather snapshot (moving storm / squall circles, A6)."""

    main_weather: int = 0
    global_param: int = 0
    notification_param: int = 0
    notification_time: int = 0
    local_zones: tuple[tuple[str, float, float, float, int], ...] = ()


class DropZone(NamedTuple):
    """Arms Race / Operation buff drop zone (A6)."""

    drop_id: int
    params_id: int
    zone_id: int
    x: float
    y: float
    radius: float
    start_time: int = 0
    is_contested: bool = False
    visual_id: int = 0


class PullTarget(NamedTuple):
    """Airship Escort / Convoy pull target dynamic state (A6)."""

    target_id: int
    progress: float
    state: int
    allies_in_zone: int
    enemies_in_zone: int
    speed: float
    defenders_team_id: int = -1
    path_length: float = 0.0


class OwnerTactical(NamedTuple):
    """Recording player (OWN_CLIENT) real-time concealment, spotting, and alerts (A5/B3/B4)."""

    spotted_ids: tuple[int, ...] = ()
    vis_ship: float = 0.0
    vis_plane: float = 0.0
    vis_smoke: float = 0.0
    rpf_sector: int = -1
    priority_target_cnt: int = 0
    artillery_alert_from: tuple[int, ...] = ()
    missile_tubes_ready: int = -1


class UniqueTrigger(NamedTuple):
    """Legendary commander unique talent activation (B2)."""

    vehicle_id: int
    skill_id: str = ""
    sort_index: int = 0


class ShellHitDetail(NamedTuple):
    """Per-shell hit detail from Avatar.receiveShellInfo (B6)."""

    time: float
    shell_params_id: int
    hit_type: int
    victim_id: int
    damage: int
    raw: tuple[Any, ...] = ()


class Events(NamedTuple):
    """Match events."""

    time_left: int
    evt_vehicle: dict[int, Vehicle]
    evt_building: dict[int, Building]
    evt_plane: dict[int, Plane]
    evt_ward: dict[int, Ward]
    evt_smoke: dict[int, Smoke]
    evt_shot: list[Shot]
    evt_torpedo: dict[int, Torpedo]
    evt_hits: list[int]
    evt_consumable: dict[int, list[Consumable]]
    evt_control: dict[int, ControlPoint]
    evt_score: dict[int, Score]
    evt_damage_maps: dict[str, dict[int, tuple[int, float]]]
    evt_frag: list[Frag]
    evt_ribbon: dict
    evt_achievement: dict
    evt_times_to_win: tuple[float, float] | None
    evt_chat: list[Message]
    evt_acoustic_torpedo: dict[int, AcousticTorpedo]
    last_frame: bool = False
    evt_squadron_hp: dict[int, tuple[float, int]] | None = None
    evt_sonar_pings: tuple[SonarPing, ...] = ()
    evt_oil_leaks: tuple[OilLeak, ...] = ()
    evt_air_drops: tuple[AirDrop, ...] = ()
    evt_missiles: tuple[Missile, ...] = ()
    evt_minefields: dict[int, Minefield] | None = None
    evt_weather: WeatherSnapshot | None = None
    evt_drops: tuple[DropZone, ...] = ()
    evt_airships: tuple[PullTarget, ...] = ()
    evt_owner_tactical: OwnerTactical | None = None
    evt_unique_triggers: tuple[UniqueTrigger, ...] = ()
    evt_consumable_ends: tuple[tuple[int, int], ...] = ()


class ReplayData(NamedTuple):
    """Replay data."""

    game_arena_id: int
    game_version: str
    game_map: str
    game_battle_type: int
    game_win_score: int
    game_result: BattleResult
    owner_avatar_id: int
    owner_vehicle_id: int
    owner_id: int
    player_info: dict[int, PlayerInfo]
    building_info: dict[int, BuildingInfo]
    events: dict[int, Events]
    extra_blocks: tuple[bytes, ...] = ()
    airship_paths: tuple[tuple[int, tuple[tuple[float, float], ...]], ...] = ()
    tasks_final: tuple[dict[str, Any], ...] = ()
    schema_version: int = 2
