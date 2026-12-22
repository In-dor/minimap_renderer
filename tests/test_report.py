import gzip
import json
import logging
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from renderer import const, report
from renderer.report import (
    ACHIEVEMENT_NAMES,
    MAP_NAMES,
    SCENARIO_NAMES,
    PostBattleAccessor,
    _resolve_achievement_title,
    _resolve_map_title,
    _resolve_scenario_title,
    _select_font_path_for_text,
    decode_quick_command,
    generate_battle_report,
    parse_replay_report,
    render_battle_report_card,
)
from renderer.resman import ResourceManager, _apply_json_patch_inplace
from replay_parser import ReplayParser
from replay_unpack.core.entity import Entity

REPLAY_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "replays"))
DEFAULT_REPLAY_PATH = os.path.join(REPLAY_DIR, "1511.wowsreplay")


def _require_replay(filename: str) -> str:
    path = os.path.join(REPLAY_DIR, filename)
    assert os.path.exists(path), f"Required replay fixture not found: {path}"
    return path


def test_parse_replay_report():
    replay_path = _require_replay("1511.wowsreplay")
    data = parse_replay_report(replay_path)
    assert data["has_post_battle"] is True
    assert "owner" in data
    assert data["owner"]["name"] != ""
    assert len(data["players"]) > 0
    assert "tactical" in data
    assert len(data["tactical"]["hp_timeline"]) > 0


def test_generate_battle_report(tmp_path):
    replay_path = _require_replay("1511.wowsreplay")
    out_file = str(tmp_path / "test_report.png")
    result = generate_battle_report(replay_path, out_file)
    assert os.path.exists(result)
    assert os.path.getsize(result) > 100000
    with Image.open(result) as im:
        assert im.mode == "RGB"
        assert im.width == 2400


def test_single_pass_replay_info_reuse_and_no_logging_side_effect(tmp_path, monkeypatch):
    rpath = _require_replay("1590.wowsreplay")

    root_logger = logging.getLogger()
    orig_level = root_logger.level
    try:
        root_logger.setLevel(logging.WARNING)
        with open(rpath, "rb") as fp:
            info = ReplayParser(fp).get_info()
        # ReplayParser must not clobber global root logger level
        assert root_logger.level == logging.WARNING
    finally:
        root_logger.setLevel(orig_level)

    assert info["post_battle"] is not None
    assert "playersPublicInfo" in info["post_battle"]
    assert len(info["hidden"]["quick_commands"]) > 0

    def _forbid(*args, **kwargs):
        raise AssertionError("Replay was unexpectedly re-parsed instead of reusing replay_info!")

    monkeypatch.setattr(report, "ReplayParser", _forbid)
    monkeypatch.setattr(report, "extract_post_battle_results", _forbid)

    data = parse_replay_report(rpath, replay_info=info)
    assert data["has_post_battle"] is True
    assert data["owner"]["total_dmg"] == pytest.approx(9388.0, abs=2.0)

    out_png = str(tmp_path / "reused_1590.png")
    res = generate_battle_report(rpath, out_png, replay_info=info)
    assert os.path.exists(res)
    with Image.open(res) as im:
        assert im.mode == "RGB"
        assert im.width == 2400
        assert im.height > 1800


def test_quick_commands_extraction_and_entity_nested_sub():
    # Verify Entity.subscribe_nested_property_change checks prop_hash (entity_name + prop_path)
    Entity.clear_subscriptions()
    Entity.subscribe_nested_property_change("TestEntityA", "state.hp", lambda *a: None)
    Entity.subscribe_nested_property_change("TestEntityA", "state.hp", lambda *a: None)
    Entity.subscribe_nested_property_change("TestEntityB", "state.hp", lambda *a: None)
    assert len(Entity._nested_properties_subscription["TestEntityA_state.hp"]) == 2
    assert len(Entity._nested_properties_subscription["TestEntityB_state.hp"]) == 1
    Entity.clear_subscriptions()

    r1510 = _require_replay("1510.wowsreplay")
    data = parse_replay_report(r1510)
    quick_msgs = [c for c in data["chat"] if c.get("is_quick_cmd")]
    assert len(quick_msgs) >= 10
    texts = [c["message"] for c in quick_msgs]
    assert any("注意扇区" in t for t in texts)
    assert any("优先攻击目标：[" in t for t in texts)
    assert any("正在使用对海搜索" in t or "正在使用监视雷达" in t for t in texts)


def test_operation_mode_multi_ship_layout(tmp_path):
    r_op = _require_replay("1410_operation.wowsreplay")

    data = parse_replay_report(r_op)
    allies = [p for p in data["players"] if p["team_id"] == data["owner"]["team_id"]]
    enemies = [p for p in data["players"] if p["team_id"] != data["owner"]["team_id"]]
    assert len(allies) == 9
    assert len(enemies) == 74
    assert data["has_post_battle"] is True
    assert data["owner"]["total_dmg"] > 900000
    assert data["owner"]["planes_killed"] == 9
    assert len(data["tactical"]["hp_timeline"]) > 100

    out_png = str(tmp_path / "op_1410.png")
    render_battle_report_card(data, out_png)
    assert os.path.exists(out_png)
    with Image.open(out_png) as im:
        assert im.mode == "RGB"
        assert im.width == 2400
        assert im.height > 5000  # Dynamically expanded for 74 enemy rows + tactical panels


