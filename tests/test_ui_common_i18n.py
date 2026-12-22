from __future__ import annotations

from dataclasses import dataclass
from unittest.mock import patch

import pytest
from PIL import Image, ImageFont

import render as render_shim
from renderer import cli, i18n, ui_common
from renderer.data import BattleResult, Events, PlayerInfo, ReplayData, Score, Vehicle
from renderer.layers.health import LayerHealthBase
from renderer.layers.score import LayerScoreBase
from renderer.render import Renderer
from renderer.resman import ResourceManager
from renderer.utils import getEquidistantPoints


@dataclass
class _StubPlayer:
    id: int
    ship_id: int
    name: str
    clan_tag: str = ""
    relation: int = 0
    is_bot: bool = False


def _load_test_font(size: int = 16) -> ImageFont.FreeTypeFont:
    resman = ResourceManager("15_11_0")
    return resman.load_font("warhelios_bold_zh.ttf", size=size)


@pytest.mark.unit
def test_anonymizer_deterministic_and_privacy_controls():
    players = {
        30: _StubPlayer(id=30, ship_id=300, name="AlphaAce", clan_tag="CLAN", relation=0),
        10: _StubPlayer(id=10, ship_id=100, name="OwnerSelf", clan_tag="OWN", relation=-1),
        20: _StubPlayer(
            id=20, ship_id=200, name=":BotYamato:", clan_tag="", relation=1, is_bot=True
        ),
        40: _StubPlayer(id=40, ship_id=400, name="海上提督", clan_tag="CN", relation=1),
        50: _StubPlayer(id=50, ship_id=500, name="gg", clan_tag="", relation=1),
    }

    # Default --anon redacts everyone (including owner) except bots
    anon = ui_common.Anonymizer(players, enabled=True)
    assert anon.player_name(10) == "Player 1"
    assert anon.player_name(20) == ":BotYamato:"  # Bot preserved
    assert anon.player_name(30) == "Player 2"
    assert anon.player_name(40) == "Player 3"
    assert anon.player_name(50) == "Player 4"
    assert anon.name_by_ship_id(300) == "Player 2"
    assert anon.name_by_ship_id(999, fallback="N/A") == "N/A"
    assert anon.clan_tag("CLAN", player_id=30) == "####"
    assert anon.clan_tag("OWN", player_id=10) == "###"
    assert anon.clan_tag("", player_id=10) == ""
    assert anon.sanitize_account_id(123456, player_id=10) == 0
    assert anon.sanitize_clan_id(789, player_id=30) == 0

    # Chat sanitization replaces >=3-char player names case-insensitively, spares short names & bots
    sanitized = anon.sanitize_chat_text(
        "Nice shot alphaace and 海上提督, gg! Also AlphaAcePlus stays."
    )
    assert "Player 2" in sanitized
    assert "Player 3" in sanitized
    assert "alphaace" not in sanitized.lower().replace("alphaaceplus", "")
    assert "gg!" in sanitized  # <3 char name not blindly mangled
    assert "AlphaAcePlus" in sanitized  # ASCII word boundary respected

    # --anon-keep-self keeps owner real name/clan/ids without renumbering others
    anon_self = ui_common.Anonymizer(players, enabled=True, keep_self=True)
    assert anon_self.player_name(10) == "OwnerSelf"
    assert anon_self.player_name(30) == "Player 2"
    assert anon_self.clan_tag("OWN", player_id=10) == "OWN"
    assert anon_self.clan_tag("CLAN", player_id=30) == "####"
    assert anon_self.sanitize_account_id(123456, player_id=10) == 123456
    assert anon_self.sanitize_account_id(123456, player_id=30) == 0

    # Disabled passes through unchanged
    off = ui_common.Anonymizer(players, enabled=False)
    assert off.player_name(10) == "OwnerSelf"
    assert off.clan_tag("CLAN", player_id=30) == "CLAN"
    assert off.sanitize_chat_text("Hello AlphaAce") == "Hello AlphaAce"
    assert off.usernames_map()[30] == "AlphaAce"


