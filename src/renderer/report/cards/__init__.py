"""Modular card renderers for the 2.4K battle report."""

from renderer.report.cards.chat import (
    _compute_chat_layout,
    compute_chat_layout,
    render_chat_card,
)
from renderer.report.cards.header import render_header_card
from renderer.report.cards.hero import render_hero_card
from renderer.report.cards.minimap import render_tactical_minimap_card
from renderer.report.cards.scoreboard import render_team_scoreboards
from renderer.report.cards.timeline import render_hp_timeline_card

__all__ = [
    "_compute_chat_layout",
    "compute_chat_layout",
    "render_chat_card",
    "render_header_card",
    "render_hero_card",
    "render_hp_timeline_card",
    "render_tactical_minimap_card",
    "render_team_scoreboards",
]