def test_multilingual_cjk_and_latin_extended_fonts(tmp_path):
    assert _select_font_path_for_text("藤シア進").endswith("warhelios_bold_jp.ttf")
    assert _select_font_path_for_text("다만. 모든").endswith("warhelios_bold_ko.ttf")
    assert _select_font_path_for_text("战斗胜利").endswith("warhelios_bold_zh.ttf")
    assert _select_font_path_for_text("VIII BŁYSKAWICA '44").endswith("warhelios_bold.ttf")

    # Wave 1C font fixes: Hangul Jamo, CJK Ext-A, and no Kana early-stop on mixed Kana+Hangul
    assert _select_font_path_for_text("ㅋㅋㅋ").endswith("warhelios_bold_ko.ttf")
    assert _select_font_path_for_text("\u1100\u1161").endswith("warhelios_bold_ko.ttf")
    assert _select_font_path_for_text("\u3400").endswith("warhelios_bold_zh.ttf")
    assert _select_font_path_for_text("ア 한글").endswith("warhelios_bold_ko.ttf")

    r_lang = _require_replay("languages.wowsreplay")
    data = parse_replay_report(r_lang)
    msgs = [c["message"] for c in data["chat"]]
    for expected in (
        "TESTING LANGUAGES",
        "望帯宮祝",
        "藤シア進",
        "다만. 모든",
        "русский язык",
        "ภาษาไทย",
    ):
        assert expected in msgs

    out_png = str(tmp_path / "lang.png")
    render_battle_report_card(data, out_png)
    assert os.path.exists(out_png)
    with Image.open(out_png) as im:
        assert im.mode == "RGB"
        assert im.width == 2400


def test_13_x_post_battle_stat_shift_consistency():
    r137 = _require_replay("137.wowsreplay")
    data = parse_replay_report(r137)
    assert data["has_post_battle"] is True
    owner_row = next(p for p in data["players"] if p["is_owner"])
    assert data["owner"]["total_dmg"] == pytest.approx(212361.0, abs=2.0)
    assert owner_row["damage_dealt"] == pytest.approx(data["owner"]["total_dmg"], abs=1.0)
    assert owner_row["spotting_damage"] > 60000
    assert sum(p["damage_dealt"] for p in data["players"]) > 1000000


def test_no_0x22_streaming_fallback_damage_compensation_116():
    """P0: 116.wowsreplay (0.11.6, no 0x22) compensates fire/flood HP drops by ship_id."""
    r116 = _require_replay("116.wowsreplay")
    with open(r116, "rb") as fp:
        info = ReplayParser(fp).get_info()
    raw_shots_sum = sum(
        dmg
        for attackers in info["hidden"]["shots_damage_map"].values()
        for dmg in attackers.values()
    )

    data = parse_replay_report(r116, replay_info=info)
    assert data["has_post_battle"] is False
    assert data["is_victory"] is True
    assert data["is_unfinished"] is False
    total_dealt = sum(p["damage_dealt"] for p in data["players"])
    # Before P0 fix (iterating player.id instead of ship_id), compensation was 0;
    # after fix it restores >80,000 unaccounted fire/flood damage on 116.wowsreplay.
    assert total_dealt - raw_shots_sum > 80000.0


def test_0x22_common_list_outcome_for_early_leave_and_operation():
    """P0: 0x22 commonList[3,4,8] fixes outcome/duration on early leave (1580) & ops (142)."""
    d1580 = parse_replay_report(_require_replay("1580.wowsreplay"))
    assert d1580["has_post_battle"] is True
    assert d1580["is_unfinished"] is False
    assert d1580["is_victory"] is True
    assert d1580["duration_sec"] == 954

    d142 = parse_replay_report(_require_replay("142.wowsreplay"))
    assert d142["has_post_battle"] is True
    assert d142["is_unfinished"] is False
    assert d142["is_victory"] is True
    assert d142["duration_sec"] == 936

    # No-0x22 draw vs truncated replay guard
    assert "未完结" in report._determine_finish_reason(
        victory_type=-1,
        winner_team_id=-1,
        owner_team_id=0,
        s_ally=100,
        s_enemy=100,
        win_score=1000,
        ally_alive=5,
        enemy_alive=5,
    )
    assert "平局" in report._determine_finish_reason(
        victory_type=9,
        winner_team_id=-1,
        owner_team_id=0,
        s_ally=500,
        s_enemy=500,
        win_score=1000,
        ally_alive=5,
        enemy_alive=5,
    )


def test_respawn_mode_hp_recovery_and_end_survival_146():
    """P1: Respawn mode (146) resets dead track on respawn and uses 0x22 pub[21] end survival."""
    d146 = parse_replay_report(_require_replay("146.wowsreplay"))
    assert d146["has_post_battle"] is True
    assert d146["owner"]["is_sunk"] is False
    alive_count = sum(1 for p in d146["players"] if not p["is_sunk"])
    assert alive_count == 11

    tl = d146["tactical"]["hp_timeline"]
    ally_respawn_jumps = sum(1 for i in range(1, len(tl)) if tl[i][1] - tl[i - 1][1] > 5.0)
    enemy_respawn_jumps = sum(1 for i in range(1, len(tl)) if tl[i][2] - tl[i - 1][2] > 5.0)
    assert ally_respawn_jumps >= 5
    assert enemy_respawn_jumps >= 5
    assert tl[-1][1] > 50.0