@pytest.mark.unit
def test_draw_rounded_rect_aa_9slice_and_narrow_fallback():
    ui_common.clear_ui_caches()

    # Large card -> 9-slice cache path
    canvas = Image.new("RGBA", (240, 160), (10, 15, 25, 255))
    ui_common.draw_rounded_rect_aa(
        canvas,
        (10, 10, 230, 150),
        radius=12,
        fill=(24, 36, 52, 235),
        outline=(72, 188, 236, 255),
        width=2,
    )
    # Center interior matches blended fill, outer corner pixel stays background
    assert canvas.getpixel((120, 80))[:3] != (10, 15, 25)
    assert canvas.getpixel((10, 10))[:3] == (10, 15, 25)
    hits_before = ui_common._build_9slice_tiles.cache_info().hits
    ui_common.draw_rounded_rect_aa(
        canvas,
        (20, 20, 200, 140),
        radius=12,
        fill=(24, 36, 52, 235),
        outline=(72, 188, 236, 255),
        width=2,
    )
    assert ui_common._build_9slice_tiles.cache_info().hits == hits_before + 1

    # Selective corners & narrow accent stripe (8x52) + RGB destination
    rgb_canvas = Image.new("RGB", (120, 80), (0, 0, 0))
    ui_common.draw_rounded_rect_aa(
        rgb_canvas,
        (10, 10, 18, 62),
        radius=12,
        fill=(0, 206, 201, 255),
        corners=(True, False, False, False),
    )
    assert rgb_canvas.getpixel((14, 40)) == (0, 206, 201)

    # Zero-area guard does not raise
    ui_common.draw_rounded_rect_aa(canvas, (10, 10, 10, 50), radius=8, fill="#ffffff")

    # Partial adjacent rounded corners on narrow horizontal/vertical bars (Pillow 10-12 regression)
    narrow_canvas = Image.new("RGBA", (120, 120), (10, 15, 25, 255))
    for corners in (
        (True, False, False, True),
        (False, True, True, False),
        (True, True, False, False),
        (False, False, True, True),
    ):
        for box in ((10, 10, 90, 26), (10, 10, 26, 90), (10, 10, 16, 16)):
            for outline in (None, (72, 188, 236, 255)):
                ui_common.draw_rounded_rect_aa(
                    narrow_canvas,
                    box,
                    radius=10,
                    fill=(24, 36, 52, 235),
                    outline=outline,
                    width=2,
                    corners=corners,
                )


@pytest.mark.unit
def test_text_fitting_wrapping_and_coords():
    font = _load_test_font(16)
    short = "Yamato"
    assert ui_common.fit_text_ellipsis(short, font, 300) == short
    truncated = ui_common.fit_text_ellipsis("Super Long Battleship Name 1945", font, 90)
    assert truncated.endswith("...")
    assert ui_common.text_width(truncated, font) <= 90
    assert ui_common.fit_text_ellipsis("abc", font, 0) == ""

    lines = ui_common.wrap_text_two_lines(
        "Close Quarters Expert Medal Title That Wraps Cleanly", font, 140
    )
    assert len(lines) == 2
    assert ui_common.text_width(lines[0], font) <= 140
    assert ui_common.text_width(lines[1], font) <= 140
    assert ui_common.wrap_text_two_lines("   ", font, 100) == [""]

    assert ui_common.unpack_color(0xFF4CE8AA) == (0x4C, 0xE8, 0xAA)
    assert ui_common.unpack_color(0) == (235, 240, 245)
    assert ui_common.unpack_color(None, default=(1, 2, 3)) == (1, 2, 3)

    manifest = (760, 1600, 0.475)
    assert ui_common.world_to_map_xy(0.0, 0.0, manifest, map_size=720) == pytest.approx(
        (360.0, 360.0)
    )
    px, py = ui_common.world_to_map_xy(200.0, 200.0, manifest, map_size=760)
    assert px > 380.0 and py < 380.0

    assert ui_common.world_to_grid(-790.0, 790.0, manifest) == "A1"
    assert ui_common.world_to_grid(790.0, -790.0, manifest) == "J10"
    assert ui_common.world_to_grid(12.3, -45.6, None) == "12, -46"


