from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
from PIL import Image, ImageColor, ImageDraw

from renderer.conman import ConsumableManager
from renderer.data import (
    AcousticTorpedo,
    BattleResult,
    Building,
    BuildingInfo,
    ControlPoint,
    Events,
    Frag,
    Message,
    Plane,
    PlayerInfo,
    ReplayData,
    Score,
    Shot,
    Skills,
    Smoke,
    Torpedo,
    Vehicle,
    Ward,
)
from renderer.exceptions import MapManifestLoadError
from renderer.layers.building import LayerBuildingBase
from renderer.layers.capture import LayerCaptureBase
from renderer.layers.chat import LayerChatBase
from renderer.layers.counter import LayerCounterBase
from renderer.layers.frag import LayerFragBase
from renderer.layers.health import FIRE_PREVENTION_ID, LayerHealthBase
from renderer.layers.markers import LayerMarkersBase
from renderer.layers.plane import LayerPlaneBase
from renderer.layers.ribbon import LayerRibbonBase
from renderer.layers.score import LayerScoreBase
from renderer.layers.ship import LayerShipBase
from renderer.layers.shot import SHELL_COLORS, LayerShotBase
from renderer.layers.smoke import LayerSmokeBase
from renderer.layers.timer import LayerTimerBase
from renderer.layers.torpedo import LayerTorpedoBase
from renderer.layers.ward import TIER_RADIUS, LayerWardBase
from renderer.render import AsyncFrameWriter, RenderDual, Renderer, _encoder_params
from renderer.resman import ResourceManager
from renderer.shipbuilder import ShipBuilder
from renderer.utils import draw_grid, draw_health_bar, generate_holder, replace_color


def _make_player(
    pid: int = 1,
    ship_id: int = 1001,
    ship_params_id: int = 4181604144,  # Z-23 in 15.9 / ships.json fallback
    relation: int = -1,
    name: str = "TestPlayer",
    clan_tag: str = "TEST",
    realm: str = "ASIA",
) -> PlayerInfo:
    return PlayerInfo(
        account_db_id=pid,
        id=pid,
        clan_color=0x4CE8AA,
        clan_id=10,
        clan_tag=clan_tag,
        max_health=20000,
        name=name,
        realm=realm,
        ship_id=ship_id,
        team_id=0 if relation in (-1, 0) else 1,
        is_bot=False,
        ship_params_id=ship_params_id,
        relation=relation,
        hull=None,
        abilities=(),
        modernization=(),
        ship_components={"artillery": "", "fireControl": ""},
    )


