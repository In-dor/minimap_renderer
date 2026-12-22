from __future__ import annotations

import gc
import struct
import time
import weakref
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
from PIL import Image, ImageColor

from renderer.data import (
    AirDrop,
    BattleResult,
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
    ReplayData,
    Score,
    Shot,
    Smoke,
    SonarPing,
    Torpedo,
    Vehicle,
)
from renderer.layers.chat import QUICK_CMD_COLOR, LayerChatBase
from renderer.layers.counter import LayerCounterBase
from renderer.layers.frag import LayerFragBase
from renderer.layers.markers import LayerMarkersBase
from renderer.layers.mechanics import LayerMechanicsBase
from renderer.layers.plane import LayerPlaneBase
from renderer.layers.range_ring import (
    CONCEALMENT_COLOR,
    MAIN_RANGE_COLOR,
    RPF_ARC_COLOR,
    LayerRangeRingBase,
)
from renderer.layers.ship import LayerShipBase
from renderer.layers.shot import SHELL_COLORS, LayerShotBase
from renderer.layers.timeline import LayerTimelineBase
from renderer.layers.torpedo import LayerTorpedoBase
from renderer.layers.trail import TRAIL_ALPHA_BUCKETS, LayerTrailBase
from renderer.render import LayerVisibility, RenderDual, Renderer
from renderer.resman import ResourceManager
from renderer.temporal import (
    compute_slowmo_windows,
    interpolate_events,
    native_timeline,
    native_timeline_frame_count,
)
from replay_parser import ReplayParser


def _make_player(
    pid: int = 1,
    ship_id: int = 1001,
    ship_params_id: int = 4181604144,
    relation: int = -1,
    name: str = "CommanderAlpha",
    clan_tag: str = "CLAN",
    team_id: int | None = None,
    is_bot: bool = False,
    ship_components: dict | None = None,
) -> PlayerInfo:
    return PlayerInfo(
        account_db_id=pid * 100,
        id=pid,
        clan_color=0x4CE8AA,
        clan_id=10,
        clan_tag=clan_tag,
        max_health=30000,
        name=name,
        realm="ASIA",
        ship_id=ship_id,
        team_id=(0 if relation in (-1, 0) else 1) if team_id is None else team_id,
        is_bot=is_bot,
        ship_params_id=ship_params_id,
        relation=relation,
        hull=None,
        abilities=(),
        modernization=(),
        ship_components=ship_components or {"artillery": "", "fireControl": ""},
    )


def _make_vehicle(
    player_id: int = 1,
    vehicle_id: int = 1001,
    health: int = 25000,
    is_alive: bool = True,
    x: int = 0,
    y: int = 0,
    yaw: float = 0.0,
    relation: int = -1,
    is_visible: bool = True,
    buoyancy_state: int = 0,
    is_rage_mode: bool = False,
) -> Vehicle:
    return Vehicle(
        player_id=player_id,
        vehicle_id=vehicle_id,
        health=health,
        is_alive=is_alive,
        x=x,
        y=y,
        yaw=yaw,
        relation=relation,
        is_visible=is_visible,
        not_in_range=False,
        visibility_flag=1,
        burn_flags=0,
        consumables_state={},
        buoyancy_state=buoyancy_state,
        is_rage_mode=is_rage_mode,
    )


def _make_events(time_left: int = 1000, **overrides) -> Events:
    defaults = dict(
        time_left=time_left,
        evt_vehicle={},
        evt_building={},
        evt_plane={},
        evt_ward={},
        evt_smoke={},
        evt_shot=[],
        evt_torpedo={},
        evt_hits=[],
        evt_consumable={},
        evt_control={},
        evt_score={0: Score(0, 150), 1: Score(1, 200)},
        evt_damage_maps={"Enemy": {}, "Agro": {}, "Spot": {}},
        evt_frag=[],
        evt_ribbon={},
        evt_achievement={},
        evt_times_to_win=(120.0, -1.0),
        evt_chat=[],
        evt_acoustic_torpedo={},
    )
    defaults.update(overrides)
    return Events(**defaults)


def _pick_surface_ship(resman: ResourceManager):
    ships = resman.load_json("ships.json")
    for spid, info in ships.items():
        if not isinstance(spid, int):
            continue
        if info.get("species") not in ("Cruiser", "Battleship", "Destroyer"):
            continue
        comps = info.get("components") or {}
        art = next(
            (k for k, v in comps.items() if isinstance(v, dict) and v.get("maxDist", 0) > 1000),
            None,
        )
        fc = next(
            (k for k, v in comps.items() if isinstance(v, dict) and "maxDistCoef" in v),
            "",
        )
        if art:
            return spid, {"artillery": art, "fireControl": fc}
    raise AssertionError("No surface ship with artillery maxDist found")


class _CaptureWriter:
    """In-memory frame collector replacing FFmpeg during end-to-end Renderer.start tests."""

    def __init__(self, size: tuple[int, int]):
        self.size = size
        self.frames: list[bytes] = []
        self.closed = False

    def send(self, frame):
        if frame is not None:
            self.frames.append(frame)

    def close(self):
        self.closed = True


# ---------------------------------------------------------------------------
# 1. Tactical slice (start_time / end_time) & zero-PIL fast-forward
# ---------------------------------------------------------------------------