@pytest.mark.unit
def test_load_tinted_ship_icon():
    icon = ui_common.load_tinted_ship_icon("Destroyer", (0, 235, 255), width=24, height=13)
    assert icon is not None
    assert icon.size == (24, 13)
    assert icon.mode == "RGBA"
    # Fallback for unknown species returns a valid tinted icon
    fb = ui_common.load_tinted_ship_icon("UnknownClass", (255, 71, 87), width=20, height=11)
    assert fb is not None
    assert fb.size == (20, 11)


@pytest.mark.unit
def test_i18n_four_language_catalog_parity_and_lookups():
    assert i18n.SUPPORTED_LANGS == ("zh", "en", "ja", "ko")
    assert i18n.normalize_lang("zh-CN") == "zh"
    assert i18n.normalize_lang("JP") == "ja"
    assert i18n.normalize_lang("ko_KR") == "ko"
    assert i18n.normalize_lang("en-US") == "en"
    assert i18n.normalize_lang("fr", default="en") == "en"

    catalogs = {lang: i18n.load_ui_catalog(lang) for lang in i18n.SUPPORTED_LANGS}
    base_keys = set(catalogs["en"].keys())
    assert len(base_keys) >= 150
    for lang, cat in catalogs.items():
        assert set(cat.keys()) == base_keys, f"Key mismatch in ui_{lang}.json"
        for k, v in cat.items():
            assert isinstance(v, str) and v.strip(), f"Empty value for {lang}:{k}"

    # Core HUD & report lookups across all 4 languages
    assert i18n.t("hud.damage", "en") == "DAMAGE"
    assert i18n.t("hud.damage", "zh") == "伤害"
    assert i18n.t("hud.damage", "ja") == "与ダメ"
    assert i18n.t("hud.damage", "ko") == "피해량"
    assert i18n.t("quick_cmd.sector", "en", grid="D4") == "Attention to sector [D4]!"
    assert i18n.t("quick_cmd.sector", "zh", grid="D4") == "注意扇区 [D4]"
    assert i18n.t("nonexistent.key", "ja", default="fallback") == "fallback"

    # Ground-truth official map lookups (aligned with WoWS zh_sg / en global.mo)
    assert i18n.map_name("28_naval_mission", "en") == "Tears of the Desert"
    assert i18n.map_name("28_naval_mission", "zh") == "荒漠之泪"
    assert i18n.map_name("41_Conquest", "en") == "Trident"
    assert i18n.map_name("41_Conquest", "zh") == "三叉戟"
    assert i18n.map_name("52_Britain", "en") == "Crash Zone Alpha"
    assert i18n.map_name("52_Britain", "zh") == "阿尔法冲撞区"
    assert i18n.map_name("40_Okinawa", "zh") == "冲绳岛"
    assert i18n.map_name("22_tierra_del_fuego", "zh") == "火焰之岛"
    assert i18n.map_name("53_Shoreside", "en") == "Northern Waters"
    assert i18n.map_name("56_AngelWings", "en") == "Sunset Isles"
    assert i18n.map_name("r01_military_navigation", "en") == "Riposte"
    assert i18n.map_name("e01_Jacuzzi", "en") == "Hot Tub"
    assert i18n.map_name("e13_Space_1_Defence", "en") == "Planet Vulcan"
    assert i18n.map_name("99_custom_map", "en") == "99 custom map"

    # Scenario & official WoWS client achievement lookups (zh_sg / en / ja / ko)
    assert i18n.scenario_name("domination_3point", "en") == "Domination (3 Caps)"
    assert i18n.scenario_name("ww2_operation_custom", "zh") == "行动剧情"
    assert i18n.scenario_name("", "en") == "Standard Battle"

    assert i18n.achievement_name("WITHERING", "zh") == "天灾人祸"
    assert i18n.achievement_name("WITHERER", "zh") == "天灾人祸"
    assert i18n.achievement_name("WITHERING", "ja") == "災害誘発"
    assert i18n.achievement_name("WITHERING", "ko") == "고사"
    assert i18n.achievement_name("MAIN_CALIBER", "zh") == "重创"
    assert i18n.achievement_name("WARRIOR", "zh") == "海怪出没！"
    assert i18n.achievement_name("WARRIOR", "en") == "Kraken Unleashed!"
    assert i18n.achievement_name("SUPPORT", "zh") == "支援"
    assert i18n.achievement_name("DREADNOUGHT", "zh") == "无人能挡"
    assert i18n.achievement_name("FIREPROOF", "zh") == "耐火专精"
    assert i18n.achievement_name("UNSINKABLE", "zh") == "永不沉没"
    assert i18n.achievement_name("HEADBUTT", "zh") == "不死鸟"
    assert i18n.achievement_name("INSTANT_KILL", "zh") == "毁灭打击"
    assert i18n.achievement_name("DEVASTATING_STRIKE", "zh") == "毁灭打击"
    assert i18n.achievement_name("DOUBLE_KILL", "zh") == "一炮双响"
    assert i18n.achievement_name("FIRST_BLOOD", "zh") == "第一滴血"
    assert i18n.achievement_name("ONE_SOLDIER_IN_THE_FIELD", "zh") == "以一当十"
    assert i18n.achievement_name("CLEAR_SKY", "zh") == "晴空万里"
    assert i18n.achievement_name("ARSONIST", "zh") == "纵火犯"
    assert i18n.achievement_name("LIQUIDATOR", "zh") == "进水专家"
    assert i18n.achievement_name("ATBA_CALIBER", "zh") == "近战专家"
    assert i18n.achievement_name("CLOSE_QUARTERS", "zh") == "近战专家"
    assert i18n.achievement_name("DETONATED", "zh") == "爆破手"
    assert i18n.achievement_name("RETRIBUTION", "zh") == "轻伤不下火线！"
    assert i18n.achievement_name("IT_IS_JUST_A_FLESH_WOUND", "zh") == "轻伤不下火线！"
    assert i18n.achievement_name("AIRDEFENSEEXPERT", "zh") == "对空防御专家"
    assert i18n.achievement_name("IDS_ACHIEVEMENT_MAIN_CALIBER", "ja") == "大口径"
    assert i18n.achievement_name("STRATOPS_USSR_SS_EA_FULL", "zh") == "群岛英雄：海上制霸"

    # Packaged offline game_{zh,en,ja,ko}.json catalogs exist, stay <460 KB, and resolve tasks
    from pathlib import Path

    i18n_dir = Path(i18n.__file__).resolve().parent / "resources" / "i18n"
    total_i18n_bytes = sum(p.stat().st_size for p in i18n_dir.glob("*.json"))
    assert total_i18n_bytes < 460 * 1024
    for lang in i18n.SUPPORTED_LANGS:
        gcat = i18n.load_game_catalog(lang)
        for sec in ("maps", "scenarios", "achievements", "tasks"):
            assert isinstance(gcat.get(sec), dict) and len(gcat[sec]) > 0
            assert not any(
                k.endswith(("_DESC", "_DESCR", "_DESCRIPTION", "_CONDITION"))
                for k in gcat[sec]
            )
        assert not any(
            k.startswith(("DESCRIPTION_", "DESCR_", "CONDITION_"))
            for k in gcat["achievements"]
        )
        assert len(gcat["achievements"]) >= 435
    assert i18n.task_name("OP_09_MAIN_TASK", "en") == "Escort Ruan to the designated sector"
    assert i18n.task_name("OP_09_MAIN_TASK", "zh") == "护送Ruan到指定区域"
    assert i18n.task_name("OP_09_MAIN_TASK", "ja") == "Ruan を指定のセクターまで護送せよ"
    assert i18n.task_name("OP_09_MAIN_TASK", "ko") == "지정 구역까지 Ruan 호위"
    assert i18n.task_name("000_001_MAIN_TASK", "zh") == "护卫特兰西瓦尼亚"

    # Optional game/ships catalog hook + fallback
    assert i18n.task_name(42, "zh", fallback="Destroy transports") == "Destroy transports"
    assert i18n.ship_name("PJSB018", "en", fallback="Yamato") == "Yamato"
    with patch.object(
        i18n,
        "load_game_catalog",
        return_value={"tasks": {"IDS_BATTLE_TASK_TEXT_42": "击沉敌方运输船"}},
    ):
        assert i18n.task_name(42, "zh") == "击沉敌方运输船"
    with patch.object(i18n, "load_ships_catalog", return_value={"PJSB018": "大和"}):
        assert i18n.ship_name("PJSB018", "zh") == "大和"


