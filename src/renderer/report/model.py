"""Data models, report options, and ground-truth reference tables for battle reports."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from PIL import ImageFont

from renderer import i18n
from renderer.const import WEAPON_CATEGORY_MAP
from renderer.const import TIER_ROMAN_REPORT as TIER_ROMAN

# Ground-truth localized map titles (aligned with global.mo & resources/i18n/ui_zh.json).
MAP_NAMES: dict[str, str] = {
    "00_CO_ocean": "大洋",
    "01_solomon_islands": "所罗门群岛",
    "04_Archipelago": "群岛",
    "05_Ring": "圆环",
    "08_NE_passage": "海峡",
    "10_NE_big_race": "大环礁",
    "13_OC_new_dawn": "新曙光",
    "14_Atlantic": "大西洋",
    "15_NE_north": "北方之水",
    "16_OC_bees_to_honey": "热点",
    "17_NA_fault_line": "断层线",
    "18_NE_ice_islands": "冰海追击",
    "19_OC_prey": "陷阱",
    "20_NE_two_brothers": "双子峡谷",
    "22_tierra_del_fuego": "火地岛",
    "23_Shards": "碎钻群岛",
    "25_sea_hope": "幸运之海",
    "28_naval_mission": "荒漠之泪",
    "33_new_tierra": "极地",
    "34_OC_islands": "列岛",
    "35_NE_north_winter": "北方之水 (雪景)",
    "37_Ridge": "山脉",
    "38_Canada": "碎片",
    "40_Okinawa": "冲绳",
    "41_Conquest": "三叉戟",
    "42_Neighbors": "邻界群岛",
    "44_Path_warrior": "勇士之路",
    "45_Zigzag": "八爪群岛",
    "46_Estuary": "河口",
    "47_Sleeping_Giant": "沉睡的巨人",
    "50_Gold_harbor": "黄金港",
    "51_Greece": "希腊",
    "52_Britain": "阿尔法碰撞区",
    "53_Shoreside": "北方水域",
    "54_Faroe": "法罗群岛",
    "55_Seychelles": "塞舌尔",
    "56_AngelWings": "落日群岛",
    "57_RioDeJaneiro": "掠夺者海湾",
    "58_RidgeNew": "山脉",
    "e01_Jacuzzi": "浴缸大作战",
    "e02_Halloween_2017": "巨龙海湾 (万圣节)",
    "e04_Halloween_2018": "渡鸦海湾 (万圣节)",
    "e09_Halloween_2019": "怪物海湾 (万圣节)",
    "e13_Space_1_Defence": "瓦肯星",
    "e14_ModernEra": "极地水域 (时空裂隙)",
    "e15_Bermuda_Triangle": "百慕大迷雾群岛",
    "e15_Bermuda_Triangle_2": "百慕大迷雾群岛",
    "e15_Bermuda_Triangle_3": "百慕大迷雾群岛",
    "e15_Bermuda_Triangle_4": "百慕大迷雾群岛",
    "r01_military_navigation": "反击",
    "s01_NavalBase": "虎鲸行动",
    "s02_Naval_Defense": "防守纽波特海军基地",
    "s03_Labyrinth": "宙斯盾行动",
    "s06_Atoll": "终极前沿",
    "s07_Advance": "纳莱行动",
    "s09_LePVE": "赫尔墨斯行动",
    "s10_USS_CL": "樱花行动",
    "s12_WW2_OP1": "巴伦支海 (北极护航)",
    "s13_WW2_OP2": "所罗门海 (东京快车)",
    "s14_WW2_OP3": "环礁 (太平洋攻势)",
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

# Verified real achievement keys only (4 mistranslations fixed, ONE_SOLDIER_IN_THE_FIELD added,
# 7 fake keys removed: CONFEDERATE, DIE_HARD, FIRESHOW, HIGH_CALIBER, KRAKEN, SOLO_WARRIOR,
# TORPEDOPROOF).
ACHIEVEMENT_NAMES: dict[str, str] = {
    "AIRDEFENSEEXPERT": "防空专家",
    "AIRKING": "制空权",
    "ARSONIST": "纵火犯",
    "ATBA_CALIBER": "肉搏战专家",
    "BATTLE_HERO": "战斗英雄",
    "BROTHERS_IN_ARMS": "兄弟连",
    "CLASSDESTROY_SQUAD": "协同歼灭",
    "CLEAR_SKY": "晴空万里",
    "COMBAT_RECON": "侦察尖兵",
    "CONTRIBUTOR": "重大贡献",
    "DECISIVE_CONTRIBUTION": "决定性贡献",
    "DETONATED": "殉爆",
    "DOUBLE_KILL": "双重打击",
    "DREADNOUGHT": "坚不可摧",
    "FIREPROOF": "防火能手",
    "FIRST_BLOOD": "第一滴血",
    "FRAG_SQUAD": "兄弟连",
    "HEADBUTT": "虎口余生",
    "INSTANT_KILL": "毁灭打击",
    "LIQUIDATOR": "清算者",
    "MAIN_CALIBER": "大口径",
    "MAIN_CALIBER_SQUAD": "分队大口径",
    "MESSENGER": "信使",
    "ONE_SOLDIER_IN_THE_FIELD": "孤胆英雄",
    "RETRIBUTION": "轻伤不下火线！",
    "SUPPORT": "联盟支持",
    "SUPPORT_SQUAD": "支援协作",
    "UNSINKABLE": "永不沉没",
    "WARRIOR": "海怪出没",
    "WARRIOR_SQUAD": "联合作战",
    "WITHERING": "凋零之火",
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
    """Resolves localized map title via i18n (with curated truth-table fallback)."""
    norm = i18n.normalize_lang(lang)
    if norm == "zh" and map_code in MAP_NAMES:
        return MAP_NAMES[map_code]
    return i18n.map_name(map_code, norm)


def resolve_scenario_title(scenario_code: str, lang: str = i18n.DEFAULT_LANG) -> str:
    """Resolves localized scenario title via curated truth table + i18n."""
    norm = i18n.normalize_lang(lang)
    if not scenario_code:
        return i18n.t("scenario.standard", norm)
    low = scenario_code.lower()
    if norm == "zh":
        if scenario_code in SCENARIO_NAMES:
            return SCENARIO_NAMES[scenario_code]
        if low in SCENARIO_NAMES:
            return SCENARIO_NAMES[low]
    elif norm == "en" and low in _SCENARIO_EN_EXTRA:
        return _SCENARIO_EN_EXTRA[low]
    return i18n.scenario_name(scenario_code, norm)


def resolve_achievement_title(ach_code: str, lang: str = i18n.DEFAULT_LANG) -> str:
    """Resolves localized achievement name via curated truth table + i18n."""
    if not ach_code:
        return ""
    norm = i18n.normalize_lang(lang)
    code_up = ach_code.upper()
    if code_up.startswith("IDS_ACHIEVEMENT_"):
        code_up = code_up[len("IDS_ACHIEVEMENT_") :]
    if norm == "zh" and code_up in ACHIEVEMENT_NAMES:
        return ACHIEVEMENT_NAMES[code_up]
    return i18n.achievement_name(code_up, norm)


def resolve_ids_string(raw: str, lang: str = i18n.DEFAULT_LANG) -> str:
    """Translates an optional IDS_* game key using packaged i18n catalogs without global.mo."""
    if not raw or not raw.startswith("IDS_"):
        return raw
    norm = i18n.normalize_lang(lang)
    game_cat = i18n.load_game_catalog(norm)
    for section in ("maps", "scenarios", "achievements", "tasks"):
        sec = game_cat.get(section, {})
        if raw in sec:
            return sec[raw]
    ships_cat = i18n.load_ships_catalog(norm)
    if raw in ships_cat:
        return ships_cat[raw]
    bare = raw[4:]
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