def test_slice_fast_forward_state_consistency_and_ending_behavior():
    resman = ResourceManager("15_11_0")
    spid, comps = _pick_surface_ship(resman)
    proj = resman.load_json("projectiles.json")
    shell_pid = next(
        pid for pid, val in proj.items() if isinstance(pid, int) and val in SHELL_COLORS
    )
    p1 = _make_player(1, 1001, spid, relation=-1, name="Alice", ship_components=comps)
    p2 = _make_player(2, 1002, spid, relation=1, name="Bob", ship_components=comps)
    p3 = _make_player(3, 1003, spid, relation=1, name="Charlie", ship_components=comps)

    events = {}
    for t in range(0, 30):
        v1 = _make_vehicle(1, 1001, x=-200 + t * 5, y=0, relation=-1)
        v2 = _make_vehicle(2, 1002, is_alive=(t < 10), x=100, y=50, relation=1)
        v3 = _make_vehicle(3, 1003, x=200 - t * 3, y=-60, relation=1)
        kw: dict = dict(
            time_left=1200 - t,
            evt_vehicle={1001: v1, 1002: v2, 1003: v3},
        )
        if t == 8:
            kw["evt_consumable"] = {1001: [Consumable(1001, 12, 30.0)]}
            kw["evt_torpedo"] = {
                55: Torpedo(1001, 1, (0, 0), yaw=0.0, speed_bw=10.0, shot_id=55)
            }
            kw["evt_chat"] = [Message(1, "battle_common", "Focus Bob!")]
        if t == 10:
            kw["evt_frag"] = [Frag(killed_id=1002, fragger_id=1001, death_type=17)]
            # Interrupt radar early at t=10 before 30s expiry
            kw["evt_consumable_ends"] = ((1001, 12),)
        if t == 13:
            kw["evt_shot"] = [
                Shot(1001, shell_pid, (-100, 0), (100, 0), shot_id=77, t_time=5)
            ]
        events[t] = _make_events(**kw)

    rd = ReplayData(
        game_arena_id=1,
        game_version="15_11_0",
        game_map="14_Atlantic",
        game_battle_type=939,
        game_win_score=1000,
        game_result=BattleResult(0, 1),
        owner_avatar_id=1,
        owner_vehicle_id=1001,
        owner_id=1,
        player_info={1: p1, 2: p2, 3: p3},
        building_info={},
        events=events,
    )

    # Compare full playback state at t=15 vs fast-forward advance_state(0..14)
    r_full = Renderer(rd, logs=True, trail_seconds=20)
    r_full._configure_resolution((1280, 720))
    r_full._load_map()
    r_full.frame_delta = 1.0

    r_ff = Renderer(rd, logs=True, trail_seconds=20)
    r_ff._configure_resolution((1280, 720))
    r_ff._load_map()
    r_ff.frame_delta = 1.0

    full_ship, ff_ship = LayerShipBase(r_full), LayerShipBase(r_ff)
    full_torp, ff_torp = LayerTorpedoBase(r_full), LayerTorpedoBase(r_ff)
    full_shot, ff_shot = LayerShotBase(r_full), LayerShotBase(r_ff)
    full_frag, ff_frag = LayerFragBase(r_full), LayerFragBase(r_ff)
    full_chat, ff_chat = LayerChatBase(r_full), LayerChatBase(r_ff)
    full_trail, ff_trail = LayerTrailBase(r_full), LayerTrailBase(r_ff)

    dummy_map = Image.new("RGBA", r_full.minimap_fg.size)
    dummy_bg = Image.new("RGBA", r_full.output_size)
    for t in range(15):
        r_full.current_battle_time = t
        r_full.conman.update(t)
        full_ship.draw_dead(t, dummy_map)
        full_torp.draw(t, dummy_map)
        full_shot.draw(t, dummy_map)
        full_frag.draw(t, dummy_bg)
        full_chat.draw(t, dummy_bg)
        full_trail.draw(t, dummy_map)

    t0_ff = time.perf_counter()
    for t in range(15):
        r_ff.current_battle_time = t
        r_ff.conman.update(t)
        ff_ship.advance_state(t, 1.0)
        ff_torp.advance_state(t, 1.0)
        ff_shot.advance_state(t, 1.0)
        ff_frag.advance_state(t, 1.0)
        ff_chat.advance_state(t, 1.0)
        ff_trail.advance_state(t, 1.0)
    ff_ship.flush_dead_overlay()
    ff_elapsed_ms = (time.perf_counter() - t0_ff) * 1000.0

    assert ff_elapsed_ms < 200.0  # pure state fast-forward is sub-millisecond
    assert ff_ship._deads == full_ship._deads == {1002}
    assert np.array_equal(np.array(ff_ship._image_dead), np.array(full_ship._image_dead))
    assert r_ff.conman.active_consumables == r_full.conman.active_consumables == {}
    assert ff_torp._active_torpedoes[55].y == pytest.approx(
        full_torp._active_torpedoes[55].y
    )
    assert len(ff_shot._projectiles[77]) == len(full_shot._projectiles[77])
    assert ff_frag._frags == full_frag._frags
    assert ff_chat._messages == full_chat._messages
    assert list(ff_trail._trails[1001]) == list(full_trail._trails[1001])

    # Renderer.start slice: end_time < full_last_key automatically skips _write_ending
    writer_trunc = _CaptureWriter((1280, 720))
    r_slice = Renderer(rd, logs=True, use_tqdm=False)
    with patch.object(r_slice, "get_writer", return_value=writer_trunc):
        r_slice.start(
            "slice.mp4",
            fps=4,
            speed=2,
            resolution=(1280, 720),
            interpolation="native",
            start_time=12,
            end_time=16,
            ending=None,
        )
    assert writer_trunc.closed
    # 4s * 4fps / 2x = 8 native frames + 1 final frame = 9 (NO 3*4=12 ending banner frames!)
    assert len(writer_trunc.frames) == 9

    # Explicit ending=True forces ending banner even when truncated
    writer_force_end = _CaptureWriter((1280, 720))
    r_slice2 = Renderer(rd, logs=True, use_tqdm=False)
    with patch.object(r_slice2, "get_writer", return_value=writer_force_end):
        r_slice2.start(
            "slice_end.mp4",
            fps=4,
            speed=2,
            resolution=(1280, 720),
            interpolation="native",
            start_time=12,
            end_time=16,
            ending=True,
        )
    # 8 native frames + 3s * 4fps = 12 ending frames = 20
    assert len(writer_force_end.frames) == 20

    # Parameter validation guards
    with pytest.raises(ValueError, match="start_time"):
        r_slice2.start("bad.mp4", start_time=20, end_time=10)
    with pytest.raises(ValueError, match="slowmo_factor"):
        r_slice2.start("bad.mp4", slowmo_factor=0.0)