def test_potential_damage_agro_fusion_129():
    """P1: Recorder potential damage fuses 0x22 potential with Agro stream (ASW depth charges)."""
    d129 = parse_replay_report(_require_replay("129.wowsreplay"))
    assert d129["has_post_battle"] is True
    owner_row = next(p for p in d129["players"] if p["is_owner"])
    assert d129["owner"]["agro_dmg"] >= 75500
    assert owner_row["potential_damage"] == d129["owner"]["agro_dmg"]


def test_raw_xp_fallback_when_all_base_xp_zero(tmp_path):
    """P1: When all base_xp == 0 and raw_xp > 0 (e.g. 1471-1), scoreboard falls back to raw_xp."""
    d1471 = parse_replay_report(_require_replay("1471-1.wowsreplay"))
    assert d1471["has_post_battle"] is True
    assert d1471["use_raw_xp_fallback"] is True
    assert max(p["base_xp"] for p in d1471["players"]) == 0
    assert max(p["raw_xp"] for p in d1471["players"]) > 0

    out_png = str(tmp_path / "raw_xp_1471.png")
    render_battle_report_card(d1471, out_png)
    assert os.path.exists(out_png)


def test_quick_cmd_cap_snapshot_at_cmd_time_1590():
    """P1: Cap quick commands decode against control-point ownership at cmd_t, not match end."""
    d1590 = parse_replay_report(_require_replay("1590.wowsreplay"))
    cap_cmds = [
        c["message"]
        for c in d1590["chat"]
        if c.get("is_quick_cmd") and ("A 点" in c["message"])
    ]
    assert len(cap_cmds) == 5
    assert all(msg == "防守 A 点！" for msg in cap_cmds)


@pytest.mark.unit
def test_legacy5_quick_command_decoding_and_guards():
    """P0: decode_quick_command handles legacy5 tuples, rejects oversized bytes and raw ints."""
    ally_ship = SimpleNamespace(
        id=101, ship_id=1001, ship_params_id=42, name="AllyPlayer", team_id=0
    )
    enemy_ship = SimpleNamespace(
        id=202, ship_id=2002, ship_params_id=99, name="EnemyPlayer", team_id=1
    )
    players = {101: ally_ship, 202: enemy_ship}
    ships_by_id = {1001: ally_ship, 2002: enemy_ship}
    ships_dict = {
        42: {"name": "DES MOINES", "level": 10},
        99: {"name": "YAMATO", "level": 10},
    }
    manifest = (760, 1600, 0.475)
    cps = {
        0: SimpleNamespace(team_id=0),
        1: SimpleNamespace(team_id=1),
    }

    # Sector ping (top-down 0..1600 coords -> A6)
    assert (
        decode_quick_command(
            ("legacy5", False, 18, 32, 918),
            players,
            ships_by_id,
            map_manifest=manifest,
            ships_dict=ships_dict,
            sender_team_id=0,
        )
        == "注意扇区 [A6]"
    )
    # Cap defend vs capture based on snapshot
    assert (
        decode_quick_command(
            ("legacy5", False, 2, 11, 0),
            players,
            ships_by_id,
            ships_dict=ships_dict,
            sender_team_id=0,
            control_points=cps,
        )
        == "防守 A 点！"
    )
    assert (
        decode_quick_command(
            ("legacy5", False, 2, 11, 1),
            players,
            ships_by_id,
            ships_dict=ships_dict,
            sender_team_id=0,
            control_points=cps,
        )
        == "占领 B 点！"
    )
    # Target ship focus fire vs protect ally
    assert (
        decode_quick_command(
            ("legacy5", False, 2, 0, 202),
            players,
            ships_by_id,
            ships_dict=ships_dict,
            sender_team_id=0,
        )
        == "优先攻击目标：[X YAMATO]"
    )
    assert (
        decode_quick_command(
            ("legacy5", False, 2, 0, 101),
            players,
            ships_by_id,
            ships_dict=ships_dict,
            sender_team_id=0,
        )
        == "保护友军目标：[X DES MOINES]"
    )
    # Sub-flag AA support & hydro
    assert (
        decode_quick_command(("legacy5", True, 7, 100, 0), players, ships_by_id)
        == "请求防空火力支援！"
    )
    assert (
        decode_quick_command(("legacy5", False, 16, 100, 0), players, ships_by_id)
        == "正在使用对海搜索！"
    )
    # Defensive guards: int never triggers bytes(int) OOM, and >64B payload safely falls back
    assert decode_quick_command(403119470, players, ships_by_id) == "发送了战术无线电指令"
    assert decode_quick_command(b"\x05" * 65, players, ships_by_id) == "发送了战术无线电指令"
    assert decode_quick_command(b"\x05\x00\x00", players, ships_by_id) == "收到！"


