"""World of Warships 2.4K Battle Report subpackage.

Re-exports all legacy public and test symbols from the former monolithic
``renderer.report`` module to preserve 100% backward compatibility.
"""

from __future__ import annotations

from renderer.report.cards.chat import _compute_chat_layout, compute_chat_layout
from renderer.report.cards.header import compute_operation_tasks_card_height
from renderer.report.cards.scoreboard import apply_compact_ops_folding
from renderer.report.extractor import _determine_finish_reason, parse_replay_report
from renderer.report.model import (
    ACHIEVEMENT_NAMES,
    GAME_TYPE_NAMES,
    MAP_NAMES,
    NATION_NAMES,
    RIBBON_ORDER,
    SCENARIO_NAMES,
    SPECIES_NAMES,
    SPECIES_SHORT,
    TIER_ROMAN,
    WEAPON_CATEGORY_MAP,
    ChatLayoutPlan,
    ChatRenderedItem,
    ReportOptions,
)
from renderer.report.model import resolve_achievement_title as _resolve_achievement_title
from renderer.report.model import resolve_map_title as _resolve_map_title
from renderer.report.model import resolve_scenario_title as _resolve_scenario_title
from renderer.report.post_battle import (
    PostBattleAccessor,
    _detect_ribbon_base,
    _detect_stat_shift,
    extract_post_battle_results,
)
from renderer.report.quick_cmd import MAX_QUICK_CMD_BYTES, decode_quick_command
from renderer.report.renderer import generate_battle_report, render_battle_report_card
from renderer.report.theme import ReportAssets, format_datetime_zh, select_font_for_text
from renderer.report.theme import select_font_path_for_text as _select_font_path_for_text
from renderer.ui_common import draw_rounded_rect_aa, fit_text_ellipsis, unpack_color
from renderer.ui_common import text_width as _text_width
from renderer.ui_common import wrap_text_two_lines as _wrap_text_two_lines
from replay_parser import CustomReader, ReplayParser

__all__ = [
    "ACHIEVEMENT_NAMES",
    "ChatLayoutPlan",
    "ChatRenderedItem",
    "CustomReader",
    "GAME_TYPE_NAMES",
    "MAP_NAMES",
    "MAX_QUICK_CMD_BYTES",
    "NATION_NAMES",
    "PostBattleAccessor",
    "RIBBON_ORDER",
    "ReplayParser",
    "ReportAssets",
    "ReportOptions",
    "SCENARIO_NAMES",
    "SPECIES_NAMES",
    "SPECIES_SHORT",
    "TIER_ROMAN",
    "WEAPON_CATEGORY_MAP",
    "_compute_chat_layout",
    "_detect_ribbon_base",
    "_detect_stat_shift",
    "_determine_finish_reason",
    "_resolve_achievement_title",
    "_resolve_map_title",
    "_resolve_scenario_title",
    "_select_font_path_for_text",
    "_text_width",
    "_wrap_text_two_lines",
    "apply_compact_ops_folding",
    "compute_chat_layout",
    "compute_operation_tasks_card_height",
    "decode_quick_command",
    "draw_rounded_rect_aa",
    "extract_post_battle_results",
    "fit_text_ellipsis",
    "format_datetime_zh",
    "generate_battle_report",
    "parse_replay_report",
    "render_battle_report_card",
    "select_font_for_text",
    "unpack_color",
]