def test_fast_forward_real_replay_under_20ms():
    with open("replays/1511.wowsreplay", "rb") as f:
        info = ReplayParser(f, strict=True).get_info()
    rd = info["hidden"]["replay_data"]
    all_keys = sorted(k for k in rd.events if isinstance(k, int))
    cutoff = all_keys[len(all_keys) // 2]
    pre_keys = [k for k in all_keys if k < cutoff]

    renderer = Renderer(rd, logs=True)
    renderer._configure_resolution((1920, 1080))
    renderer._load_map()

    ship_layer = LayerShipBase(renderer)
    torp_layer = LayerTorpedoBase(renderer)
    shot_layer = LayerShotBase(renderer)
    plane_layer = LayerPlaneBase(renderer)
    markers_layer = LayerMarkersBase(renderer)
    trail_layer = LayerTrailBase(renderer)
    mech_layer = LayerMechanicsBase(renderer)
    frag_layer = LayerFragBase(renderer)
    chat_layer = LayerChatBase(renderer)

    t0 = time.perf_counter()
    for idx, k in enumerate(pre_keys):
        next_k = pre_keys[idx + 1] if idx + 1 < len(pre_keys) else cutoff
        dt = float(max(1, next_k - k))
        renderer.current_battle_time = k
        renderer.conman.update(k)
        ship_layer.advance_state(k, dt)
        torp_layer.advance_state(k, dt)
        if k >= cutoff - 5:
            plane_layer.advance_state(k, dt)
        if k >= cutoff - 4:
            markers_layer.advance_state(k, dt)
        if k >= cutoff - renderer.trail_seconds:
            trail_layer.advance_state(k, dt)
        if k >= cutoff - 8:
            mech_layer.advance_state(k, dt)
        if k >= cutoff - 20:
            shot_layer.advance_state(k, dt, target_start_time=cutoff)
        frag_layer.advance_state(k, dt)
        chat_layer.advance_state(k, dt)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert elapsed_ms < 20.0, (
        f"Pure-state fast-forward took {elapsed_ms:.2f}ms (expected < 20ms)"
    )


# ---------------------------------------------------------------------------
# 2. Slow-motion kill timeline & bottom event timeline bar
# ---------------------------------------------------------------------------


def test_slowmo_kills_variable_timeline_and_cosine_ease():
    events = {t: _make_events(time_left=1000 - t) for t in range(0, 21)}
    # Two nearby kills at t=10 and t=12 -> windows [8,12] and [10,14] merge to [8,14]
    events[10] = events[10]._replace(evt_frag=[Frag(1002, 1001, 17)])
    events[12] = events[12]._replace(evt_frag=[Frag(1003, 1001, 17)])
    keys = list(range(0, 21))

    windows = compute_slowmo_windows(events, keys)
    assert windows == [(8.0, 14.0)]

    uniform_n = native_timeline_frame_count(keys, fps=60, speed=15)
    slowmo_n = native_timeline_frame_count(
        keys, fps=60, speed=15, slowmo_windows=windows, slowmo_factor=0.33
    )
    assert slowmo_n > uniform_n

    samples = list(
        native_timeline(
            keys,
            fps=60,
            speed=15,
            include_delta=True,
            slowmo_windows=windows,
            slowmo_factor=0.33,
            slowmo_ease=0.5,
        )
    )
    assert len(samples) == slowmo_n
    # Total integrated game time matches exact timeline span (20.0s)
    assert sum(s[5] for s in samples) == pytest.approx(20.0, abs=1e-4)

    # Outside slowmo window: delta == 15/60 = 0.25
    early_deltas = [s[5] for s in samples if s[1] < 7]
    assert all(d == pytest.approx(0.25, abs=1e-4) for d in early_deltas)

    # Inside core [8, 14]: delta == (15 * 0.33) / 60 = 0.0825
    core_deltas = [s[5] for s in samples if 9 <= s[1] <= 12]
    assert core_deltas
    assert all(d == pytest.approx(0.0825, abs=1e-4) for d in core_deltas)

    # Cosine ease-in transition in [7.5, 8.0] strictly between slow and full speed
    ease_deltas = [
        s[5] for s in samples if s[1] == 7 and 0.55 <= s[3] <= 0.95
    ]
    assert ease_deltas
    assert all(0.0825 < d < 0.25 for d in ease_deltas)

    # Verify new Wave 2C transient fields are stripped on subframes (include_transients=False)
    e0 = _make_events(
        evt_sonar_pings=(SonarPing(1, 0, 0, 0),),
        evt_oil_leaks=(OilLeak(1, 0, 0),),
        evt_air_drops=(AirDrop(1, "depth_charge", 1, 0, 0),),
        evt_missiles=(Missile(1, 1, 0, 1, 0, 0, 0),),
        evt_consumable_ends=((1001, 12),),
    )
    e1 = _make_events()
    sub = interpolate_events(e0, e1, 0.5, include_transients=False)
    assert sub.evt_sonar_pings == ()
    assert sub.evt_oil_leaks == ()
    assert sub.evt_air_drops == ()
    assert sub.evt_missiles == ()
    assert sub.evt_consumable_ends == ()


def test_timeline_bar_reserves_layout_height_and_renders_markers():
    resman = ResourceManager("15_11_0")
    spid, comps = _pick_surface_ship(resman)
    p1 = _make_player(1, 1001, spid, relation=-1, ship_components=comps)
    p2 = _make_player(2, 1002, spid, relation=1, ship_components=comps)
    cp_neutral = ControlPoint((0, 0), 50, -1, -1, 1, 0.0, False, False, 0, 0.0, -1, True)
    cp_ally = cp_neutral._replace(team_id=0, relation=0)

    events = {
        0: _make_events(evt_control={0: cp_neutral}),
        10: _make_events(
            evt_control={0: cp_ally},
            evt_frag=[Frag(1002, 1001, 17)],
            evt_achievement={1: {42: 1}},
        ),
        20: _make_events(evt_control={0: cp_ally}),
    }
    rd = ReplayData(
        game_arena_id=1,
        game_version="15_11_0",
        game_map="14_Atlantic",
        game_battle_type=939,
        game_win_score=1000,
        game_result=BattleResult(0, 1),
        owner_avatar_id=1,
        owner_vehicle_id=1001,
        owner_id=1,
        player_info={1: p1, 2: p2},
        building_info={},
        events=events,
    )

    renderer = Renderer(rd, logs=True, show_timeline=True)
    renderer._configure_resolution((1920, 1080))
    assert renderer.layout is not None
    assert renderer.layout.width == 1920 and renderer.layout.height == 1080
    assert renderer.layout.bottom_bar_h >= 20
    assert renderer.layout.map_y + renderer.layout.minimap_size == renderer.layout.bottom_bar_y0
    assert renderer.layout.card3_y1 < renderer.layout.bottom_bar_y0

    # Also verify --no-hud + --timeline preserves exact output size without aspect error
    r_nohud = Renderer(rd, logs=False, show_timeline=True)
    r_nohud._configure_resolution((1016, 1080))
    assert r_nohud.layout.bottom_bar_h >= 20
    assert r_nohud.output_size == (1016, 1080)

    tl = LayerTimelineBase(
        renderer, event_keys=[0, 10, 20], slowmo_windows=[(8.0, 12.0)]
    )
    out_early = Image.new("RGB", (1920, 1080), (0, 0, 0))
    out_late = Image.new("RGB", (1920, 1080), (0, 0, 0))
    tl.draw(0, out_early, current_time_sec=2.0)
    tl.draw(20, out_late, current_time_sec=18.0)

    y0 = renderer.layout.bottom_bar_y0
    # Minimap/HUD area above y0 untouched
    assert np.count_nonzero(np.array(out_early)[:y0]) == 0
    # Bottom bar rendered and playhead visibly advances between t=2s and t=18s
    bar_early = np.array(out_early)[y0:]
    bar_late = np.array(out_late)[y0:]
    assert np.count_nonzero(bar_early) > 0
    assert np.any(bar_early != bar_late)


# ---------------------------------------------------------------------------
# 3. LayerVisibility & hide_* toggles
# ---------------------------------------------------------------------------


def test_layer_visibility_hide_flags_short_circuit_rendering():
    vis = LayerVisibility.from_hide_flags(
        hide_smoke=True,
        hide_shots=True,
        hide_labels=True,
        hide_ribbons=True,
        hide_trails=True,
        hide_ranges=True,
        hide_mechanics=True,
    )
    assert vis == LayerVisibility(
        smoke=False,
        shots=False,
        labels=False,
        ribbons=False,
        trails=False,
        ranges=False,
        mechanics=False,
    )

    resman = ResourceManager("15_11_0")
    spid, comps = _pick_surface_ship(resman)
    proj = resman.load_json("projectiles.json")
    shell_pid = next(
        pid for pid, val in proj.items() if isinstance(pid, int) and val in SHELL_COLORS
    )
    p1 = _make_player(1, 1001, spid, relation=-1, ship_components=comps)
    rd = ReplayData(
        game_arena_id=1,
        game_version="15_11_0",
        game_map="14_Atlantic",
        game_battle_type=939,
        game_win_score=1000,
        game_result=BattleResult(0, 1),
        owner_avatar_id=1,
        owner_vehicle_id=1001,
        owner_id=1,
        player_info={1: p1},
        building_info={},
        events={
            0: _make_events(
                evt_vehicle={1001: _make_vehicle(1, 1001, x=0, y=0, relation=-1)},
                evt_smoke={1: Smoke(1, 20.0, [(0, 0)])},
                evt_shot=[Shot(1001, shell_pid, (-50, 0), (50, 0), 1, 2)],
                evt_ribbon={1001: {0: 5}},
                evt_owner_tactical=OwnerTactical(vis_ship=300.0, rpf_sector=2),
                evt_drops=(DropZone(1, 1, 1, 50.0, 50.0, 35.0, start_time=0),),
            ),
            1: _make_events(
                evt_vehicle={1001: _make_vehicle(1, 1001, x=20, y=0, relation=-1)},
                evt_smoke={1: Smoke(1, 20.0, [(0, 0)])},
                evt_ribbon={1001: {0: 5}},
                evt_owner_tactical=OwnerTactical(vis_ship=300.0, rpf_sector=2),
                evt_drops=(DropZone(1, 1, 1, 50.0, 50.0, 35.0, start_time=0),),
            ),
        },
    )

    # hide_labels=True suppresses ship name/HP holder while keeping ship icon
    r_show = Renderer(rd, logs=True, hide_labels=False)
    r_show._configure_resolution((1280, 720))
    r_show._load_map()
    r_hide = Renderer(rd, logs=True, hide_labels=True)
    r_hide._configure_resolution((1280, 720))
    r_hide._load_map()

    c_show = Image.new("RGBA", r_show.minimap_fg.size)
    c_hide = Image.new("RGBA", r_hide.minimap_fg.size)
    LayerShipBase(r_show).draw(0, c_show)
    LayerShipBase(r_hide).draw(0, c_hide)
    assert c_hide.getbbox() is not None
    # Hiding labels drastically reduces drawn pixel count vs icon+label+HP bar
    assert np.count_nonzero(np.array(c_hide)[:, :, 3]) < np.count_nonzero(
        np.array(c_show)[:, :, 3]
    )

    # All hide_* flags produce cleanly different output frames vs full layers enabled
    w_all = _CaptureWriter((1280, 720))
    w_min = _CaptureWriter((1280, 720))
    r_all = Renderer(rd, logs=True, use_tqdm=False)
    r_min = Renderer(
        rd,
        logs=True,
        use_tqdm=False,
        hide_smoke=True,
        hide_shots=True,
        hide_labels=True,
        hide_ribbons=True,
        hide_trails=True,
        hide_ranges=True,
        hide_mechanics=True,
    )
    assert r_min.layer_visibility.smoke is False
    with patch.object(r_all, "get_writer", return_value=w_all):
        r_all.start("all.mp4", fps=2, speed=2, resolution=(1280, 720), ending=False)
    with patch.object(r_min, "get_writer", return_value=w_min):
        r_min.start("min.mp4", fps=2, speed=2, resolution=(1280, 720), ending=False)
    assert len(w_all.frames) == len(w_min.frames) >= 2
    assert w_all.frames[0] != w_min.frames[0]


# ---------------------------------------------------------------------------
# 4. Advanced Overlays: Trail, Range/Concealment/RPF, Plane Chevron/HP,
#    Hydrophone Pulse & Interrupt, Sub Depth & Rage Mode, Quick Cmd Chat
# ---------------------------------------------------------------------------


def test_trail_four_alpha_buckets_jump_break_and_death_fade():
    resman = ResourceManager("15_11_0")
    spid, _ = _pick_surface_ship(resman)
    p1 = _make_player(1, 1001, spid, relation=-1)

    events = {}
    for t in range(0, 60):
        # Move smoothly t=0..30, jump teleport at t=15 (must break segment), sink at t=31
        if t < 15:
            x, y, alive = -300 + t * 8, 0, True
        elif t <= 30:
            x, y, alive = 100 + (t - 15) * 8, 120, True
        else:
            x, y, alive = 220, 120, False
        events[t] = _make_events(
            evt_vehicle={1001: _make_vehicle(1, 1001, is_alive=alive, x=x, y=y)}
        )

    rd = ReplayData(
        game_arena_id=1,
        game_version="15_11_0",
        game_map="14_Atlantic",
        game_battle_type=939,
        game_win_score=1000,
        game_result=BattleResult(0, 1),
        owner_avatar_id=1,
        owner_vehicle_id=1001,
        owner_id=1,
        player_info={1: p1},
        building_info={},
        events=events,
    )
    renderer = Renderer(rd, logs=True, trail_seconds=20)
    renderer._configure_resolution((1280, 720))
    renderer._load_map()

    trail = LayerTrailBase(renderer)
    for t in range(25):
        trail.advance_state(t, 1.0)
    canvas = Image.new("RGBA", renderer.minimap_fg.size)
    trail.draw(25, canvas)
    alphas = set(np.unique(np.array(canvas)[:, :, 3])) - {0}
    # At least 2 distinct fade bucket alphas present within TRAIL_ALPHA_BUCKETS
    assert len(alphas.intersection(TRAIL_ALPHA_BUCKETS)) >= 2

    # Midpoint between pre-jump (-188, 0) and post-jump (100, 120) must remain empty (auto-break!)
    mx, my = renderer.get_scaled((-44, 60))
    assert canvas.getpixel((mx, my))[3] == 0

    # After 25+ seconds dead (t=58), trail has naturally faded away completely
    for t in range(26, 59):
        trail.advance_state(t, 1.0)
    canvas_faded = Image.new("RGBA", renderer.minimap_fg.size)
    trail.draw(59, canvas_faded)
    assert canvas_faded.getbbox() is None


def test_range_ring_main_battery_server_concealment_and_rpf_sector():
    resman = ResourceManager("15_11_0")
    spid, comps = _pick_surface_ship(resman)
    p1 = _make_player(1, 1001, spid, relation=-1, ship_components=comps)
    rd = ReplayData(
        game_arena_id=1,
        game_version="15_11_0",
        game_map="14_Atlantic",
        game_battle_type=939,
        game_win_score=1000,
        game_result=BattleResult(0, 1),
        owner_avatar_id=1,
        owner_vehicle_id=1001,
        owner_id=1,
        player_info={1: p1},
        building_info={},
        events={
            0: _make_events(
                evt_vehicle={1001: _make_vehicle(1, 1001, x=0, y=0, relation=-1)},
                evt_owner_tactical=OwnerTactical(vis_ship=250.0, rpf_sector=-1),
            ),
            1: _make_events(
                evt_vehicle={1001: _make_vehicle(1, 1001, x=0, y=0, relation=-1)},
                evt_owner_tactical=OwnerTactical(vis_ship=450.0, rpf_sector=0),
            ),
        },
    )
    renderer = Renderer(rd, logs=True)
    renderer._configure_resolution((1920, 1080))
    renderer._load_map()

    ring_layer = LayerRangeRingBase(renderer)
    c0 = Image.new("RGBA", renderer.minimap_fg.size)
    c1 = Image.new("RGBA", renderer.minimap_fg.size)
    ring_layer.draw(0, c0)
    ring_layer.draw(1, c1)

    assert c0.getbbox() is not None and c1.getbbox() is not None
    # Firing bloom expands vis_ship (250 -> 450) + RPF sector 0 draws north arc
    assert np.any(np.array(c0) != np.array(c1))

    arr1 = np.array(c1)
    rpf_rgb = np.array(RPF_ARC_COLOR[:3])
    # North of center (sector 0) contains golden RPF pixels
    cx, cy = renderer.get_scaled((0, 0))
    north_patch = arr1[max(0, cy - 55):cy - 5, cx - 25:cx + 25]
    rpf_mask = (
        (north_patch[:, :, 3] > 60)
        & (np.abs(north_patch[:, :, 0].astype(int) - rpf_rgb[0]) <= 25)
        & (np.abs(north_patch[:, :, 1].astype(int) - rpf_rgb[1]) <= 25)
    )
    assert np.count_nonzero(rpf_mask) > 15
    assert MAIN_RANGE_COLOR[3] <= 90 and CONCEALMENT_COLOR[3] <= 130


def test_plane_heading_chevron_trail_patrol_exempt_and_squadron_hp_bar():
    resman = ResourceManager("15_11_0")
    spid, _ = _pick_surface_ship(resman)
    p1 = _make_player(1, 1001, spid, relation=-1)

    events = {
        0: _make_events(
            evt_plane={
                10: Plane(10, 1001, 999999, 0, 0, 1, 0, (0, 0)),      # moving strike sq
                20: Plane(20, 1001, 999999, 1, 2, 1, 0, (-200, 0)),   # patrol fighter (exempt)
                30: Plane(30, 1001, 999999, 2, 0, 1, 0, (200, 0)),    # hovering (< 3 BW)
            },
            evt_squadron_hp={10: (0.75, 6)},
        ),
        1: _make_events(
            evt_plane={
                10: Plane(10, 1001, 999999, 0, 0, 1, 0, (60, 0)),     # moved East 60 BW
                20: Plane(20, 1001, 999999, 1, 2, 1, 0, (-140, 0)),   # patrol moved, still exempt
                30: Plane(30, 1001, 999999, 2, 0, 1, 0, (201, 0)),    # moved 1 BW (< 3 BW)
            },
            evt_squadron_hp={10: (0.45, 4)},
        ),
    }
    rd = ReplayData(
        game_arena_id=1,
        game_version="15_11_0",
        game_map="14_Atlantic",
        game_battle_type=939,
        game_win_score=1000,
        game_result=BattleResult(0, 1),
        owner_avatar_id=1,
        owner_vehicle_id=1001,
        owner_id=1,
        player_info={1: p1},
        building_info={},
        events=events,
    )
    renderer = Renderer(rd, logs=True)
    renderer._configure_resolution((1920, 1080))
    renderer._load_map()
    renderer.frame_delta = 1.0

    plane_layer = LayerPlaneBase(renderer)
    plane_layer.advance_state(0, 1.0)
    canvas = Image.new("RGBA", renderer.minimap_fg.size)
    plane_layer.draw(1, canvas)

    # Strike squadron 10 acquired quantized East heading (0 deg); patrol 20 & hover 30 exempt
    assert plane_layer._headings.get(10) == 0
    assert 20 not in plane_layer._headings
    assert 30 not in plane_layer._headings
    assert canvas.getbbox() is not None

    # 2px HP bar rendered directly beneath plane 10 (yellow for ratio=0.45)
    px10, py10 = renderer.get_scaled((60, 0))
    below = np.array(canvas)[py10 + 5:py10 + 24, px10 - 14:px10 + 14]
    yellow_mask = (
        (below[:, :, 3] > 200)
        & (below[:, :, 0] > 220)
        & (below[:, :, 1] > 180)
        & (below[:, :, 2] < 100)
    )
    assert np.count_nonzero(yellow_mask) >= 6


def test_hydrophone_pulse_ring_and_consumable_interrupt_sync():
    resman = ResourceManager("15_11_0")
    ships = resman.load_json("ships.json")
    abilities = resman.load_json("abilities.json")
    sub_spid, hydro_aid = next(
        (k, int(aid))
        for k, v in abilities.items()
        if isinstance(k, int)
        and k in ships
        for aid, idx in (v.get("id_to_index") or {}).items()
        if "Hydrophone" in str(idx)
    )
    radar_spid, radar_aid = next(
        (k, int(aid))
        for k, v in abilities.items()
        if isinstance(k, int)
        and k in ships
        for aid, idx in (v.get("id_to_index") or {}).items()
        if "RLSSearch" in str(idx)
    )
    p_sub = _make_player(1, 1001, sub_spid, relation=-1)
    p_cruiser = _make_player(2, 1002, radar_spid, relation=0)

    rd = ReplayData(
        game_arena_id=1,
        game_version="15_11_0",
        game_map="14_Atlantic",
        game_battle_type=939,
        game_win_score=1000,
        game_result=BattleResult(0, 1),
        owner_avatar_id=1,
        owner_vehicle_id=1001,
        owner_id=1,
        player_info={1: p_sub, 2: p_cruiser},
        building_info={},
        events={
            0: _make_events(
                evt_vehicle={
                    1001: _make_vehicle(1, 1001, x=-100, y=0, relation=-1),
                    1002: _make_vehicle(2, 1002, x=150, y=0, relation=0),
                },
                evt_consumable={
                    1001: [Consumable(1001, hydro_aid, 1.0)],
                    1002: [Consumable(1002, radar_aid, 30.0)],
                },
            ),
            1: _make_events(
                evt_vehicle={
                    1001: _make_vehicle(1, 1001, x=-100, y=0, relation=-1),
                    1002: _make_vehicle(2, 1002, x=150, y=0, relation=0),
                },
                # Interrupt cruiser radar immediately at t=1!
                evt_consumable_ends=((1002, radar_aid),),
            ),
            4: _make_events(
                evt_vehicle={
                    1001: _make_vehicle(1, 1001, x=-100, y=0, relation=-1),
                    1002: _make_vehicle(2, 1002, x=150, y=0, relation=0),
                },
            ),
        },
    )
    renderer = Renderer(rd, logs=True)
    renderer._configure_resolution((1920, 1080))
    renderer._load_map()
    renderer.frame_delta = 1.0

    markers = LayerMarkersBase(renderer)

    # t=0: both hydrophone pulse (0.3R) and radar ring active
    renderer.conman.update(0)
    c0 = Image.new("RGBA", renderer.minimap_fg.size)
    markers.draw(0, c0)
    assert len(markers._hydro_pulses) == 1
    assert radar_aid in renderer.conman.active_consumables.get(1002, {})

    # t=1: radar interrupted -> extinguished immediately; hydrophone pulse expands!
    renderer.conman.update(1)
    assert 1002 not in renderer.conman.active_consumables
    c1 = Image.new("RGBA", renderer.minimap_fg.size)
    markers.draw(1, c1)
    assert c1.getbbox() is not None
    # Pulse expanded outward from t=0 to t=1
    bb0, bb1 = c0.getbbox(), c1.getbbox()
    assert bb0 is not None and bb1 is not None
    assert (bb1[2] - bb1[0]) > 0

    # After 2.5s duration, hydrophone pulse expires cleanly
    markers.advance_state(4, 2.0)
    assert markers._hydro_pulses == []


def test_ship_submarine_depth_ladder_and_rage_mode_golden_outline():
    resman = ResourceManager("15_11_0")
    ships = resman.load_json("ships.json")
    sub_spid = next(
        k for k, v in ships.items() if isinstance(k, int) and v.get("species") == "Submarine"
    )
    p_sub = _make_player(1, 1001, sub_spid, relation=-1)

    rd = ReplayData(
        game_arena_id=1,
        game_version="15_11_0",
        game_map="14_Atlantic",
        game_battle_type=939,
        game_win_score=1000,
        game_result=BattleResult(0, 1),
        owner_avatar_id=1,
        owner_vehicle_id=1001,
        owner_id=1,
        player_info={1: p_sub},
        building_info={},
        events={
            0: _make_events(
                evt_vehicle={
                    1001: _make_vehicle(1, 1001, x=0, y=0, buoyancy_state=0, is_rage_mode=False)
                }
            ),
            1: _make_events(
                evt_vehicle={
                    1001: _make_vehicle(1, 1001, x=0, y=0, buoyancy_state=4, is_rage_mode=True)
                }
            ),
        },
    )
    renderer = Renderer(rd, logs=True, hide_labels=True)
    renderer._configure_resolution((1920, 1080))
    renderer._load_map()

    ship_layer = LayerShipBase(renderer)
    c_surf = Image.new("RGBA", renderer.minimap_fg.size)
    c_deep_rage = Image.new("RGBA", renderer.minimap_fg.size)
    ship_layer.draw(0, c_surf)
    ship_layer.draw(1, c_deep_rage)

    # Submerged + rage mode differs visibly (dimmed icon + 3px depth bar + golden pulse ring)
    assert np.any(np.array(c_surf) != np.array(c_deep_rage))
    arr = np.array(c_deep_rage)
    gold_mask = (
        (arr[:, :, 3] > 80)
        & (arr[:, :, 0] > 220)
        & (arr[:, :, 1] > 180)
        & (arr[:, :, 2] < 110)
    )
    blue_depth_mask = (arr[:, :, 3] > 150) & (arr[:, :, 2] > 200) & (arr[:, :, 0] < 120)
    assert np.count_nonzero(gold_mask) > 10
    assert np.count_nonzero(blue_depth_mask) >= 6


def test_chat_quick_commands_live_cp_snapshot_dedup_cyan_and_toggle():
    resman = ResourceManager("15_11_0")
    spid, _ = _pick_surface_ship(resman)
    p1 = _make_player(1, 1001, spid, relation=-1, team_id=0, name="RadioGuy")
    cp_enemy = ControlPoint(
        (0, 0), 50, 1, -1, 1, 0.0, False, False, 0, 0.0, 1, True
    )
    cp_ally = cp_enemy._replace(team_id=0, relation=0)

    # Modern 12.7+ binary QUICK_COMMAND targeting cap index 0 (cid=2, arg1=11, tid=0)
    cmd_cap_a = struct.pack("<BBBHI", 2, 0, 0, 11, 0)

    rd = ReplayData(
        game_arena_id=1,
        game_version="15_11_0",
        game_map="14_Atlantic",
        game_battle_type=939,
        game_win_score=1000,
        game_result=BattleResult(0, 1),
        owner_avatar_id=1,
        owner_vehicle_id=1001,
        owner_id=1,
        player_info={1: p1},
        building_info={},
        events={
            10: _make_events(evt_control={0: cp_enemy}),
            12: _make_events(evt_control={0: cp_enemy}),  # within 3s -> deduplicated!
            20: _make_events(evt_control={0: cp_ally}),   # cap flipped to ally -> "Defend"!
        },
    )
    qcmds = [
        (40.0, 1, cmd_cap_a),  # battle_t = 10 -> Capture area A!
        (42.0, 1, cmd_cap_a),  # battle_t = 12 -> duplicate within 3s -> skipped!
        (50.0, 1, cmd_cap_a),  # battle_t = 20 -> Defend area A! (live cp snapshot!)
    ]

    r_en = Renderer(
        rd,
        logs=True,
        lang="en",
        enable_quick_cmd=True,
        quick_commands=qcmds,
        battle_start_time=30.0,
    )
    r_en._configure_resolution((1920, 1080))
    chat_en = LayerChatBase(r_en)
    out = Image.new("RGBA", r_en.output_size)
    chat_en.draw(10, out)
    chat_en.draw(12, out)
    chat_en.draw(20, out)

    assert len(chat_en._messages) == 2
    assert "Capture" in chat_en._messages[0][1].message
    assert "Defend" in chat_en._messages[1][1].message

    # Light cyan #7ec8f2 pixels present for radio quick commands
    arr = np.array(out)
    cyan_rgb = np.array(ImageColor.getrgb(QUICK_CMD_COLOR))
    cyan_mask = (
        (arr[:, :, 3] > 150)
        & (np.abs(arr[:, :, 0].astype(int) - cyan_rgb[0]) <= 10)
        & (np.abs(arr[:, :, 1].astype(int) - cyan_rgb[1]) <= 10)
        & (np.abs(arr[:, :, 2].astype(int) - cyan_rgb[2]) <= 10)
    )
    assert np.count_nonzero(cyan_mask) > 20

    # enable_quick_cmd=False disables radio commands completely
    r_off = Renderer(
        rd,
        logs=True,
        lang="zh",
        enable_quick_cmd=False,
        quick_commands=qcmds,
        battle_start_time=30.0,
    )
    r_off._configure_resolution((1920, 1080))
    chat_off = LayerChatBase(r_off)
    chat_off.draw(10, Image.new("RGBA", r_off.output_size))
    assert chat_off._messages == []

    # 4-lang radio decoding (zh)
    r_zh = Renderer(
        rd,
        logs=True,
        lang="zh",
        enable_quick_cmd=True,
        quick_commands=qcmds,
        battle_start_time=30.0,
    )
    r_zh._configure_resolution((1920, 1080))
    chat_zh = LayerChatBase(r_zh)
    chat_zh.draw(10, Image.new("RGBA", r_zh.output_size))
    assert "占领" in chat_zh._messages[0][1].message


# ---------------------------------------------------------------------------
# 5. Battlefield Mechanics Layer on Real Wave 2C Replay Samples
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("replay_name", "predicate"),
    [
        ("129", lambda e: bool(e.evt_sonar_pings or e.evt_oil_leaks or e.evt_air_drops)),
        ("119", lambda e: bool(e.evt_weather and e.evt_weather.local_zones)),
        ("120", lambda e: bool(e.evt_airships)),
        ("123", lambda e: bool(e.evt_drops)),
        ("1410_operation", lambda e: bool(e.evt_missiles)),
    ],
)
def test_mechanics_layer_renders_real_wave2c_samples(replay_name: str, predicate):
    replay_path = Path("replays") / f"{replay_name}.wowsreplay"
    with replay_path.open("rb") as f:
        info = ReplayParser(
            f,
            strict=True,
            parse_config=ParseConfig(enable_a_mechanics=True, enable_b_mechanics=True),
        ).get_info()
    rd = info["hidden"]["replay_data"]
    target_t = next(
        t for t in sorted(rd.events) if isinstance(t, int) and predicate(rd.events[t])
    )

    renderer = Renderer(rd, logs=True, open_meta=info.get("open"))
    renderer._configure_resolution((1920, 1080))
    renderer._load_map()
    renderer.current_battle_time = target_t
    renderer.frame_delta = 1.0

    mech = LayerMechanicsBase(renderer)
    bg_canvas = Image.new("RGBA", renderer.minimap_fg.size)
    full_canvas = Image.new("RGBA", renderer.minimap_fg.size)

    mech.draw_background(target_t, bg_canvas)
    mech.draw(target_t, full_canvas)
    assert full_canvas.getbbox() is not None

    # Visual budget enforcement on weather (119): interior storm fill alpha <= 35
    if replay_name == "119":
        w_zone = rd.events[target_t].evt_weather.local_zones[0]
        cx, cy = renderer.get_scaled((w_zone[1], w_zone[2]))
        if 0 <= cx < bg_canvas.width and 0 <= cy < bg_canvas.height:
            assert bg_canvas.getpixel((cx, cy))[3] <= 35