@pytest.mark.unit
def test_const_and_report_truth_tables_and_post_battle_accessor():
    """Verify const.py ground truth, report truth tables, and PostBattleAccessor safety."""
    assert const.MAP_NAMES["28_naval_mission"] == "Tears of the Desert"
    assert const.MAP_NAMES["41_Conquest"] == "Trident"
    assert const.MAP_NAMES["53_Shoreside"] == "Northern Waters"
    assert const.MAP_NAMES["56_AngelWings"] == "Sunset Isles"
    assert const.MAP_NAMES["r01_military_navigation"] == "Riposte"
    assert const.MAP_NAMES["e01_Jacuzzi"] == "Hot Tub"
    assert const.MAP_NAMES["e13_Space_1_Defence"] == "Planet Vulcan"

    assert const.DEATH_TYPES[29]["name"] == "DBOMB_MINE"
    assert const.DEATH_TYPES[29]["icon"] == "icon_frag_naval_mine"
    assert const.DEATH_TYPES[34]["name"] == "PHOTON_TORPEDO"
    assert const.DEATH_TYPES[35]["name"] == "MISSILE"
    assert const.DEATH_TYPES[35]["icon"] == "icon_frag_missile"

    for rid in (46, 47, 48, 49, 50, 51, 52, 53, 55):
        assert rid in const.RIBBON_SOLO_MAP
    for wid in (58, 59, 60, 63, 64, 65, 70, 79, 82, 83):
        assert wid in const.WEAPON_CATEGORY_MAP

    assert _resolve_map_title("41_Conquest") == "三叉戟"
    assert _resolve_map_title("52_Britain") == "阿尔法冲撞区"
    assert MAP_NAMES["e01_Jacuzzi"] == "浴缸"
    assert MAP_NAMES["e13_Space_1_Defence"] == "瓦肯行星"
    assert _resolve_achievement_title("WITHERING") == "天灾人祸"
    assert _resolve_achievement_title("MAIN_CALIBER") == "重创"
    assert _resolve_achievement_title("WARRIOR") == "海怪出没！"
    assert _resolve_achievement_title("SUPPORT") == "支援"
    assert _resolve_achievement_title("HEADBUTT") == "不死鸟"
    assert _resolve_achievement_title("UNSINKABLE") == "永不沉没"
    assert _resolve_achievement_title("ONE_SOLDIER_IN_THE_FIELD") == "以一当十"
    for fake_key in (
        "CONFEDERATE",
        "DIE_HARD",
        "FIRESHOW",
        "HIGH_CALIBER",
        "KRAKEN",
        "SOLO_WARRIOR",
        "TORPEDOPROOF",
    ):
        assert fake_key not in ACHIEVEMENT_NAMES

    for sc_key in (
        "1_defence_west",
        "pcve019_first_april",
        "pcvo004_op_01_04_s02_naval_defense_high_lvl",
        "pcvo004_op_01_04_s02_naval_defense_high_lvl_flagships_random",
        "pcvo010_op_09_s09_lepve_high_lvl",
        "ww2_operation_1_67lvl",
        "ww2_operation_3_9lvl",
    ):
        assert sc_key in SCENARIO_NAMES
        assert _resolve_scenario_title(sc_key) == SCENARIO_NAMES[sc_key]

    # PostBattleAccessor tolerates malformed/truncated rows without IndexError/TypeError
    bad_accessor = PostBattleAccessor(
        {
            "commonList": [0, 1],
            "playersPublicInfo": {"0": [123, "ShortRow", {}]},
        }
    )
    assert bad_accessor.common_result() == (None, None, None)
    by_dbid, _, _ = bad_accessor.extract_player_stats(
        owner_dbid=123,
        owner_ribbons_raw={},
        owner_total_dmg_pre=0.0,
        raw_planes_by_dbid={},
        translate_fn=lambda s: s,
    )
    assert by_dbid[123]["damage"] == 0
    assert by_dbid[123]["is_alive_end"] is None


