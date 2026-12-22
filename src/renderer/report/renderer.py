"""2.4K UHD Battle Report layout orchestrator and RGB PNG exporter."""

from __future__ import annotations

import os
from dataclasses import replace
from typing import Any

from PIL import Image, ImageDraw

from renderer import i18n, ui_common
from renderer.report.cards import (
    apply_compact_ops_folding,
    compute_chat_layout,
    compute_operation_tasks_card_height,
    render_chat_card,
    render_header_card,
    render_hero_card,
    render_hp_timeline_card,
    render_operation_tasks_card,
    render_tactical_minimap_card,
    render_team_scoreboards,
)
from renderer.report.model import ReportOptions
from renderer.report.theme import (
    BG_CANVAS,
    BG_GRID_LINE,
    CANVAS_W,
    CHAT_MIN_H,
    COLUMN_GAP,
    HP_CARD_H,
    LEFT_CARD_H,
    LEFT_COL_W,
    MARGIN_X,
    PANEL_Y,
    RIGHT_COL_W,
    ReportAssets,
)
from renderer.resman import ResourceManager
from renderer.utils import LOGGER


def render_battle_report_card(
    data: dict[str, Any],
    output_path: str,
    options: ReportOptions | None = None,
    *,
    compact_ops: bool | None = None,
) -> str:
    """Renders the 2.4K Ultra-HD battle report graphic card and saves it as RGB PNG."""
    lang = i18n.normalize_lang(
        options.lang if options is not None else data.get("lang", i18n.DEFAULT_LANG)
    )
    use_compact_ops = (
        bool(compact_ops)
        if compact_ops is not None
        else (
            bool(options.compact_ops)
            if options is not None
            else bool(data.get("compact_ops", False))
        )
    )
    no_chat = bool(options.no_chat) if options is not None else False

    resman = ResourceManager(data.get("game_version", "15_11_0"))
    assets = ReportAssets(resman, lang)

    ow = data["owner"]
    ally_team_id = ow["team_id"]

    allies = [p for p in data["players"] if p["team_id"] == ally_team_id]
    enemies = [p for p in data["players"] if p["team_id"] != ally_team_id]

    has_pb = bool(data.get("has_post_battle", False))
    use_raw_xp = bool(data.get("use_raw_xp_fallback", False))
    if has_pb:
        xp_key = "raw_xp" if use_raw_xp else "base_xp"
        allies.sort(key=lambda p: (p.get(xp_key, 0), p["damage_dealt"]), reverse=True)
        enemies.sort(key=lambda p: (p.get(xp_key, 0), p["damage_dealt"]), reverse=True)
    else:
        allies.sort(key=lambda p: p["damage_dealt"], reverse=True)
        enemies.sort(key=lambda p: p["damage_dealt"], reverse=True)

    is_operation = bool((data.get("operation") or {}).get("is_operation"))
    display_enemies, enemy_folded_summary = apply_compact_ops_folding(
        allies,
        enemies,
        enabled=use_compact_ops,
        is_operation=is_operation,
    )
    enemy_display_rows = len(display_enemies) + (1 if enemy_folded_summary else 0)

    max_rows = max(len(allies), enemy_display_rows, 1)
    if max_rows <= 8:
        row_h = 68
    elif max_rows <= 12:
        row_h = 63
    else:
        row_h = 56

    # Optional Operation objectives checklist card above scoreboards
    ops_card_h = compute_operation_tasks_card_height(data)
    scoreboard_y = PANEL_Y + ops_card_h + 16 if ops_card_h > 0 else PANEL_Y

    # 52px header + 28px class silhouette bar + 40px col headers + rows + bottom pad
    panel_h = 120 + max_rows * row_h + 18
    tactic_y = scoreboard_y + panel_h + 20

    # Single-pass ChatLayoutPlan computation (shared between height calculation & rendering)
    chat_list = [] if no_chat else data.get("chat", [])
    p_by_id = {p["player_id"]: p for p in data["players"]}
    p_by_name = {p["name"]: p for p in data["players"]}
    chat_plan = (
        None
        if no_chat
        else compute_chat_layout(
            chat_list,
            RIGHT_COL_W,
            CHAT_MIN_H,
            p_by_id,
            p_by_name,
            assets,
        )
    )
    right_col_h = HP_CARD_H if chat_plan is None else (HP_CARD_H + 18 + chat_plan.card_h)
    tactic_total_h = max(LEFT_CARD_H, right_col_h)

    footer_y = tactic_y + tactic_total_h + 18
    canvas_h = footer_y + 48

    img = Image.new("RGBA", (CANVAS_W, canvas_h), BG_CANVAS)
    draw = ImageDraw.Draw(img)

    # Subtle background tactical grid
    for y in range(0, canvas_h, 50):
        draw.line([(0, y), (CANVAS_W, y)], fill=BG_GRID_LINE, width=1)
    for x in range(0, CANVAS_W, 50):
        draw.line([(x, 0), (x, canvas_h)], fill=BG_GRID_LINE, width=1)

    # 1. Top Header Bar (with Operation star bar when active)
    render_header_card(img, data, len(allies), len(enemies), assets)

    # 2. Owner Spotlight Hero Card
    render_hero_card(img, data, assets)

    # 2.5 Optional Operation Objectives Checklist Card
    if ops_card_h > 0:
        render_operation_tasks_card(img, PANEL_Y, data, assets)

    # 3. Full Team Scoreboards (with class survival silhouettes & optional --compact-ops fold)
    render_team_scoreboards(
        img,
        data,
        allies,
        display_enemies,
        panel_h,
        max_rows,
        row_h,
        assets,
        panel_y=scoreboard_y,
        full_enemies=enemies,
        enemy_folded_summary=enemy_folded_summary,
    )

    # 4. Dual-Column Tactical Review Section
    render_tactical_minimap_card(img, MARGIN_X, tactic_y, LEFT_COL_W, data, assets)

    right_x = MARGIN_X + LEFT_COL_W + COLUMN_GAP
    render_hp_timeline_card(img, right_x, tactic_y, RIGHT_COL_W, HP_CARD_H, data, assets)
    if chat_plan is not None:
        render_chat_card(
            img,
            right_x,
            tactic_y + HP_CARD_H + 18,
            RIGHT_COL_W,
            CHAT_MIN_H,
            data,
            assets,
            layout_plan=chat_plan,
        )

    # 5. Bottom Footer Bar (never echoes original replay filename for privacy)
    draw = ImageDraw.Draw(img)
    left_foot = i18n.t("report.footer_left", lang)
    right_foot = i18n.t("report.footer_right", lang)
    f_foot_l = assets.font(15, left_foot)
    f_foot_r = assets.font(15, right_foot)
    draw.text((45, footer_y + 6), left_foot, fill=(95, 115, 138), font=f_foot_l)
    draw.text(
        (CANVAS_W - 45 - ui_common.text_width(right_foot, f_foot_r), footer_y + 6),
        right_foot,
        fill=(95, 115, 138),
        font=f_foot_r,
    )

    out_dir = os.path.dirname(os.path.abspath(output_path))
    if out_dir and not os.path.exists(out_dir):
        os.makedirs(out_dir, exist_ok=True)

    # Convert to RGB before PNG encoding (faster encode + ~20% smaller output)
    img.convert("RGB").save(output_path, "PNG")
    LOGGER.info(
        "Ultra-HD Battle report successfully saved to: %s (%dx%d)",
        output_path,
        CANVAS_W,
        canvas_h,
    )
    return output_path


def generate_battle_report(
    replay_path: str,
    output_path: str | None = None,
    replay_info: dict[str, Any] | None = None,
    options: ReportOptions | None = None,
    *,
    compact_ops: bool | None = None,
) -> str:
    """Parses replay (or reuses replay_info) and renders battle report card."""
    import renderer.report as report_pkg

    if output_path is None:
        output_path = os.path.splitext(replay_path)[0] + "-report.png"

    eff_options = options
    if compact_ops is not None:
        if eff_options is None:
            eff_options = ReportOptions(compact_ops=bool(compact_ops))
        else:
            eff_options = replace(eff_options, compact_ops=bool(compact_ops))

    data = report_pkg.parse_replay_report(
        replay_path, replay_info=replay_info, options=eff_options
    )
    return report_pkg.render_battle_report_card(
        data, output_path, options=eff_options, compact_ops=compact_ops
    )


__all__ = ["generate_battle_report", "render_battle_report_card"]