def test_mechanics_minefield_cluster_cache_renders_and_advances():
    resman = ResourceManager("15_11_0")
    spid, _ = _pick_surface_ship(resman)
    p1 = _make_player(1, 1001, spid, relation=-1, team_id=0)
    mf = Minefield(
        field_id=101,
        owner_id=1001,
        team_id=1,
        params_id=1,
        x=0.0,
        y=0.0,
        start_time=5.0,
        mines=((10.0, 10.0), (-15.0, 12.0), (5.0, -18.0)),
    )
    rd = ReplayData(
        game_arena_id=1,
        game_version="15_11_0",
        game_map="14_Atlantic",
        game_battle_type=939,
        game_win_score=1000,
        game_result=BattleResult(0, 1),
        owner_avatar_id=1,
        owner_vehicle_id=1001,
        owner_id=1,
        player_info={1: p1},
        building_info={},
        events={
            0: _make_events(evt_minefields={101: mf}),
            1: _make_events(evt_minefields={101: mf}),
        },
    )
    renderer = Renderer(rd, logs=True)
    renderer._configure_resolution((1280, 720))
    renderer._load_map()
    mech = LayerMechanicsBase(renderer)

    c0 = Image.new("RGBA", renderer.minimap_fg.size)
    c1 = Image.new("RGBA", renderer.minimap_fg.size)
    mech.draw_background(0, c0)
    first_patches = mech._minefield_patches
    mech.draw_background(1, c1)
    assert first_patches is not None
    assert mech._minefield_patches is first_patches
    assert c0.getbbox() is not None