@pytest.mark.unit
def test_s3_58_versions_json_restoration_and_resman_features():
    """Verify all 58 versions x 9 S3 JSONs restore cleanly, plus resman caches & fallbacks."""
    versions_root = Path(__file__).resolve().parents[1] / "src" / "renderer" / "versions"
    versioned_dirs = sorted(
        [
            p.name
            for p in versions_root.iterdir()
            if p.is_dir() and (p / "resources").is_dir()
        ],
        key=lambda v: tuple(int(x) for x in v.split("_")),
    )
    # 57 versioned resource dirs (0_11_7..15_11_0) + base 0_11_6 (served from renderer/resources)
    assert len(versioned_dirs) == 57
    versions = ["0_11_6", *versioned_dirs]
    assert len(versions) == 58

    json_names = (
        "abilities.json",
        "achievements.json",
        "buildings.json",
        "exteriors.json",
        "modernizations.json",
        "planes.json",
        "projectiles.json",
        "ships.json",
        "units.json",
    )

    # Confirm no leftover plaintext versioned .json files and keyframes/deltas exist
    for keyframe_ver in ("12_0_0", "13_0_0", "14_0_0", "15_0_0"):
        assert (versions_root / keyframe_ver / "resources" / "ships.json.gz").is_file()
    assert (versions_root / "15_11_0" / "resources" / "ships.delta.json.gz").is_file()

    # Load all 58 x 9 JSONs via ResourceManager and verify structural integrity + int keys
    for ver in versions:
        rm = ResourceManager(ver)
        for fn in json_names:
            data = rm.load_json(fn)
            assert isinstance(data, dict) and len(data) > 0, f"Empty/invalid {ver}/{fn}"
        ships = rm.load_json("ships.json")
        assert any(isinstance(k, int) for k in ships)

    # Verify delta patch supports add, modify, nested modify, and {"__del__": True} deletion
    base = {"1": {"name": "Old", "hp": 100}, "2": {"name": "Keep"}, "3": {"name": "Remove"}}
    patch = {
        "1": {"name": "New"},
        "3": {"__del__": True},
        "4": {"name": "Added"},
    }
    _apply_json_patch_inplace(base, patch)
    assert base == {"1": {"name": "New", "hp": 100}, "2": {"name": "Keep"}, "4": {"name": "Added"}}

    # Verify resman bounded _cache, _raw_cache decode reuse, load_image_fallback, load_font_for_lang
    rm = ResourceManager("15_11_0", cache_maxlen=3)
    img1 = rm.load_image("frags.png", path="frag_icons", size=(20, 20))
    img2 = rm.load_image("frags.png", path="frag_icons", size=(24, 24))
    img3 = rm.load_image("frags.png", path="frag_icons", size=(28, 28))
    img4 = rm.load_image("frags.png", path="frag_icons", size=(32, 32))
    assert img1.size == (20, 20)
    assert img2.size == (24, 24)
    assert img3.size == (28, 28)
    assert img4.size == (32, 32)
    assert len(rm._raw_cache) == 1  # Same PNG decoded only once!
    assert len(rm._cache) == 3  # Bounded LRU eviction enforced!

    fb_img = rm.load_image_fallback(["nonexistent_icon_xyz.png", "frags.png"], path="frag_icons")
    assert fb_img is not None
    assert rm.load_image_fallback(["missing_a.png", "missing_b.png"], path="frag_icons") is None

    assert rm.load_font_for_lang("zh", 14) is rm.load_font("warhelios_bold_zh.ttf", size=14)
    assert rm.load_font_for_lang("ja", 14) is rm.load_font("warhelios_bold_jp.ttf", size=14)
    assert rm.load_font_for_lang("ko", 14) is rm.load_font("warhelios_bold_ko.ttf", size=14)
    assert rm.load_font_for_lang("en", 14) is rm.load_default_font(size=14)

    # Verify gzipped keyframe deterministic integrity
    gz_ships = versions_root / "15_0_0" / "resources" / "ships.json.gz"
    with gzip.open(gz_ships, "rt", encoding="utf-8") as fp:
        raw_15_0 = json.load(fp)
    assert isinstance(raw_15_0, dict) and len(raw_15_0) > 500


@pytest.mark.unit
def test_single_pass_chat_layout_base_flags_and_achievement_overflow(tmp_path, monkeypatch):
    """Verify ChatLayoutPlan runs once per render, base flag (type=5) & +N overflows render."""
    from renderer.report import renderer as renderer_mod
    from renderer.report.cards import chat as chat_card

    calls = {"n": 0}
    orig_compute = chat_card.compute_chat_layout

    def _counted_compute(*args, **kwargs):
        calls["n"] += 1
        return orig_compute(*args, **kwargs)

    monkeypatch.setattr(renderer_mod, "compute_chat_layout", _counted_compute)
    monkeypatch.setattr(chat_card, "compute_chat_layout", _counted_compute)

    many_achs = [(i, f"ACH_TEST_{i}", 2 if i == 0 else 1) for i in range(20)]
    many_ribbons = {k: i + 1 for i, k in enumerate(report.RIBBON_ORDER[:20])}
    synth = {
        "lang": "zh",
        "map_code": "00_CO_ocean",
        "map_title": "大洋",
        "scenario_title": "标准战斗",
        "game_type_title": "随机战",
        "date_time": "2026年12月22日 12:00:00",
        "client_version": "15.11.0",
        "game_version": "15_11_0",
        "duration_sec": 600,
        "is_victory": True,
        "is_draw": False,
        "is_unfinished": False,
        "victory_type": 2,
        "finish_reason": "占领基地获胜",
        "win_score": 1000,
        "final_score": {0: 850, 1: 420},
        "has_post_battle": True,
        "use_raw_xp_fallback": False,
        "team_division_counts": {0: 1, 2: 1},
        "owner": {
            "name": "Owner",
            "clan": "CLN",
            "clan_color": 0x4CE8AA,
            "ship_name": "YAMATO",
            "species": "Battleship",
            "level": 10,
            "nation": "Japan",
            "team_id": 0,
            "total_dmg": 150000.0,
            "base_xp": 2100,
            "raw_xp": 1400,
            "spot_dmg": 40000,
            "agro_dmg": 1800000,
            "frags": 3,
            "planes_killed": 12,
            "damage_breakdown": {},
            "damage_breakdown_agg": [("主炮", 150000.0)],
            "ribbons": many_ribbons,
            "main_caliber_details": {"贯穿": 45},
            "achievements": many_achs,
            "is_sunk": False,
            "killer_name": "",
            "division_num": 1,
            "division_members": ["Owner", "Mate1"],
            "is_division_leader": True,
        },
        "players": [
            {
                "player_id": 1,
                "ship_id": 101,
                "name": "Owner",
                "clan": "CLN",
                "clan_color": 0x4CE8AA,
                "team_id": 0,
                "is_owner": True,
                "ship_name": "YAMATO",
                "species": "Battleship",
                "level": 10,
                "frags": 3,
                "planes_killed": 12,
                "damage_dealt": 150000.0,
                "damage_taken": 50000.0,
                "base_xp": 2100,
                "raw_xp": 1400,
                "spotting_damage": 40000,
                "potential_damage": 1800000,
                "survival_sec": 600.0,
                "is_sunk": False,
                "killer_name": "",
                "killer_ship_name": "",
                "division_num": 1,
                "division_raw_id": 9,
                "is_owner_division": True,
                "is_division_leader": True,
                "division_members": ["Owner", "Mate1"],
                "achievements": many_achs[:6],
            },
            {
                "player_id": 2,
                "ship_id": 202,
                "name": "EnemyOne",
                "clan": "",
                "clan_color": 0,
                "team_id": 2,
                "is_owner": False,
                "ship_name": "MONTANA",
                "species": "Battleship",
                "level": 10,
                "frags": 0,
                "planes_killed": 0,
                "damage_dealt": 60000.0,
                "damage_taken": 96300.0,
                "base_xp": 800,
                "raw_xp": 800,
                "spotting_damage": 0,
                "potential_damage": 500000,
                "survival_sec": 400.0,
                "is_sunk": True,
                "killer_name": "Owner",
                "killer_ship_name": "YAMATO",
                "division_num": 1,
                "division_raw_id": 10,
                "is_owner_division": False,
                "is_division_leader": True,
                "division_members": ["EnemyOne", "EnemyTwo"],
                "achievements": [],
            },
        ],
        "chat": [
            {
                "time_sec": 30,
                "player_id": 1,
                "player_name": "Owner",
                "ship_name": "YAMATO",
                "clan": "CLN",
                "clan_color": 0x4CE8AA,
                "team_id": 0,
                "namespace": "battle_team",
                "message": "防守基地！",
                "is_quick_cmd": False,
            }
        ],
        "tactical": {
            "map_manifest": (760, 1200, 760 / 1200),
            "control_points": [
                {
                    "index": 0,
                    "x": -200,
                    "y": -200,
                    "radius": 80,
                    "relation": 0,
                    "type": 5,
                    "is_visible": True,
                },
                {
                    "index": 1,
                    "x": 200,
                    "y": 200,
                    "radius": 80,
                    "relation": 1,
                    "type": 5,
                    "is_visible": True,
                },
            ],
            "owner_track": [(0, -200, -200), (600, 0, 0)],
            "ally_tracks": [],
            "enemy_tracks": [],
            "sunk_markers": [],
            "hp_timeline": [(0, 100.0, 100.0), (600, 80.0, 0.0)],
            "hp_frags": [],
            "ally_alive_end": 1,
            "enemy_alive_end": 0,
        },
    }
    out_png = str(tmp_path / "synth_flag_overflow.png")
    render_battle_report_card(synth, out_png)
    assert calls["n"] == 1
    with Image.open(out_png) as im:
        assert im.mode == "RGB"
        assert im.width == 2400