def _make_vehicle(
    player_id: int = 1,
    vehicle_id: int = 1001,
    health: int = 15000,
    is_alive: bool = True,
    x: int = 0,
    y: int = 0,
    relation: int = -1,
    is_visible: bool = True,
    regeneration_health: float = 0.0,
) -> Vehicle:
    return Vehicle(
        player_id=player_id,
        vehicle_id=vehicle_id,
        health=health,
        is_alive=is_alive,
        x=x,
        y=y,
        yaw=0.0,
        relation=relation,
        is_visible=is_visible,
        not_in_range=False,
        visibility_flag=1,
        burn_flags=0,
        consumables_state={},
        regeneration_health=regeneration_health,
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
        evt_score={0: Score(0, 100), 1: Score(1, 200)},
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


def _pick_two_ships_with_consumables(resman: ResourceManager):
    ships = resman.load_json("ships.json")
    abilities = resman.load_json("abilities.json")
    chosen = []
    seen_icons = set()
    for spid, sdata in ships.items():
        if not isinstance(spid, int):
            continue
        ab = abilities.get(spid, {})
        idx_map = ab.get("id_to_index", {})
        # Find aid=0 or aid=1 with distinct consumable icon
        for aid in (0, 1, 10):
            idx = idx_map.get(aid, idx_map.get(str(aid)))
            if idx and idx not in seen_icons:
                seen_icons.add(idx)
                chosen.append((spid, aid, idx))
                break
        if len(chosen) >= 2:
            break
    return chosen


def test_no_pillow_deprecated_getsize_calls_remain():
    renderer_root = Path("src/renderer")
    offenders = []
    for py_file in renderer_root.rglob("*.py"):
        text = py_file.read_text(encoding="utf-8")
        if ".getsize(" in text:
            offenders.append(str(py_file))
    assert offenders == []


def test_draw_grid_exact_divisions_without_eleventh_column_slit():
    size = 1073  # 760 * 24 / 17 at 1920x1200
    grid = draw_grid(size=size, line_width=1)
    arr = np.array(grid)
    # Check interior vertical grid lines appear ONLY at the 9 exact positions
    expected_positions = {round(size * i / 10) for i in range(1, 10)}
    interior_cols = {
        x
        for x in range(1, size - 1)
        if arr[size // 2, x, 3] > 0 and arr[size // 3, x, 3] > 0
    }
    assert interior_cols == expected_positions
    assert 1070 not in interior_cols


def test_replace_color_matches_rgb_channels_accurately():
    img = Image.new("RGBA", (4, 4), (76, 232, 170, 255))  # #4ce8aa
    out = replace_color(img, "#4ce8aa", "#fe4d2a")
    assert out.getpixel((0, 0))[:3] == ImageColor.getrgb("#fe4d2a")


def test_resman_unicode_font_selection_deterministic():
    resman = ResourceManager("15_9_0")
    assert resman.load_font_with_text("gg", 12) is resman.load_default_font(12)
    assert resman.load_font_with_text("F", 12) is resman.load_default_font(12)
    assert resman.load_font_with_text("русский язык", 12) is resman.load_default_font(12)
    assert resman.load_font_with_text("望帯宮祝", 12) is resman.load_font("warhelios_bold_zh.ttf", size=12)
    assert resman.load_font_with_text("藤シア進", 12) is resman.load_font("warhelios_bold_jp.ttf", size=12)
    assert resman.load_font_with_text("다만. 모든", 12) is resman.load_font("warhelios_bold_ko.ttf", size=12)


def test_encoder_params_quality_8_targets_crf_cq_20():
    assert "-crf" in _encoder_params("libx264", "h264", 8)
    x264 = _encoder_params("libx264", "h264", 8)
    assert x264[x264.index("-crf") + 1] == "20"

    x265 = _encoder_params("libx265", "h265", 8)
    assert x265[x265.index("-crf") + 1] == "20"

    nvenc = _encoder_params("h264_nvenc", "h264", 8)
    assert nvenc[nvenc.index("-cq") + 1] == "20"

    qsv = _encoder_params("h264_qsv", "h264", 8)
    assert qsv[qsv.index("-global_quality") + 1] == "20"

    vaapi = _encoder_params("h264_vaapi", "h264", 8)
    assert vaapi[vaapi.index("-qp") + 1] == "20"

    av1 = _encoder_params("libaom-av1", "av1", 8)
    assert 20 <= int(av1[av1.index("-crf") + 1]) <= 28


def test_generate_holder_and_health_bar_trough_and_regen():
    resman = ResourceManager("15_9_0")
    resman.set_render_scale(24 / 17)
    ships = resman.load_json("ships.json")
    # Pick a ship with a very long name
    long_spid = max(
        (k for k in ships if isinstance(k, int)),
        key=lambda k: len(ships[k]["name"]),
    )
    p = _make_player(pid=1, ship_params_id=long_spid)
    holders = generate_holder({1: p}, resman)
    holder = holders[1]
    assert holder.width >= round(100 * resman.render_scale)
    assert holder.getbbox() is not None

    bar_img = Image.new("RGBA", (141, 141), (0, 0, 0, 0))
    draw_health_bar(bar_img, color="#4ce8aa", hp_per=0.4, regen_per=0.7)
    # Center-right pixel of the bar should show the dark trough / regen fill, not transparent
    y = round(65 * 1.41) + 2
    assert bar_img.getpixel((round(bar_img.width * 0.72), y))[3] > 100


def test_shot_team_tracers_with_secondary_and_ap_sap_colors():
    assert SHELL_COLORS["AP"] == (200, 244, 255)
    assert SHELL_COLORS["CS"] == (255, 92, 200)

    resman = ResourceManager("15_9_0")
    ships = resman.load_json("ships.json")
    proj = resman.load_json("projectiles.json")
    spid = next(k for k in ships if isinstance(k, int))
    sec_pid = next(
        pid for pid, val in proj.items() if isinstance(pid, int) and val in SHELL_COLORS
    )
    p1 = _make_player(pid=1, ship_id=1001, ship_params_id=spid, relation=0)
    rd = ReplayData(
        game_arena_id=1,
        game_version="15_9_0",
        game_map="16_OC_bees_to_honey",
        game_battle_type=1249,
        game_win_score=1000,
        game_result=BattleResult(0, 0),
        owner_avatar_id=1,
        owner_vehicle_id=1001,
        owner_id=1,
        player_info={1: p1},
        building_info={},
        events={
            0: _make_events(
                evt_vehicle={1001: _make_vehicle()},
                evt_shot=[Shot(owner_id=1001, params_id=sec_pid, origin=(-100, -100), destination=(100, 100), shot_id=99, t_time=3)],
            )
        },
    )
    renderer = Renderer(rd, logs=True, team_tracers=True)
    renderer._configure_resolution((1920, 1200))
    renderer._load_map()
    shot_layer = LayerShotBase(renderer)
    canvas = Image.new("RGBA", renderer.minimap_fg.size)
    shot_layer.draw(0, canvas)
    assert canvas.getbbox() is not None


def test_frag_missing_icon_fallback_cjk_and_height_limit():
    resman = ResourceManager("15_9_0")
    ships = resman.load_json("ships.json")
    spid = next(k for k in ships if isinstance(k, int))
    p1 = _make_player(pid=1, ship_id=1001, ship_params_id=spid, relation=0, name="测试舰长", realm="ASIA")
    p2 = _make_player(pid=2, ship_id=1002, ship_params_id=spid, relation=1, name="敵プレイヤー", realm="ASIA")
    frags = [Frag(killed_id=1002, fragger_id=1001, death_type=27) for _ in range(12)]
    rd = ReplayData(
        game_arena_id=1,
        game_version="15_9_0",
        game_map="16_OC_bees_to_honey",
        game_battle_type=1249,
        game_win_score=1000,
        game_result=BattleResult(0, 0),
        owner_avatar_id=1,
        owner_vehicle_id=1001,
        owner_id=1,
        player_info={1: p1, 2: p2},
        building_info={},
        events={0: _make_events(evt_frag=frags)},
    )
    renderer = Renderer(rd, logs=True, enable_chat=True)
    renderer._configure_resolution((1920, 1200))
    frag_layer = LayerFragBase(renderer)
    out = Image.new("RGBA", renderer.output_size)
    frag_layer.draw(0, out)
    bbox = out.getbbox()
    assert bbox is not None
    # Top of frag list must stay cleanly inside Card 3 below min_y=540
    assert bbox[1] >= renderer.px(540)


def test_ship_consumable_cache_isolated_by_params_id_and_holder_lru_cap():
    resman = ResourceManager("15_9_0")
    ships = resman.load_json("ships.json")
    # Find two ships where the same aid maps to DIFFERENT consumable indices
    abilities = resman.load_json("abilities.json")
    pair = None
    by_aid_idx = {}
    from importlib.resources import files

    consumables_dir = files("renderer.resources.consumables")

    for spid, ab in abilities.items():
        if not isinstance(spid, int) or spid not in ships:
            continue
        id_to_idx = ab.get("id_to_index", {})
        for aid in (0, 1, 2, 10, 12):
            idx = id_to_idx.get(aid, id_to_idx.get(str(aid)))
            if not idx or not consumables_dir.joinpath(f"consumable_{idx}.png").is_file():
                continue
            prev = by_aid_idx.get(aid)
            if prev and prev[1] != idx:
                pair = (aid, prev[0], spid)
                break
            by_aid_idx.setdefault(aid, (spid, idx))
        if pair:
            break
    assert pair is not None
    aid, spid_a, spid_b = pair

    p1 = _make_player(pid=1, ship_id=1001, ship_params_id=spid_a, relation=0)
    p2 = _make_player(pid=2, ship_id=1002, ship_params_id=spid_b, relation=1)
    rd = ReplayData(
        game_arena_id=1,
        game_version="15_9_0",
        game_map="16_OC_bees_to_honey",
        game_battle_type=1249,
        game_win_score=1000,
        game_result=BattleResult(0, 0),
        owner_avatar_id=1,
        owner_vehicle_id=1001,
        owner_id=1,
        player_info={1: p1, 2: p2},
        building_info={},
        events={
            0: _make_events(
                evt_vehicle={
                    1001: _make_vehicle(1, 1001, relation=0),
                    1002: _make_vehicle(2, 1002, relation=1),
                }
            )
        },
    )
    renderer = Renderer(rd, logs=True)
    renderer._configure_resolution((1920, 1200))
    renderer._load_map()
    renderer.conman.active_consumables = {1001: {aid: 10}, 1002: {aid: 10}}

    ship_layer = LayerShipBase(renderer)
    h1 = Image.new("RGBA", (141, 141))
    h2 = Image.new("RGBA", (141, 141))
    ship_layer._ship_consumable(h1, 1001, spid_a)
    ship_layer._ship_consumable(h2, 1002, spid_b)

    assert len(ship_layer._consumable_cache) == 2
    assert (spid_a, (aid,)) in ship_layer._consumable_cache
    assert (spid_b, (aid,)) in ship_layer._consumable_cache
    assert np.any(np.array(h1) != np.array(h2))

    # Holder LRU cap <= 512
    for i in range(600):
        v = _make_vehicle(player_id=1, vehicle_id=1001, health=1000 + i)
        ship_layer._get_ship_holder(v, p1, "#4ce8aa", True, i % 5, renderer.px(20))
    assert len(ship_layer._holder_cache) <= 512

    # Overlap resolver shifts second overlapping label
    placed = [(100, 100, 180, 125)]
    nx, ny = ship_layer._resolve_label_position(
        105, 102, 80, 25, 1073, 1073, placed, step=17
    )
    assert ny != 102


def test_smoke_dashed_contour_and_torpedo_acoustic_ring():
    resman = ResourceManager("15_9_0")
    ships = resman.load_json("ships.json")
    spid = next(k for k in ships if isinstance(k, int))
    p1 = _make_player(pid=1, ship_id=1001, ship_params_id=spid, relation=0)
    rd = ReplayData(
        game_arena_id=1,
        game_version="15_9_0",
        game_map="16_OC_bees_to_honey",
        game_battle_type=1249,
        game_win_score=1000,
        game_result=BattleResult(0, 0),
        owner_avatar_id=1,
        owner_vehicle_id=1001,
        owner_id=1,
        player_info={1: p1},
        building_info={},
        events={
            0: _make_events(
                evt_smoke={1: Smoke(entity_id=1, radius=15.0, points=[(0, 0), (10, 0)])},
                evt_torpedo={
                    10: Torpedo(owner_id=1001, params_id=1, origin=(-80, 0), yaw=0.0, speed_bw=1.0, shot_id=10),
                    20: Torpedo(owner_id=1001, params_id=1, origin=(80, 0), yaw=0.0, speed_bw=1.0, shot_id=20),
                },
                evt_acoustic_torpedo={
                    20: AcousticTorpedo(owner_id=1001, shot_id=20, x=80, y=0, yaw=0.0, yaw_speed=0.1)
                },
            )
        },
    )
    renderer = Renderer(rd, logs=True)
    renderer._configure_resolution((1920, 1200))
    renderer._load_map()

    smoke_canvas = Image.new("RGBA", renderer.minimap_fg.size)
    LayerSmokeBase(renderer).draw(0, smoke_canvas)
    center_alpha = smoke_canvas.getpixel((smoke_canvas.width // 2, smoke_canvas.height // 2))[3]
    # Soft mist fill (~34 alpha), NOT the old heavy opaque-ish 64 white block
    assert 20 <= center_alpha <= 45

    torp_canvas = Image.new("RGBA", renderer.minimap_fg.size)
    LayerTorpedoBase(renderer).draw(0, torp_canvas)
    nx, ny = renderer.get_scaled((-80, 0))
    ax, ay = renderer.get_scaled((80, 0))
    normal_patch = np.array(torp_canvas)[ny - 10 : ny + 11, nx - 10 : nx + 11]
    acoustic_patch = np.array(torp_canvas)[ay - 10 : ay + 11, ax - 10 : ax + 11]
    assert np.count_nonzero(acoustic_patch[:, :, 3]) > np.count_nonzero(normal_patch[:, :, 3])


def test_markers_single_ellipse_and_int_str_ability_keys():
    resman = ResourceManager("15_9_0")
    ships = resman.load_json("ships.json")
    abilities = resman.load_json("abilities.json")
    hydro_spid = next(
        k
        for k, v in abilities.items()
        if isinstance(k, int)
        and k in ships
        and 10 in v.get("id_to_index", {})
        and f"{v['id_to_index'][10]}.{v['id_to_subtype'][10]}" in v
        and "distShip" in v[f"{v['id_to_index'][10]}.{v['id_to_subtype'][10]}"]
    )
    p1 = _make_player(pid=1, ship_id=1001, ship_params_id=hydro_spid, relation=0)
    rd = ReplayData(
        game_arena_id=1,
        game_version="15_9_0",
        game_map="16_OC_bees_to_honey",
        game_battle_type=1249,
        game_win_score=1000,
        game_result=BattleResult(0, 0),
        owner_avatar_id=1,
        owner_vehicle_id=1001,
        owner_id=1,
        player_info={1: p1},
        building_info={},
        events={0: _make_events(evt_vehicle={1001: _make_vehicle(1, 1001, relation=0)})},
    )
    renderer = Renderer(rd, logs=True)
    renderer._configure_resolution((1920, 1200))
    renderer._load_map()
    renderer.conman.active_consumables = {1001: {10: 50}}
    canvas = Image.new("RGBA", renderer.minimap_fg.size)
    LayerMarkersBase(renderer).draw(0, canvas)
    assert canvas.getbbox() is not None


def test_timer_score_fleet_bar_chat_and_capture_isolation():
    resman = ResourceManager("15_9_0")
    ships = resman.load_json("ships.json")
    spid = next(k for k in ships if isinstance(k, int))
    p_ally = _make_player(pid=1, ship_id=1001, ship_params_id=spid, relation=-1, name="Ally1")
    p_enemy = _make_player(pid=2, ship_id=1002, ship_params_id=spid, relation=1, name="Enemy1")
    rd = ReplayData(
        game_arena_id=1,
        game_version="15_9_0",
        game_map="16_OC_bees_to_honey",
        game_battle_type=1249,
        game_win_score=1000,
        game_result=BattleResult(0, 0),
        owner_avatar_id=1,
        owner_vehicle_id=1001,
        owner_id=1,
        player_info={1: p_ally, 2: p_enemy},
        building_info={},
        events={
            65: _make_events(
                time_left=1135,
                evt_vehicle={
                    1001: _make_vehicle(1, 1001, is_alive=True, relation=-1),
                    1002: _make_vehicle(2, 1002, is_alive=True, relation=1),
                },
                evt_control={
                    0: ControlPoint((-100, 0), 50, -1, -1, 1, 0.0, False, False, 0, 0.0, -1, True),
                    1: ControlPoint((100, 0), 50, -1, -1, 1, 0.0, False, False, 0, 0.0, -1, True),
                },
                evt_chat=[Message(1, "battle_prebattle", "Division callout!")],
            ),
            70: _make_events(
                time_left=1130,
                evt_vehicle={
                    1001: _make_vehicle(1, 1001, is_alive=True, relation=-1),
                    1002: _make_vehicle(2, 1002, is_alive=False, relation=1),
                },
            ),
        },
    )
    renderer = Renderer(rd, logs=True)
    renderer._configure_resolution((1920, 1200))
    renderer._load_map()
    renderer._draw_header(renderer.minimap_bg)

    # Timer stays strictly positive inside top bar
    timer_img = Image.new("RGBA", renderer.output_size)
    LayerTimerBase(renderer).draw(65, timer_img)
    tb = timer_img.getbbox()
    assert tb is not None and tb[1] >= 4

    # Score fleet strip updates when enemy sinks
    score_layer = LayerScoreBase(renderer)
    s1 = Image.new("RGBA", renderer.output_size)
    s2 = Image.new("RGBA", renderer.output_size)
    score_layer.draw(65, s1)
    score_layer.draw(70, s2)
    assert np.any(np.array(s1) != np.array(s2))

    # Chat displays [01:05] timestamp & gold color for battle_prebattle
    chat_layer = LayerChatBase(renderer)
    c_img = Image.new("RGBA", renderer.output_size)
    chat_layer.draw(65, c_img)
    arr = np.array(c_img)
    gold_rgb = np.array([255, 210, 76])
    assert np.any(np.all(arr[:, :, :3] == gold_rgb, axis=-1))

    # Capture points A & B do not overwrite cached cap_neutral image
    cap_img = Image.new("RGBA", renderer.minimap_fg.size)
    LayerCaptureBase(renderer).draw(65, cap_img)
    cx0, cy0 = renderer.get_scaled((-100, 0))
    cx1, cy1 = renderer.get_scaled((100, 0))
    patch_a = np.array(cap_img)[cy0 - 12 : cy0 + 12, cx0 - 12 : cx0 + 12]
    patch_b = np.array(cap_img)[cy1 - 12 : cy1 + 12, cx1 - 12 : cx1 + 12]
    assert np.any(patch_a != patch_b)


def test_versioned_14_11_0_layers_scale_to_1920x1200():
    resman = ResourceManager("14_11_0")
    ships = resman.load_json("ships.json")
    spid = next(k for k in ships if isinstance(k, int))
    p1 = _make_player(pid=1, ship_id=1001, ship_params_id=spid, relation=-1)
    rd = ReplayData(
        game_arena_id=1,
        game_version="14_11_0",
        game_map="46_Estuary",
        game_battle_type=1029,
        game_win_score=1000,
        game_result=BattleResult(0, 0),
        owner_avatar_id=1,
        owner_vehicle_id=1001,
        owner_id=1,
        player_info={1: p1},
        building_info={},
        events={
            0: _make_events(
                evt_vehicle={1001: _make_vehicle(1, 1001, health=15000)},
                evt_ribbon={1: {15: 5}},
                evt_achievement={1: {}},
            )
        },
    )
    renderer = Renderer(rd, logs=True)
    renderer._configure_resolution((1920, 1200))
    renderer._load_map()

    health_cls = renderer._load_layer("LayerHealth")
    ribbon_cls = renderer._load_layer("LayerRibbon")

    bg = Image.new("RGBA", renderer.output_size)
    health_cls(renderer).draw(0, bg)
    ribbon_cls(renderer).draw(0, bg)
    bbox = bg.getbbox()
    assert bbox is not None
    # Both health bar & ribbons must sit in the right HUD (>= 800 * scale = 1129), never left ocean
    assert bbox[0] >= renderer.px(800)


def test_dual_mode_header_renders_team_tags():
    resman = ResourceManager("15_9_0")
    ships = resman.load_json("ships.json")
    spid = next(k for k in ships if isinstance(k, int))
    p1 = _make_player(pid=1, ship_id=1001, ship_params_id=spid, relation=-1)
    p2 = _make_player(pid=2, ship_id=1002, ship_params_id=spid, relation=1)
    rd_green = ReplayData(
        game_arena_id=1,
        game_version="15_9_0",
        game_map="16_OC_bees_to_honey",
        game_battle_type=1249,
        game_win_score=1000,
        game_result=BattleResult(0, 0),
        owner_avatar_id=1,
        owner_vehicle_id=1001,
        owner_id=1,
        player_info={1: p1, 2: p2},
        building_info={},
        events={0: _make_events()},
    )
    p1_as_enemy = p1._replace(relation=1)
    p2_as_owner = p2._replace(relation=-1)
    rd_red = ReplayData(
        game_arena_id=1,
        game_version="15_9_0",
        game_map="16_OC_bees_to_honey",
        game_battle_type=1249,
        game_win_score=1000,
        game_result=BattleResult(0, 0),
        owner_avatar_id=2,
        owner_vehicle_id=1002,
        owner_id=2,
        player_info={1: p1_as_enemy, 2: p2_as_owner},
        building_info={},
        events={0: _make_events()},
    )
    dual = RenderDual(
        rd_green, rd_red, green_tag="CLAN_A", red_tag="CLAN_B", logs=True
    )
    dual._configure_resolution((1920, 1200))
    dual._load_map()
    before = np.array(dual.minimap_bg).copy()
    dual._draw_header(dual.minimap_bg)
    after = np.array(dual.minimap_bg)
    assert np.any(after != before)
    # Header alpha_composite must preserve full canvas opacity (no alpha overwrite)
    assert np.all(after[:, :, 3] == 255)


@patch("renderer.render.get_ffmpeg_exe", return_value="ffmpeg")
@patch("renderer.render.subprocess.run")
def test_probe_video_encoder_forces_yuv420p_for_cpu_profiles(run, _ffmpeg):
    from renderer.render import _probe_video_encoder

    _probe_video_encoder.cache_clear()
    run.return_value.returncode = 0

    assert _probe_video_encoder("libx264", "h264", (1920, 1200))
    command = run.call_args.args[0]
    assert "-pix_fmt" in command
    assert "yuv420p" in command


def test_ship_edge_labels_remain_upright_and_flip_above_bottom_border():
    resman = ResourceManager("15_9_0")
    ships = resman.load_json("ships.json")
    spid = next(k for k in ships if isinstance(k, int))
    p_left = _make_player(pid=1, ship_id=1001, ship_params_id=spid, relation=-1)
    p_bottom = _make_player(pid=2, ship_id=1002, ship_params_id=spid, relation=0)
    rd = ReplayData(
        game_arena_id=1,
        game_version="15_9_0",
        game_map="16_OC_bees_to_honey",
        game_battle_type=1249,
        game_win_score=1000,
        game_result=BattleResult(0, 0),
        owner_avatar_id=1,
        owner_vehicle_id=1001,
        owner_id=1,
        player_info={1: p_left, 2: p_bottom},
        building_info={},
        events={
            0: _make_events(
                evt_vehicle={
                    # Left border and bottom border in BigWorld space
                    1001: _make_vehicle(1, 1001, x=-780, y=0, relation=-1),
                    1002: _make_vehicle(2, 1002, x=0, y=-780, relation=0),
                }
            )
        },
    )
    renderer = Renderer(rd, logs=True)
    renderer._configure_resolution((1920, 1200))
    renderer._load_map()

    ship_layer = LayerShipBase(renderer)
    canvas = Image.new("RGBA", renderer.minimap_fg.size)
    ship_layer.draw(0, canvas)

    # Every cached holder drawn by LayerShipBase.draw must have angle=0 (upright horizontal)
    assert all(key[4] == 0 for key in ship_layer._holder_cache.keys())
    _, by = renderer.get_scaled((0, -780))
    # Pixels above the bottom-border ship must contain the flipped upright label/HP bar
    upper_strip = np.array(canvas)[max(0, by - 65) : max(1, by - 14), :, 3]
    assert np.count_nonzero(upper_strip) > 0


def test_manifest_allows_e14_modern_era_and_rejects_out_of_range():
    resman = ResourceManager("15_9_0")
    ships = resman.load_json("ships.json")
    spid = next(k for k in ships if isinstance(k, int))
    p1 = _make_player(pid=1, ship_id=1001, ship_params_id=spid, relation=-1)
    rd = ReplayData(
        game_arena_id=1,
        game_version="15_9_0",
        game_map="e14_ModernEra",
        game_battle_type=1249,
        game_win_score=1000,
        game_result=BattleResult(0, 0),
        owner_avatar_id=1,
        owner_vehicle_id=1001,
        owner_id=1,
        player_info={1: p1},
        building_info={},
        events={0: _make_events()},
    )
    renderer = Renderer(rd, logs=True)
    renderer._configure_resolution((1920, 1200))
    renderer._load_map_manifest()
    assert renderer.minimap_space_size == 3000

    bad_rd = rd._replace(game_map="nonexistent_map_xyz")
    bad_renderer = Renderer(bad_rd, logs=True)
    bad_renderer._configure_resolution((1920, 1200))
    with pytest.raises(MapManifestLoadError):
        bad_renderer._load_map_manifest()

    with patch.object(
        bad_renderer.resman,
        "load_json",
        return_value={"nonexistent_map_xyz": [760, 9001, 0.1]},
    ):
        with pytest.raises(MapManifestLoadError):
            bad_renderer._load_map_manifest()


def test_ward_prefers_ward_radius_handles_unknown_vehicle_and_clamps_size():
    assert {4, 5, 9}.issubset(TIER_RADIUS.keys())
    resman = ResourceManager("15_9_0")
    ships = resman.load_json("ships.json")
    spid = next(k for k in ships if isinstance(k, int))
    p1 = _make_player(pid=1, ship_id=1001, ship_params_id=spid, relation=-1)
    rd = ReplayData(
        game_arena_id=1,
        game_version="15_9_0",
        game_map="16_OC_bees_to_honey",
        game_battle_type=1249,
        game_win_score=1000,
        game_result=BattleResult(0, 0),
        owner_avatar_id=1,
        owner_vehicle_id=1001,
        owner_id=1,
        player_info={1: p1},
        building_info={},
        events={
            0: _make_events(
                evt_ward={
                    # Ops airbase (unknown vehicle_id) with valid BW radius
                    1: Ward(plane_id=1, vehicle_id=999999, position=(0, 0), radius=90, relation=0),
                    # Unknown vehicle_id with missing radius=0 -> fallback 60.0 BW
                    2: Ward(plane_id=2, vehicle_id=888888, position=(120, 0), radius=0, relation=1),
                    # Tiny positive radius -> must clamp w >= 2 (no size=(0,0) crash)
                    3: Ward(plane_id=3, vehicle_id=999999, position=(-120, 0), radius=0.001, relation=0),
                }
            )
        },
    )
    renderer = Renderer(rd, logs=True)
    renderer._configure_resolution((1920, 1200))
    renderer._load_map()
    canvas = Image.new("RGBA", renderer.minimap_fg.size)
    LayerWardBase(renderer).draw(0, canvas)
    assert canvas.getbbox() is not None


def test_plane_fallback_warns_once_and_returning_plane_scales_alpha(caplog):
    resman = ResourceManager("15_9_0")
    ships = resman.load_json("ships.json")
    spid = next(k for k in ships if isinstance(k, int))
    p1 = _make_player(pid=1, ship_id=1001, ship_params_id=spid, relation=-1)
    rd = ReplayData(
        game_arena_id=1,
        game_version="15_9_0",
        game_map="16_OC_bees_to_honey",
        game_battle_type=1249,
        game_win_score=1000,
        game_result=BattleResult(0, 0),
        owner_avatar_id=1,
        owner_vehicle_id=1001,
        owner_id=1,
        player_info={1: p1},
        building_info={},
        events={
            0: _make_events(
                evt_plane={
                    1: Plane(
                        plane_id=1,
                        owner_id=1001,
                        params_id=999999999,  # missing params_id -> Auxiliary fallback
                        index=0,
                        purpose=1,  # returning plane
                        departures=1,
                        relation=0,
                        position=(0, 0),
                    ),
                }
            )
        },
    )
    renderer = Renderer(rd, logs=True)
    renderer._configure_resolution((1920, 1200))
    renderer._load_map()
    plane_layer = LayerPlaneBase(renderer)
    plane_layer._planes[123456789] = ["Dive", "seaMine"]  # Dive_seaMine.png missing

    with caplog.at_level("WARNING", logger="renderer"):
        icon_a = plane_layer._get_plane_icon(1001, 123456789, 1, 0)
        # Second call with different owner_id bypasses lru_cache but must NOT warn again
        icon_b = plane_layer._get_plane_icon(1002, 123456789, 1, 0)

    assert icon_a is not None and icon_b is not None
    arr = np.array(icon_a)
    # Proportional alpha scaling: max alpha must be <= 64 (eliminates bright AA fringe)
    assert int(arr[:, :, 3].max()) <= 64
    assert int(arr[:, :, 3].max()) > 0
    warn_msgs = [r.message for r in caplog.records if "Dive_seaMine.png" in r.message]
    assert len(warn_msgs) == 1

    canvas = Image.new("RGBA", renderer.minimap_fg.size)
    plane_layer.draw(0, canvas)
    assert canvas.getbbox() is not None


def test_building_visibility_filters_and_missing_icon_fallback():
    resman = ResourceManager("15_9_0")
    ships = resman.load_json("ships.json")
    spid = next(k for k in ships if isinstance(k, int))
    p1 = _make_player(pid=1, ship_id=1001, ship_params_id=spid, relation=-1)
    rd = ReplayData(
        game_arena_id=1,
        game_version="15_9_0",
        game_map="16_OC_bees_to_honey",
        game_battle_type=1249,
        game_win_score=1000,
        game_result=BattleResult(0, 0),
        owner_avatar_id=1,
        owner_vehicle_id=1001,
        owner_id=1,
        player_info={1: p1},
        building_info={
            10: BuildingInfo(10, True, True, False, "HiddenFort", 999999, 1, 10, 1, 0),
            11: BuildingInfo(11, True, False, False, "InvisibleFort", 999999, 1, 11, 1, 0),
            12: BuildingInfo(12, True, False, False, "UnknownSpecies", 999999, 1, 12, 1, 0),
            13: BuildingInfo(13, True, False, False, "MilitaryDot", 777777, 0, 13, 0, 0),
        },
        events={
            0: _make_events(
                evt_building={
                    10: Building(True, False, True, -200, 0, 0),   # bi.is_hidden -> skip
                    11: Building(True, False, False, 200, 0, 0),   # not visible -> skip
                    12: Building(True, False, True, 0, 0, 0),      # fallback to enemy_Complex.png
                    13: Building(True, False, True, 100, 100, 0),  # Military dot
                    99: Building(True, False, True, 50, 50, 0),    # missing building_info -> skip
                }
            )
        },
    )
    renderer = Renderer(rd, logs=True)
    renderer._configure_resolution((1920, 1200))
    renderer._load_map()
    layer = LayerBuildingBase(renderer)
    layer._buildings[999999] = "UnknownFortSpecies"
    layer._buildings[777777] = "Military"
    canvas = Image.new("RGBA", renderer.minimap_fg.size)
    layer.draw(0, canvas)

    hx, hy = renderer.get_scaled((-200, 0))
    ix, iy = renderer.get_scaled((200, 0))
    vx, vy = renderer.get_scaled((0, 0))
    assert canvas.getpixel((hx, hy))[3] == 0
    assert canvas.getpixel((ix, iy))[3] == 0
    assert np.count_nonzero(np.array(canvas)[vy - 12 : vy + 13, vx - 12 : vx + 13, 3]) > 0


def test_ribbon_versioned_ids_fallbacks_and_max_y_cap():
    resman = ResourceManager("15_9_0")
    ships = resman.load_json("ships.json")
    spid = next(k for k in ships if isinstance(k, int))
    p1 = _make_player(pid=1, ship_id=1001, ship_params_id=spid, relation=-1)
    # 20 distinct ribbons (5 rows) + unknown achievement -> must cap above Card 3 (y=518)
    many_ribbons = {
        0: 10, 1: 2, 2: 3, 3: 4, 4: 5, 5: 1, 6: 2, 7: 1, 8: 2, 9: 1,
        10: 1, 11: 1, 12: 1, 13: 5, 18: 1, 19: 3, 27: 1, 31: 2, 46: 1,
        47: 1, 48: 1, 50: 1, 51: 1, 52: 1, 54: 1, 55: 2, 999: 1,
    }
    rd = ReplayData(
        game_arena_id=1,
        game_version="15_9_0",
        game_map="16_OC_bees_to_honey",
        game_battle_type=1249,
        game_win_score=1000,
        game_result=BattleResult(0, 0),
        owner_avatar_id=1,
        owner_vehicle_id=1001,
        owner_id=1,
        player_info={1: p1},
        building_info={},
        events={
            0: _make_events(
                evt_ribbon={1001: many_ribbons},
                evt_achievement={1: {9999999: 2}},
            )
        },
    )
    renderer = Renderer(rd, logs=True)
    renderer._configure_resolution((1920, 1200))
    layer = LayerRibbonBase(renderer)
    out = Image.new("RGBA", renderer.output_size)
    layer.draw(0, out)
    bbox = out.getbbox()
    assert bbox is not None
    assert bbox[3] <= renderer.px(504)


def test_frag_building_anon_tk_weapon_hash_and_dirty_cache():
    resman = ResourceManager("15_9_0")
    ships = resman.load_json("ships.json")
    spid = next(k for k in ships if isinstance(k, int))
    p_owner = _make_player(pid=1, ship_id=1001, ship_params_id=spid, relation=-1, name="OwnerReal")
    p_ally = _make_player(pid=2, ship_id=1002, ship_params_id=spid, relation=0, name="AllyReal")
    p_enemy = _make_player(pid=3, ship_id=1003, ship_params_id=spid, relation=1, name="EnemyReal")
    b_enemy = BuildingInfo(5001, True, False, False, "EnemyFort", 1, 1, 5001, 1, 0)
    rd = ReplayData(
        game_arena_id=1,
        game_version="15_9_0",
        game_map="16_OC_bees_to_honey",
        game_battle_type=1249,
        game_win_score=1000,
        game_result=BattleResult(0, 0),
        owner_avatar_id=1,
        owner_vehicle_id=1001,
        owner_id=1,
        player_info={1: p_owner, 2: p_ally, 3: p_enemy},
        building_info={5001: b_enemy},
        events={
            0: _make_events(
                evt_frag=[
                    # Building kill under anon=True must not crash on usernames lookup
                    Frag(killed_id=5001, fragger_id=1001, death_type=17),
                    # Team kill: ally kills ally (both should be green!)
                    Frag(killed_id=1002, fragger_id=1001, death_type=3),
                ]
            ),
            1: _make_events(evt_frag=[]),
            2: _make_events(
                evt_frag=[
                    # Same killer & target as frag #2, different weapon (death_type=6 burn vs 3 torp)
                    Frag(killed_id=1002, fragger_id=1001, death_type=6),
                ]
            ),
        },
    )
    renderer = Renderer(rd, logs=True, anon=True, enable_chat=True)
    renderer._configure_resolution((1920, 1200))
    layer = LayerFragBase(renderer)

    out0 = Image.new("RGBA", renderer.output_size)
    layer.draw(0, out0)
    assert layer._last_frag_count == 2
    first_panel = layer._panel_cache
    assert first_panel is not None

    # Unchanged frame reuses dirty panel cache directly
    out1 = Image.new("RGBA", renderer.output_size)
    layer.draw(1, out1)
    assert layer._panel_cache is first_panel
    assert np.array_equal(np.array(out0), np.array(out1))

    # Different death_type produces a distinct cached line entry (no weapon icon collision)
    keys_before = set(layer._generated_lines.keys())
    out2 = Image.new("RGBA", renderer.output_size)
    layer.draw(2, out2)
    assert layer._last_frag_count == 3
    assert set(layer._generated_lines.keys()) != keys_before
    # Unified anon: real recorder name must NOT appear in cached hash keys
    assert all("OwnerReal" not in str(k) for k in layer._generated_lines.keys())


def test_shot_tolerates_unknown_and_torpedo_list_params_in_sort():
    resman = ResourceManager("15_9_0")
    ships = resman.load_json("ships.json")
    proj = resman.load_json("projectiles.json")
    spid = next(k for k in ships if isinstance(k, int))
    torp_pid = next(
        pid for pid, val in proj.items() if isinstance(pid, int) and isinstance(val, list)
    )
    shell_pid = next(
        pid for pid, val in proj.items() if isinstance(pid, int) and val in SHELL_COLORS
    )
    p1 = _make_player(pid=1, ship_id=1001, ship_params_id=spid, relation=-1)
    rd = ReplayData(
        game_arena_id=1,
        game_version="15_9_0",
        game_map="16_OC_bees_to_honey",
        game_battle_type=1249,
        game_win_score=1000,
        game_result=BattleResult(0, 0),
        owner_avatar_id=1,
        owner_vehicle_id=1001,
        owner_id=1,
        player_info={1: p1},
        building_info={},
        events={
            0: _make_events(
                evt_shot=[
                    Shot(1001, 999999999, (-50, -50), (50, 50), 1, 2),
                    Shot(1001, torp_pid, (-60, 0), (60, 0), 2, 2),
                    Shot(1001, shell_pid, (0, -60), (0, 60), 3, 2),
                ]
            )
        },
    )
    renderer = Renderer(rd, logs=True)
    renderer._configure_resolution((1920, 1200))
    renderer._load_map()
    canvas = Image.new("RGBA", renderer.minimap_fg.size)
    LayerShotBase(renderer).draw(0, canvas)
    assert canvas.getbbox() is not None


def test_health_handles_missing_worktime_aid_8_9_and_none_burn_node():
    resman = ResourceManager("15_9_0")
    ships = resman.load_json("ships.json")
    spid = next(
        k
        for k, v in ships.items()
        if isinstance(k, int) and v.get("species") == "Battleship"
    )
    p1 = _make_player(pid=1, ship_id=1001, ship_params_id=spid, relation=-1)._replace(
        hull=999999,  # missing hull -> fallback (4, 2)
        skills=Skills(Battleship=[FIRE_PREVENTION_ID]),  # 3 fire nodes -> index 2 is None
    )
    v = _make_vehicle(1, 1001, health=10000, regeneration_health=3000.0)._replace(
        burn_flags=0b111111,  # all 4 burn bits + 2 flood bits set -> bit 2 hits None!
        consumables_state={9: (0, 2, 0.0)},  # legacy aid=9
    )
    rd = ReplayData(
        game_arena_id=1,
        game_version="15_9_0",
        game_map="16_OC_bees_to_honey",
        game_battle_type=1249,
        game_win_score=1000,
        game_result=BattleResult(0, 0),
        owner_avatar_id=1,
        owner_vehicle_id=1001,
        owner_id=1,
        player_info={1: p1},
        building_info={},
        events={0: _make_events(evt_vehicle={1001: v})},
    )
    renderer = Renderer(rd, logs=True)
    renderer._configure_resolution((1920, 1200))
    layer = LayerHealthBase(renderer)
    # Inject a RegenCrew ability on aid=9 missing workTime
    layer._abilities[spid] = {
        "id_to_index": {9: "PCY059_RegenCrewPremium_TimeBased"},
        "id_to_subtype": {9: "Default"},
        "PCY059_RegenCrewPremium_TimeBased.Default": {"regenerationHPSpeed": 0.005},
    }
    bg = Image.new("RGBA", renderer.output_size)
    layer.draw(0, bg)
    assert bg.getbbox() is not None
    assert layer._bg_alive.size == renderer.xy((235, 62))


def test_counter_no_init_mutation_and_timer_score_torpedo_defenses():
    resman = ResourceManager("15_9_0")
    ships = resman.load_json("ships.json")
    spid = next(k for k in ships if isinstance(k, int))
    p1 = _make_player(pid=1, ship_id=1001, ship_params_id=spid, relation=-1)
    rd = ReplayData(
        game_arena_id=1,
        game_version="15_9_0",
        game_map="16_OC_bees_to_honey",
        game_battle_type=1249,
        game_win_score=1000,
        game_result=BattleResult(0, 0),
        owner_avatar_id=1,
        owner_vehicle_id=1001,
        owner_id=1,
        player_info={1: p1},
        building_info={},
        events={
            0: _make_events(time_left=-10, evt_score={}, evt_damage_maps={}),
            1: _make_events(time_left=120),
            2: _make_events(time_left=121),
        },
    )
    renderer = Renderer(rd, logs=True)
    renderer._configure_resolution((1920, 1200))
    renderer._load_map()

    bg_before = np.array(renderer.minimap_bg).copy()
    counter = LayerCounterBase(renderer)
    assert np.array_equal(np.array(renderer.minimap_bg), bg_before)
    assert counter._labels_img is not None
    assert counter._labels_img.width > renderer.px(125)
    out = Image.new("RGBA", renderer.output_size)
    counter.draw(0, out)
    assert out.getbbox() is not None

    # Timer: negative clamps to 00:00 yellow, <=120 yellow, 121 white
    timer = LayerTimerBase(renderer)
    yellow_rgb = np.array(ImageColor.getrgb("#faaf0a"))
    white_rgb = np.array(ImageColor.getrgb("#ffffff"))
    for t_key, expected_rgb in ((0, yellow_rgb), (1, yellow_rgb), (2, white_rgb)):
        t_img = Image.new("RGBA", renderer.output_size)
        timer.draw(t_key, t_img)
        arr = np.array(t_img)
        assert np.any(np.all(arr[:, :, :3] == expected_rgb, axis=-1))

    # Score: empty evt_score safe & ttw >= 6000 clamps to 99:59
    score = LayerScoreBase(renderer)
    s_img = Image.new("RGBA", renderer.output_size)
    score.draw(0, s_img)
    assert s_img.getbbox() is not None
    assert LayerScoreBase._ttw_label(7200) == ("99", "59")
    assert LayerScoreBase._ttw_label(-5) == ("--", "--")

    # Torpedo overlay alpha_composite preserves opaque canvas alpha=255
    opaque_map = Image.new("RGBA", renderer.minimap_fg.size, (10, 30, 50, 255))
    rd.events[0].evt_torpedo[1] = Torpedo(1001, 1, (0, 0), 0.0, 1.0, 1)
    LayerTorpedoBase(renderer).draw(0, opaque_map)
    assert np.all(np.array(opaque_map)[:, :, 3] == 255)


def test_write_ending_handles_missing_game_result_with_rgb_pool():
    resman = ResourceManager("15_9_0")
    ships = resman.load_json("ships.json")
    spid = next(k for k in ships if isinstance(k, int))
    p1 = _make_player(pid=1, ship_id=1001, ship_params_id=spid, relation=-1)
    rd = ReplayData(
        game_arena_id=1,
        game_version="15_9_0",
        game_map="16_OC_bees_to_honey",
        game_battle_type=1249,
        game_win_score=1000,
        game_result=None,  # type: ignore[arg-type]
        owner_avatar_id=1,
        owner_vehicle_id=1001,
        owner_id=1,
        player_info={1: p1},
        building_info={},
        events={0: _make_events()},
    )
    renderer = Renderer(rd, logs=True)
    renderer._configure_resolution((1920, 1200))
    renderer._load_map()

    frames = []

    class DummyWriter:
        def send(self, frame):
            if frame is not None:
                frames.append(frame)

        def close(self):
            pass

    aw = AsyncFrameWriter(DummyWriter(), queue_size=4)
    aw.send(None)
    renderer._write_ending(aw, renderer.minimap_fg.copy(), renderer.minimap_bg.copy(), 2)
    aw.close()
    assert len(frames) == 6
    expected_len = renderer.output_size[0] * renderer.output_size[1] * 3
    assert all(len(f) == expected_len for f in frames)


def test_shipbuilder_crew_combat_signals_url_quote_and_warning(caplog):
    import base64
    import json
    import urllib.parse
    import zlib

    resman = ResourceManager("15_9_0")
    ships = resman.load_json("ships.json")
    exteriors = resman.load_json("exteriors.json")
    spid = next(k for k in ships if isinstance(k, int))
    combat_sig = next(
        k for k, v in exteriors.items() if isinstance(k, int) and str(v).startswith("PCEF")
    )
    camo_ext = next(
        k for k, v in exteriors.items() if isinstance(k, int) and str(v).startswith("PCEC")
    )
    flag_ext = next(
        k for k, v in exteriors.items() if isinstance(k, int) and str(v).startswith("PCEE")
    )

    builder = ShipBuilder(resman)
    builder._crews = {424242: "PCW777"}

    class PlayerWithCrew:
        def __init__(self, base: PlayerInfo, crew_params_id: int):
            self._base = base
            self.crew_params_id = crew_params_id

        def __getattr__(self, item):
            return getattr(self._base, item)

    base_player = _make_player(pid=1, ship_id=1001, ship_params_id=spid, relation=-1)._replace(
        signals=(combat_sig, camo_ext, flag_ext, 999999999),
        modernization=(999999999,),
    )
    idx, build_str = builder.get_build(PlayerWithCrew(base_player, 424242))
    assert idx == ships[spid]["index"]
    assert "=" not in build_str
    assert "+" not in build_str
    assert "/" not in build_str

    raw = zlib.decompress(
        base64.b64decode(urllib.parse.unquote(build_str)), -zlib.MAX_WBITS
    )
    decoded = json.loads(raw.decode("utf-8"))
    assert decoded["Captain"] == "PCW777"
    assert decoded["Signals"] == [exteriors[combat_sig]]

    # Fallback captain when crew_params_id missing/unmatched
    _, build_str_default = builder.get_build(base_player)
    decoded_default = json.loads(
        zlib.decompress(
            base64.b64decode(urllib.parse.unquote(build_str_default)), -zlib.MAX_WBITS
        ).decode("utf-8")
    )
    assert decoded_default["Captain"] == "PCW001"

    # Renderer.get_player_build logs a warning on unknown ship instead of swallowing silently
    bad_player = _make_player(pid=2, ship_id=1002, ship_params_id=999999999, relation=0)
    rd = ReplayData(
        game_arena_id=1,
        game_version="15_9_0",
        game_map="16_OC_bees_to_honey",
        game_battle_type=1249,
        game_win_score=1000,
        game_result=BattleResult(0, 0),
        owner_avatar_id=1,
        owner_vehicle_id=1001,
        owner_id=1,
        player_info={1: base_player, 2: bad_player},
        building_info={},
        events={0: _make_events()},
    )
    renderer = Renderer(rd, logs=True)
    with caplog.at_level("WARNING", logger="renderer"):
        builds = renderer.get_player_build()
    assert len(builds) == 2
    assert builds[1]["build_url"] == ""
    assert any("Failed to generate ShipBuilder URL" in r.message for r in caplog.records)
