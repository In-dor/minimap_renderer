"""Data models, report options, and ground-truth reference tables for battle reports."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from PIL import ImageFont

from renderer import i18n
from renderer.const import WEAPON_CATEGORY_MAP
from renderer.const import TIER_ROMAN_REPORT as TIER_ROMAN

# Official localized map titles (extracted from WoWS zh_sg global.mo & resources/i18n/game_zh.json).
MAP_NAMES: dict[str, str] = {
    "00_CO_ocean": "海洋",
    "01_solomon_islands": "所罗门群岛",
    "04_Archipelago": "群岛",
    "05_Ring": "环岛",
    "08_NE_passage": "海峡",
    "10_NE_big_race": "大环礁",
    "13_OC_new_dawn": "新曙光",
    "14_Atlantic": "大西洋",
    "15_NE_north": "北方群岛",
    "16_OC_bees_to_honey": "热点",
    "17_NA_fault_line": "断层线",
    "18_NE_ice_islands": "冰岛",
    "19_OC_prey": "陷阱",
    "20_NE_two_brothers": "双峰海峡",
    "22_tierra_del_fuego": "火焰之岛",
    "23_Shards": "破碎之地",
    "25_sea_hope": "命运之海",
    "28_naval_mission": "荒漠之泪",
    "33_new_tierra": "极地",
    "34_OC_islands": "岛屿",
    "35_NE_north_winter": "北极光",
    "37_Ridge": "崇山峻岭",
    "38_Canada": "碎钻群岛",
    "40_Okinawa": "冲绳岛",
    "41_Conquest": "三叉戟",
    "42_Neighbors": "隔海相望",
    "44_Path_warrior": "勇士之路",
    "45_Zigzag": "群岛之环",
    "46_Estuary": "河口",
    "47_Sleeping_Giant": "沉睡的巨人",
    "50_Gold_harbor": "避风港",
    "51_Greece": "希腊",
    "52_Britain": "阿尔法冲撞区",
    "53_Shoreside": "北方水域",
    "54_Faroe": "法罗群岛",
    "55_Seychelles": "塞舌尔",
    "56_AngelWings": "落日群岛",
    "57_RioDeJaneiro": "掠夺者海湾",
    "58_RidgeNew": "崇山峻岭",
    "e01_Jacuzzi": "浴缸",
    "e02_Halloween_2017": "群龙湾",
    "e04_Halloween_2018": "乌鸦海湾",
    "e09_Halloween_2019": "怪物海湾",
    "e13_Space_1_Defence": "瓦肯行星",
    "e14_ModernEra": "极地水域",
    "e15_Bermuda_Triangle": "阴森群岛",
    "e15_Bermuda_Triangle_2": "阴森群岛",
    "e15_Bermuda_Triangle_3": "阴森群岛",
    "e15_Bermuda_Triangle_4": "阴森群岛",
    "r01_military_navigation": "还击",
    "s01_NavalBase": "杀人鲸",
    "s02_Naval_Defense": "“纽波特”海军基地",
    "s03_Labyrinth": "迷宫",
    "s06_Atoll": "鲁昂环礁",
    "s07_Advance": "巽他群岛",
    "s09_LePVE": "竞技神",
    "s10_USS_CL": "奥古斯塔皇后湾",
    "s12_WW2_OP1": "巴伦支海",
    "s13_WW2_OP2": "所罗门群岛",
    "s14_WW2_OP3": "环礁",
}

# Verified scenario titles including the 7 observed event/operation scenarios across 52 replays.
SCENARIO_NAMES: dict[str, str] = {
    "armsrace": "军备竞赛",
    "domination": "占领模式",
    "domination_2point": "双点占领",
    "domination_3point": "三点占领",
    "domination_3point_coop": "三点占领 (人机)",
    "domination_3point_revised": "三点占领 (改版)",
    "domination_4point": "四点占领",
    "domination_localweather_3point": "暴风三点占领",
    "domination_localweather_3points": "暴风三点占领",
    "domination_special_respawns": "重生占领模式",
    "domination_tournament_3point": "锦标赛三点占领",
    "ranked_domination": "排位占领模式",
    "cvc_domination": "军团战占领模式",
    "standard": "标准战斗",
    "epicenter": "震中模式",
    "airship": "飞艇护航",
    "two_airships": "双飞艇护航",
    "2wagons": "双飞艇护航",
    "convoy_12x12": "护航战 (12v12)",
    "convoypve": "护航行动",
    "1_modernera_pve_attack": "现代裂隙行动",
    "1_defence_west": "博格入侵行动",
    "pcve019_first_april": "浴缸大作战",
    "pcvo004_op_01_04_s02_naval_defense_high_lvl": "行动 · 防守纽波特海军基地",
    "pcvo004_op_01_04_s02_naval_defense_high_lvl_flagships_random": "行动 · 防守纽波特海军基地 (旗舰)",
    "pcvo010_op_09_s09_lepve_high_lvl": "行动 · 赫尔墨斯行动",
    "ww2_operation_1_67lvl": "行动 · 北极护航",
    "ww2_operation_3_9lvl": "行动 · 太平洋攻势",
}

_SCENARIO_EN_EXTRA: dict[str, str] = {
    "1_defence_west": "The Borg Invasion",
    "pcve019_first_april": "Trouble in the Hot Tub",
    "pcvo004_op_01_04_s02_naval_defense_high_lvl": "Defense of Naval Station Newport",
    "pcvo004_op_01_04_s02_naval_defense_high_lvl_flagships_random": (
        "Defense of Naval Station Newport"
    ),
    "pcvo010_op_09_s09_lepve_high_lvl": "Operation Hermes",
    "ww2_operation_1_67lvl": "Arctic Convoy",
    "ww2_operation_3_9lvl": "Pacific Offensive",
    "1_modernera_pve_attack": "Shattered Time",
}

GAME_TYPE_NAMES: dict[str, str] = {
    "RandomBattle": "随机战",
    "RankedBattle": "排位战",
    "ClanBattle": "军团战",
    "CooperativeBattle": "联合人机",
    "PVEBattle": "行动模式",
    "Operation": "行动模式",
    "EventBattle": "限时活动",
    "BrawlBattle": "对决模式",
    "TrainingBattle": "训练房",
}

SPECIES_SHORT: dict[str, str] = {
    "Battleship": "BB",
    "Cruiser": "CA",
    "Destroyer": "DD",
    "AirCarrier": "CV",
    "Submarine": "SS",
    "Auxiliary": "AUX",
}

SPECIES_NAMES: dict[str, str] = {
    "Battleship": "战列舰",
    "Cruiser": "巡洋舰",
    "Destroyer": "驱逐舰",
    "AirCarrier": "航空母舰",
    "Submarine": "潜艇",
    "Auxiliary": "支援/护卫舰",
}

NATION_NAMES: dict[str, str] = {
    "USA": "美国",
    "Japan": "日本",
    "Germany": "德国",
    "Russia": "苏联",
    "United_Kingdom": "英国",
    "France": "法国",
    "Italy": "意大利",
    "Pan_Asia": "泛亚",
    "Europe": "欧洲",
    "Netherlands": "荷兰",
    "Commonwealth": "英联邦",
    "Pan_America": "泛美",
    "Spain": "西班牙",
    "Events": "特殊活动",
}

# Official WoWS Simplified Chinese (zh_sg global.mo) achievement titles; canonical keys only
# (7 fake keys excluded: CONFEDERATE, DIE_HARD, FIRESHOW, HIGH_CALIBER, KRAKEN, SOLO_WARRIOR,
# TORPEDOPROOF). Full 437+ catalog is served by resources/i18n/game_{lang}.json.
ACHIEVEMENT_NAMES: dict[str, str] = {
    "AIRDEFENSEEXPERT": "对空防御专家",
    "AIRKING": "空战之王",
    "ARSONIST": "纵火犯",
    "ATBA_CALIBER": "近战专家",
    "BATTLE_HERO": "战斗英雄",
    "BROTHERS_IN_ARMS": "兄弟连",
    "CLASSDESTROY_SQUAD": "全面进攻",
    "CLEAR_SKY": "晴空万里",
    "COMBAT_RECON": "侦察尖兵",
    "CONTRIBUTOR": "贡献者",
    "DECISIVE_CONTRIBUTION": "杰出贡献",
    "DETONATED": "爆破手",
    "DOUBLE_KILL": "一炮双响",
    "DREADNOUGHT": "无人能挡",
    "FIREPROOF": "耐火专精",
    "FIRST_BLOOD": "第一滴血",
    "FRAG_SQUAD": "情同手足",
    "HEADBUTT": "不死鸟",
    "INSTANT_KILL": "毁灭打击",
    "LIQUIDATOR": "进水专家",
    "MAIN_CALIBER": "重创",
    "MAIN_CALIBER_SQUAD": "打击小队",
    "MESSENGER": "百忙之中",
    "ONE_SOLDIER_IN_THE_FIELD": "以一当十",
    "RETRIBUTION": "轻伤不下火线！",
    "SUPPORT": "支援",
    "SUPPORT_SQUAD": "并肩奋战",
    "UNSINKABLE": "永不沉没",
    "WARRIOR": "海怪出没！",
    "WARRIOR_SQUAD": "协同攻击",
    "WITHERING": "天灾人祸",
}

RIBBON_ORDER: list[str] = [
    "frag",
    "citadel",
    "main_caliber",
    "torpedo",
    "burn",
    "flood",
    "rocket",
    "bomb",
    "plane",
    "splane",
    "secondary_caliber",
    "crit",
    "acoustic_hit",
    "dbomb",
    "dbomb_mine",
    "demining_mine",
    "demining_minefield",
    "base_capture",
    "base_capture_assist",
    "base_defense",
    "detected",
    "suppressed",
    "assist",
    "building_kill",
    "drop",
    "missile",
    "torpedo_photon",
    "aim_pulse_torpedo_photon",
    "phaser_laser",
    "pulse_phaser",
    "shield",
    "wave",
    "acid",
    "mine",
]


def resolve_map_title(map_code: str, lang: str = i18n.DEFAULT_LANG) -> str:
    """Resolves localized map title via offline i18n catalogs."""
    return i18n.map_name(map_code, i18n.normalize_lang(lang))


def resolve_scenario_title(scenario_code: str, lang: str = i18n.DEFAULT_LANG) -> str:
    """Resolves localized scenario title via offline i18n catalogs."""
    return i18n.scenario_name(scenario_code, i18n.normalize_lang(lang))


def resolve_achievement_title(ach_code: str, lang: str = i18n.DEFAULT_LANG) -> str:
    """Resolves localized achievement name via offline i18n catalogs."""
    return i18n.achievement_name(ach_code, i18n.normalize_lang(lang))


def resolve_ids_string(raw: str, lang: str = i18n.DEFAULT_LANG) -> str:
    """Translates an optional IDS_* game key using packaged i18n catalogs without global.mo."""
    if not raw or not raw.startswith("IDS_"):
        return raw
    norm = i18n.normalize_lang(lang)
    if raw.startswith("IDS_BATTLE_TASK_TEXT_"):
        return i18n.task_name(raw, norm, fallback=raw)
    if raw.startswith("IDS_SPACES/"):
        return i18n.map_name(raw[len("IDS_SPACES/"):], norm)
    if raw.startswith("IDS_SCENARIO_"):
        return i18n.scenario_name(raw[len("IDS_SCENARIO_"):], norm)
    if raw.startswith("IDS_ACHIEVEMENT_"):
        return i18n.achievement_name(raw, norm)

    langs_to_try = (norm, "en") if norm != "en" else ("en",)
    bare = raw[4:]
    for cur_lang in langs_to_try:
        game_cat = i18n.load_game_catalog(cur_lang)
        for section in ("maps", "scenarios", "achievements", "tasks"):
            sec = game_cat.get(section, {})
            if raw in sec:
                return sec[raw]
            if bare in sec:
                return sec[bare]
        ships_cat = i18n.load_ships_catalog(cur_lang)
        if raw in ships_cat:
            return ships_cat[raw]
        if bare in ships_cat:
            return ships_cat[bare]
    return raw


@dataclass(frozen=True)
class ReportOptions:
    """Configuration options for battle report extraction and rendering."""

    lang: str = i18n.DEFAULT_LANG
    anon: bool = False
    anon_keep_self: bool = False
    compact_ops: bool = False
    no_chat: bool = False


@dataclass
class ChatRenderedItem:
    """Pre-measured, pre-wrapped chat/radio bubble ready for direct single-pass drawing."""

    item: dict[str, Any]
    speaker_p: dict[str, Any] | None
    tag_label: str
    badge_w: int
    div_tag: str
    div_font: ImageFont.FreeTypeFont | None
    div_w: int
    clan_tag_str: str
    clan_font: ImageFont.FreeTypeFont | None
    clan_w: int
    p_name_str: str
    name_font: ImageFont.FreeTypeFont
    name_w: int
    ship_tag: str
    ship_font: ImageFont.FreeTypeFont
    ship_w: int
    msg_font: ImageFont.FreeTypeFont
    lines: list[str]
    bubble_h: int
    sx_offset: int
    time_str: str
    time_font: ImageFont.FreeTypeFont


@dataclass
class ChatLayoutPlan:
    """Pre-computed dual-column chat layout shared between height calculation and card rendering."""

    items: list[ChatRenderedItem] = field(default_factory=list)
    row_heights: list[int] = field(default_factory=list)
    total_rows_h: int = 0
    col_w: int = 0
    card_h: int = 0
    header_h: int = 46
    inner_pad: int = 18
    col_gap: int = 16


__all__ = [
    "ACHIEVEMENT_NAMES",
    "ChatLayoutPlan",
    "ChatRenderedItem",
    "GAME_TYPE_NAMES",
    "MAP_NAMES",
    "NATION_NAMES",
    "RIBBON_ORDER",
    "ReportOptions",
    "SCENARIO_NAMES",
    "SPECIES_NAMES",
    "SPECIES_SHORT",
    "TIER_ROMAN",
    "WEAPON_CATEGORY_MAP",
    "resolve_achievement_title",
    "resolve_ids_string",
    "resolve_map_title",
    "resolve_scenario_title",
]