def test_four_languages_render_1511_and_hero_metrics(tmp_path):
    """Wave 2B: zh/en/ja/ko rendering on 1511 + Hero multi-dim metrics & dual-layer timeline."""
    r1511 = _require_replay("1511.wowsreplay")
    with open(r1511, "rb") as fp:
        info = ReplayParser(fp).get_info()

    expected_map_titles = {
        "zh": "大西洋",
        "en": "The Atlantic",
        "ja": "大西洋",
        "ko": "대서양",
    }
    expected_quick_substr = {
        "zh": "注意扇区",
        "en": "Attention to sector",
        "ja": "セクター",
        "ko": "구역",
    }

    for lang in ("zh", "en", "ja", "ko"):
        opts = report.ReportOptions(lang=lang)
        data = parse_replay_report(r1511, replay_info=info, options=opts)
        assert data["lang"] == lang
        assert data["map_title"] == expected_map_titles[lang]
        assert data["operation"]["is_operation"] is False

        # Hero multi-dimensional efficiency metrics verified against 1511 0x22 data
        ow = data["owner"]
        assert ow["distance_km"] == pytest.approx(20.8, abs=0.2)
        assert ow["main_shots"] == 96
        assert ow["main_hits"] == 41
        assert ow["main_hit_rate"] == pytest.approx(42.7, abs=0.2)
        assert ow["has_cap_def_stats"] is True
        assert ow["capture_points"] == 0
        assert ow["defense_points"] == 0
        assert ow["spotted_count"] == 1
        pen_map = {item["key"]: item["count"] for item in ow["main_caliber_penetration"]}
        assert pen_map == {
            "penetration": 14,
            "overpenetration": 16,
            "ricochet": 10,
            "non_penetration": 1,
        }

        # Dual-layer timeline data populated
        tac = data["tactical"]
        assert len(tac["score_timeline"]) > 50
        assert len(tac["owner_dmg_timeline"]) > 100
        assert tac["owner_dmg_timeline"][-1][1] == pytest.approx(75863.0, abs=2.0)
        assert len(tac["cap_flips"]) >= 3

        quick_msgs = [c["message"] for c in data["chat"] if c.get("is_quick_cmd")]
        assert any(expected_quick_substr[lang] in m for m in quick_msgs)

        out_png = str(tmp_path / f"1511_{lang}.png")
        render_battle_report_card(data, out_png, options=opts)
        with Image.open(out_png) as im:
            assert im.mode == "RGB"
            assert im.width == 2400
            assert im.height > 2400