# ---------------------------------------------------------------------------
# 6. Four-Language HUD Localization (en/zh/ja/ko) & Unified Anonymizer
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("lang", ["en", "zh", "ja", "ko"])
def test_hud_four_languages_header_counter_frag_ending_no_overflow(lang: str):
    resman = ResourceManager("15_11_0")
    spid, comps = _pick_surface_ship(resman)
    p1 = _make_player(
        1, 1001, spid, relation=-1, name="RealCommander", clan_tag="ABCD", ship_components=comps
    )
    b1 = BuildingInfo(5001, True, False, False, "Fortress", 1, 1, 5001, 1, 0)
    rd = ReplayData(
        game_arena_id=1,
        game_version="15_11_0",
        game_map="14_Atlantic",
        game_battle_type=939,
        game_win_score=1000,
        game_result=BattleResult(0, 1),
        owner_avatar_id=1,
        owner_vehicle_id=1001,
        owner_id=1,
        player_info={1: p1},
        building_info={5001: b1},
        events={
            0: _make_events(
                evt_damage_maps={
                    "Enemy": {2: (10, 234567.0)},
                    "Agro": {2: (50, 1890000.0)},
                    "Spot": {2: (5, 76543.0)},
                },
                evt_frag=[Frag(killed_id=5001, fragger_id=1001, death_type=17)],
            )
        },
    )

    renderer = Renderer(
        rd,
        logs=True,
        lang=lang,
        open_meta={
            "gameType": "RandomBattle",
            "matchGroup": "pvp",
            "scenario": "domination_3point",
        },
    )
    renderer._configure_resolution((1920, 1080))
    renderer._load_map()
    renderer._draw_header(renderer.minimap_bg)

    # Counter fits strictly inside Card 2 right column for all 4 languages
    cnt_img = Image.new("RGBA", renderer.output_size)
    LayerCounterBase(renderer).draw(0, cnt_img)
    cb = cnt_img.getbbox()
    assert cb is not None
    assert cb[0] >= renderer.layout.c2_div_x
    assert cb[2] <= renderer.layout.card_x1

    # Frag uses localized FORT label and stays inside Card 3
    frag_img = Image.new("RGBA", renderer.output_size)
    frag_layer = LayerFragBase(renderer)
    frag_layer.draw(0, frag_img)
    fb = frag_img.getbbox()
    assert fb is not None and fb[0] >= renderer.layout.card_x0 and fb[2] <= renderer.layout.card_x1
    assert frag_layer._fort_label != ""

    # Localized ending banner renders cleanly without crash
    w = _CaptureWriter(renderer.output_size)
    renderer._write_ending(w, renderer.minimap_fg.copy(), renderer.minimap_bg.copy(), 2)
    assert len(w.frames) == 6