@pytest.mark.unit
def test_cli_compat_shim_and_equidistant_points_types():
    assert render_shim.resolution is cli.resolution
    assert render_shim.main is cli.main
    assert render_shim.resolution("1920x1200") == (1920, 1200)

    parser = cli.build_parser()
    ns = parser.parse_args(["--replay", "sample.wowsreplay"])
    assert ns.resolution == (1920, 1080)
    assert ns.fps == 60
    assert ns.speed == 15

    pts = list(getEquidistantPoints((0.0, 0.0), (10.0, 20.0), 4))
    assert len(pts) == 5
    for x, y in pts:
        assert type(x) is int
        assert type(y) is int


@pytest.mark.unit
def test_health_and_score_clamp_edge_values_for_pillow_10_plus():
    resman = ResourceManager("15_11_0")
    ships = resman.load_json("ships.json")
    spid = next(k for k in ships if isinstance(k, int))
    p1 = PlayerInfo(
        account_db_id=1,
        id=1,
        clan_color=0x4CE8AA,
        clan_id=1,
        clan_tag="TST",
        max_health=20000,
        name="Tester",
        realm="ASIA",
        ship_id=1001,
        team_id=0,
        is_bot=False,
        ship_params_id=spid,
        relation=-1,
        hull=None,
        abilities=(),
        modernization=(),
        ship_components={"artillery": "", "fireControl": ""},
    )

    def _ev(health: int, s0: int, s1: int) -> Events:
        return Events(
            time_left=1000,
            evt_vehicle={
                1001: Vehicle(
                    player_id=1,
                    vehicle_id=1001,
                    health=health,
                    is_alive=True,
                    x=0,
                    y=0,
                    yaw=0.0,
                    relation=-1,
                    is_visible=True,
                    not_in_range=False,
                    visibility_flag=1,
                    burn_flags=0,
                    consumables_state={},
                    regeneration_health=5000.0,
                )
            },
            evt_building={},
            evt_plane={},
            evt_ward={},
            evt_smoke={},
            evt_shot=[],
            evt_torpedo={},
            evt_hits=[],
            evt_consumable={},
            evt_control={},
            evt_score={0: Score(0, s0), 1: Score(1, s1)},
            evt_damage_maps={"Enemy": {}, "Agro": {}, "Spot": {}},
            evt_frag=[],
            evt_ribbon={},
            evt_achievement={},
            evt_times_to_win=(60.0, -1.0),
            evt_chat=[],
            evt_acoustic_torpedo={},
        )

    rd = ReplayData(
        game_arena_id=1,
        game_version="15_11_0",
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
            0: _ev(-500, 0, 1000),
            1: _ev(0, 1000, 0),
            2: _ev(999999, 1500, -100),
        },
    )
    renderer = Renderer(rd, logs=True)
    renderer._configure_resolution((1920, 1200))
    health_layer = LayerHealthBase(renderer)
    score_layer = LayerScoreBase(renderer)
    for t_sec in (0, 1, 2):
        canvas = Image.new("RGBA", renderer.output_size)
        health_layer.draw(t_sec, canvas)
        score_layer.draw(t_sec, canvas)