def test_operation_star_header_compact_ops_and_armsrace_exclusion(tmp_path):
    """Wave 2B: Operation star header + tasks card + --compact-ops compression & ArmsRace guard."""
    r_op = _require_replay("1410_operation.wowsreplay")
    with open(r_op, "rb") as fp:
        info_op = ReplayParser(fp).get_info()

    data_full = parse_replay_report(
        r_op, replay_info=info_op, options=report.ReportOptions(lang="zh", compact_ops=False)
    )
    op = data_full["operation"]
    assert op["is_operation"] is True
    assert op["stars"] == 0  # Defeat -> 0 gold stars
    assert op["primary_total"] == 3
    assert op["secondary_total"] == 5
    assert op["secondary_done"] == 3
    assert len(op["tasks"]) == 8
    assert data_full["owner"]["capture_points"] == 5
    assert data_full["owner"]["defense_points"] == 0
    assert len(data_full["owner"]["sunk_targets"]) >= 5

    full_png = str(tmp_path / "op_full.png")
    compact_png = str(tmp_path / "op_compact.png")
    render_battle_report_card(data_full, full_png, compact_ops=False)
    render_battle_report_card(data_full, compact_png, compact_ops=True)

    with Image.open(full_png) as im_full, Image.open(compact_png) as im_compact:
        assert im_full.mode == "RGB" and im_compact.mode == "RGB"
        assert im_full.width == 2400 and im_compact.width == 2400
        assert im_full.height > 5500
        assert im_compact.height < 3200
        assert im_full.height - im_compact.height > 2500

    # Victory Operation (148) earns 5/5 gold stars and compresses significantly
    r148 = _require_replay("148.wowsreplay")
    with open(r148, "rb") as fp:
        info_148 = ReplayParser(fp).get_info()
    d148 = parse_replay_report(
        r148, replay_info=info_148, options=report.ReportOptions(lang="en", compact_ops=True)
    )
    assert d148["is_victory"] is True
    assert d148["operation"]["is_operation"] is True
    assert d148["operation"]["stars"] == 5
    assert d148["owner"]["capture_points"] == 6
    out_148 = str(tmp_path / "op_148_compact.png")
    generate_battle_report(
        r148,
        out_148,
        replay_info=info_148,
        options=report.ReportOptions(lang="en"),
        compact_ops=True,
    )
    with Image.open(out_148) as im_148:
        assert im_148.mode == "RGB" and im_148.width == 2400 and im_148.height < 3000

    # Arms Race (125.wowsreplay) must NOT trigger Operation mode despite hidden['tasks']
    r125 = _require_replay("125.wowsreplay")
    d125 = parse_replay_report(r125)
    assert d125["operation"]["is_operation"] is False


def test_anon_global_privacy_redaction_and_keep_self(tmp_path):
    """Wave 2B: --anon redacts Hero, scoreboard, division mates, killers, chat, and DBIDs."""
    r148 = _require_replay("148.wowsreplay")
    with open(r148, "rb") as fp:
        info_148 = ReplayParser(fp).get_info()

    real_data = parse_replay_report(r148, replay_info=info_148)
    anon_data = parse_replay_report(
        r148,
        replay_info=info_148,
        options=report.ReportOptions(lang="en", anon=True, anon_keep_self=False),
    )
    keep_self_data = parse_replay_report(
        r148,
        replay_info=info_148,
        options=report.ReportOptions(lang="en", anon=True, anon_keep_self=True),
    )

    real_humans = [p for p in real_data["players"] if not p["is_bot"]]
    real_names = {p["name"] for p in real_humans if p["name"]}
    real_clans = {p["clan"] for p in real_humans if p["clan"]}
    assert real_data["owner"]["name"] in real_names
    assert len(real_data["owner"]["division_members"]) >= 2

    # Zero real human names or clans leaked anywhere in anon_data
    ow_a = anon_data["owner"]
    assert ow_a["name"].startswith("Player ")
    assert ow_a["name"] not in real_names
    assert ow_a["clan"] == "#" * len(real_data["owner"]["clan"])
    assert ow_a["account_db_id"] == 0
    assert ow_a["clan_id"] == 0
    for mate in ow_a["division_members"]:
        assert mate.startswith("Player ")
        assert mate not in real_names

    for p in anon_data["players"]:
        if not p["is_bot"]:
            assert p["name"].startswith("Player ")
            assert p["name"] not in real_names
            assert p["account_db_id"] == 0
            assert p["clan_id"] == 0
            if p["clan"]:
                assert set(p["clan"]) == {"#"}
                assert p["clan"] not in real_clans
        if p["killer_name"]:
            assert p["killer_name"] not in real_names
        for dm in p["division_members"]:
            assert dm not in real_names

    for msg in anon_data["chat"]:
        assert msg["player_name"] not in real_names
        if msg["clan"]:
            assert set(msg["clan"]) == {"#"}
            assert msg["clan"] not in real_clans
        for rn in real_names:
            if len(rn) >= 3:
                assert rn.lower() not in msg["message"].lower()

    # --anon-keep-self preserves only owner's identity while redacting division mates & others
    ow_ks = keep_self_data["owner"]
    assert ow_ks["name"] == real_data["owner"]["name"]
    assert ow_ks["clan"] == real_data["owner"]["clan"]
    assert ow_ks["account_db_id"] == real_data["owner"]["account_db_id"]
    other_mates = [m for m in ow_ks["division_members"] if m != ow_ks["name"]]
    assert other_mates and all(m.startswith("Player ") for m in other_mates)

    out_anon = str(tmp_path / "anon_148.png")
    render_battle_report_card(anon_data, out_anon, compact_ops=True)
    with Image.open(out_anon) as im:
        assert im.mode == "RGB" and im.width == 2400