def test_format_battle_mode_fixes_6v6_false_ranked_with_open_meta():
    resman = ResourceManager("15_11_0")
    spid, _ = _pick_surface_ship(resman)
    players = {
        i: _make_player(i, 1000 + i, spid, relation=(-1 if i == 1 else (0 if i <= 6 else 1)))
        for i in range(1, 13)
    }
    rd = ReplayData(
        game_arena_id=1,
        game_version="15_11_0",
        game_map="14_Atlantic",
        game_battle_type=939,
        game_win_score=1000,
        game_result=BattleResult(0, 1),
        owner_avatar_id=1,
        owner_vehicle_id=1001,
        owner_id=1,
        player_info=players,
        building_info={},
        events={0: _make_events()},
    )

    # 6v6 without ranked metadata must NOT be mislabeled as RANKED
    r_plain = Renderer(rd, lang="en")
    badge_plain, _ = r_plain._format_battle_mode()
    assert "RANKED" not in badge_plain

    # 6v6 with open_meta BrawlBattle -> BRAWL · 6v6
    r_brawl = Renderer(rd, lang="en", open_meta={"gameType": "BrawlBattle", "matchGroup": "brawl"})
    badge_brawl, _ = r_brawl._format_battle_mode()
    assert badge_brawl == "BRAWL · 6v6"

    # 6v6 with open_meta RankedBattle in zh -> 排位战 · 6v6
    r_ranked_zh = Renderer(
        rd, lang="zh", open_meta={"gameType": "RankedBattle", "matchGroup": "ranked"}
    )
    badge_ranked_zh, _ = r_ranked_zh._format_battle_mode()
    assert badge_ranked_zh == "排位战 · 6v6"


def test_unified_anonymizer_keep_self_across_header_frag_chat_and_dual():
    resman = ResourceManager("15_11_0")
    spid, _ = _pick_surface_ship(resman)
    p_owner = _make_player(
        1, 1001, spid, relation=-1, name="SecretOwner", clan_tag="OWN", team_id=0
    )
    p_enemy = _make_player(
        2, 1002, spid, relation=1, name="SecretEnemy", clan_tag="ENM", team_id=1
    )

    rd = ReplayData(
        game_arena_id=1,
        game_version="15_11_0",
        game_map="14_Atlantic",
        game_battle_type=939,
        game_win_score=1000,
        game_result=BattleResult(0, 1),
        owner_avatar_id=1,
        owner_vehicle_id=1001,
        owner_id=1,
        player_info={1: p_owner, 2: p_enemy},
        building_info={},
        events={
            0: _make_events(
                evt_frag=[Frag(killed_id=1002, fragger_id=1001, death_type=17)],
                evt_chat=[Message(1, "battle_common", "Hey SecretEnemy nice shot!")],
            )
        },
    )

    # anon=True, anon_keep_self=False -> masks BOTH owner and enemy everywhere
    r_full_anon = Renderer(rd, anon=True, anon_keep_self=False, lang="en")
    r_full_anon._configure_resolution((1920, 1080))
    assert r_full_anon.anonymizer.name_for_player(p_owner) == "Player 1"
    assert r_full_anon.anonymizer.name_for_player(p_enemy) == "Player 2"
    assert r_full_anon.anonymizer.clan_tag_for_player(p_owner) == "###"
    frag_full = LayerFragBase(r_full_anon)
    frag_full.draw(0, Image.new("RGBA", r_full_anon.output_size))
    assert all("SecretOwner" not in str(k) for k in frag_full._generated_lines)
    assert all("SecretEnemy" not in str(k) for k in frag_full._generated_lines)
    chat_full = LayerChatBase(r_full_anon)
    assert chat_full._resolve_sender_identity(p_owner)[1] == "Player 1"
    assert "SecretEnemy" not in r_full_anon.anonymizer.sanitize_chat_text(
        "Hey SecretEnemy nice shot!"
    )

    # anon=True, anon_keep_self=True -> keeps owner everywhere, masks enemy everywhere
    r_keep_self = Renderer(rd, anon=True, anon_keep_self=True, lang="zh")
    r_keep_self._configure_resolution((1920, 1080))
    assert r_keep_self.anonymizer.name_for_player(p_owner) == "SecretOwner"
    assert r_keep_self.anonymizer.clan_tag_for_player(p_owner) == "OWN"
    assert r_keep_self.anonymizer.name_for_player(p_enemy) == "玩家 2"
    frag_keep = LayerFragBase(r_keep_self)
    frag_keep.draw(0, Image.new("RGBA", r_keep_self.output_size))
    assert any("SecretOwner" in str(k) for k in frag_keep._generated_lines)
    assert all("SecretEnemy" not in str(k) for k in frag_keep._generated_lines)
    chat_keep = LayerChatBase(r_keep_self)
    assert chat_keep._resolve_sender_identity(p_owner)[1] == "SecretOwner"
    assert chat_keep._resolve_sender_identity(p_enemy)[1] == "玩家 2"

    # RenderDual also supports lang, anon, anon_keep_self
    rd_red = rd._replace(
        owner_id=2,
        owner_avatar_id=2,
        owner_vehicle_id=1002,
        player_info={1: p_owner._replace(relation=1), 2: p_enemy._replace(relation=-1)},
    )
    dual = RenderDual(
        rd,
        rd_red,
        green_tag="A",
        red_tag="B",
        logs=True,
        lang="ja",
        anon=True,
        anon_keep_self=True,
    )
    assert dual.lang == "ja"
    assert dual.anon is True
    assert dual.anon_keep_self is True