@pytest.mark.unit
def test_dual_layer_timeline_helpers_and_unique_triggers_hook(tmp_path):
    """Wave 2B: verify HP_CARD_H==390, >=28px event scheduler, 60s DPM buckets & Wave 2C hook."""
    from renderer.report.cards.timeline import (
        _compute_60s_buckets,
        _schedule_non_overlapping_events,
    )
    from renderer.report.extractor import _collect_owner_unique_triggers
    from renderer.report.theme import CHAT_MIN_H, HP_CARD_H, LEFT_CARD_H

    assert HP_CARD_H == 390
    assert HP_CARD_H + 18 + CHAT_MIN_H == LEFT_CARD_H

    # Event anti-overlap spacing >= 28px prefers higher priority events
    scheduled = _schedule_non_overlapping_events(
        [
            {"kind": "cap", "x": 100, "priority": 70},
            {"kind": "ach", "x": 112, "priority": 100},
            {"kind": "fb", "x": 125, "priority": 90},
            {"kind": "cap", "x": 145, "priority": 70},
        ],
        min_gap=28,
    )
    assert [e["kind"] for e in scheduled] == ["ach", "cap"]
    assert scheduled[1]["x"] - scheduled[0]["x"] >= 28

    # 60s DPM buckets
    buckets = _compute_60s_buckets(
        [(0, 0.0), (60, 30000.0), (120, 120000.0), (180, 150000.0)], 0, 180
    )
    assert len(buckets) == 3
    assert buckets[1][2] == pytest.approx(90000.0)
    assert buckets[1][3] == pytest.approx(90000.0)

    # Wave 2C evt_unique_triggers hook: missing attribute is a silent no-op; present triggers parse
    out_empty: list = []
    _collect_owner_unique_triggers(SimpleNamespace(), 10, {1, 2}, out_empty)
    assert out_empty == []

    out_hit: list = []
    _collect_owner_unique_triggers(
        SimpleNamespace(evt_unique_triggers=((1, 4278190080), (999, 111))),
        120,
        {1, 2},
        out_hit,
    )
    assert out_hit == [{"time_sec": 120, "skill_id": 4278190080}]

    # Real Wave 2C UniqueTrigger NamedTuple & EN talent-star glyph fallback
    from renderer.data import UniqueTrigger
    from renderer.report.cards.timeline import render_hp_timeline_card
    from renderer.report.theme import ReportAssets

    out_ut: list = []
    _collect_owner_unique_triggers(
        SimpleNamespace(
            evt_unique_triggers=(
                UniqueTrigger(vehicle_id=2, skill_id="UniqueSkillTriggerHealth1", sort_index=1),
                UniqueTrigger(vehicle_id=999, skill_id="Other", sort_index=0),
            )
        ),
        225,
        {1, 2},
        out_ut,
    )
    assert out_ut == [{"time_sec": 225, "skill_id": "UniqueSkillTriggerHealth1"}]

    en_assets = ReportAssets(ResourceManager("15_11_0"), lang="en")
    f_star = en_assets.font(10, "★")
    assert f_star.getbbox("★") != f_star.getbbox("\ufffd")
    canvas = Image.new("RGBA", (1100, HP_CARD_H + 20), (14, 24, 36, 255))
    render_hp_timeline_card(
        canvas,
        10,
        10,
        1080,
        HP_CARD_H,
        {
            "lang": "en",
            "win_score": 1000,
            "tactical": {
                "hp_timeline": [(0, 100.0, 100.0), (225, 72.0, 61.0), (450, 50.0, 20.0)],
                "score_timeline": [(0, 300, 300), (225, 550, 420), (450, 900, 510)],
                "owner_dmg_timeline": [(0, 0.0), (225, 45000.0), (450, 98000.0)],
                "owner_unique_triggers": out_ut,
                "ally_alive_end": 8,
                "enemy_alive_end": 4,
            },
        },
        en_assets,
    )


@pytest.mark.unit
def test_main_caliber_penetration_ribbon_id_mapping():
    """Verify exact WoWS ribbon IDs: 14=overpen, 15=pen, 16=shatter, 17=ricochet, 28=non_pen."""
    from renderer.report.extractor import _extract_owner_ribbons

    # Okinawa 15.11.0 real owner ribbon counts
    ribbons, details, pen = _extract_owner_ribbons(
        {8: 2, 14: 5, 15: 138, 16: 36, 17: 3, 28: 3},
        lang="zh",
    )
    assert ribbons["citadel"] == 2
    assert ribbons["main_caliber"] == 185
    pen_map = {item["key"]: item["count"] for item in pen}
    assert pen_map == {
        "citadel": 2,
        "penetration": 138,
        "overpenetration": 5,
        "ricochet": 3,
        "shatter": 36,
        "non_penetration": 3,
    }
    assert details == {
        "过穿": 5,
        "贯穿": 138,
        "碎弹": 36,
        "跳弹": 3,
        "未穿": 3,
    }

    # Togasa Land of Fire 15.11.0 real owner ribbon counts
    ribbons2, _, pen2 = _extract_owner_ribbons({14: 3, 15: 53, 16: 26, 28: 1}, lang="zh")
    assert ribbons2["main_caliber"] == 83
    assert {item["key"]: item["count"] for item in pen2} == {
        "penetration": 53,
        "overpenetration": 3,
        "shatter": 26,
        "non_penetration": 1,
    }