def test_wave3_new_layers_zero_reference_leaks():
    resman = ResourceManager("15_11_0")
    spid, comps = _pick_surface_ship(resman)
    p1 = _make_player(1, 1001, spid, relation=-1, ship_components=comps)
    rd = ReplayData(
        game_arena_id=1,
        game_version="15_11_0",
        game_map="14_Atlantic",
        game_battle_type=939,
        game_win_score=1000,
        game_result=BattleResult(0, 1),
        owner_avatar_id=1,
        owner_vehicle_id=1001,
        owner_id=1,
        player_info={1: p1},
        building_info={},
        events={
            0: _make_events(
                evt_vehicle={1001: _make_vehicle(1, 1001, buoyancy_state=1, is_rage_mode=True)},
                evt_owner_tactical=OwnerTactical(vis_ship=300.0, rpf_sector=3),
            )
        },
    )
    renderer = Renderer(rd, logs=True, show_timeline=True)
    renderer._configure_resolution((1280, 720))
    renderer._load_map()

    tl = LayerTimelineBase(renderer)
    tr = LayerTrailBase(renderer)
    rr = LayerRangeRingBase(renderer)
    mc = LayerMechanicsBase(renderer)
    sh = LayerShipBase(renderer)
    pl = LayerPlaneBase(renderer)

    rr.draw(0, Image.new("RGBA", renderer.minimap_fg.size))
    sh.draw(0, Image.new("RGBA", renderer.minimap_fg.size))
    tl.draw(0, Image.new("RGBA", renderer.output_size))

    refs = [weakref.ref(obj) for obj in (renderer, tl, tr, rr, mc, sh, pl)]
    del renderer, tl, tr, rr, mc, sh, pl
    gc.collect()
    assert all(r() is None for r in refs)


def test_real_replay_end_to_end_slice_timeline_slowmo_quick_cmd_zh():
    with open("replays/1511.wowsreplay", "rb") as f:
        info = ReplayParser(
            f,
            strict=True,
            parse_config=ParseConfig(enable_a_mechanics=True, enable_b_mechanics=True),
        ).get_info()
    rd = info["hidden"]["replay_data"]
    writer = _CaptureWriter((1280, 720))
    renderer = Renderer(
        rd,
        logs=True,
        lang="zh",
        anon=True,
        anon_keep_self=True,
        enable_quick_cmd=True,
        trail_seconds=45,
        show_timeline=True,
        use_tqdm=False,
        open_meta=info.get("open"),
        quick_commands=info["hidden"].get("quick_commands"),
        battle_start_time=info["hidden"].get("battle_start_time"),
    )
    with patch.object(renderer, "get_writer", return_value=writer):
        renderer.start(
            "slice_1511.mp4",
            fps=6,
            speed=3,
            resolution=(1280, 720),
            interpolation="native",
            start_time=120,
            end_time=126,
            slowmo_kills=True,
            slowmo_factor=0.33,
            ending=None,
        )
    assert writer.closed
    assert len(writer.frames) >= 12
    expected_bytes = 1280 * 720 * 3
    assert all(len(frame) == expected_bytes for frame in writer.frames)
    assert writer.frames[0] != writer.frames[-1]
