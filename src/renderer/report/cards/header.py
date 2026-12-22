"""Top header card renderer (with Operation star bar) and Operation objectives checklist card."""

from __future__ import annotations

import math
from typing import Any

from PIL import Image, ImageDraw

from renderer import i18n, ui_common
from renderer.report.theme import (
    ALLY_GREEN,
    CANVAS_W,
    CARD_BG,
    CARD_BORDER,
    CARD_HEADER_BG,
    ENEMY_RED,
    GOLD,
    HEADER_H,
    HEADER_Y,
    MARGIN_X,
    ReportAssets,
)


def _star_polygon(
    cx: float, cy: float, r_outer: float, r_inner: float
) -> list[tuple[float, float]]:
    pts: list[tuple[float, float]] = []
    for i in range(10):
        angle = math.radians(-90.0 + i * 36.0)
        rad = r_outer if i % 2 == 0 else r_inner
        pts.append((cx + rad * math.cos(angle), cy + rad * math.sin(angle)))
    return pts


def _draw_star_row(
    base_img: Image.Image,
    right_x: int,
    top_y: int,
    lit_stars: int,
    total_stars: int = 5,
    star_sz: int = 28,
    gap: int = 8,
) -> None:
    """Draws 4x supersampled anti-aliased Operation star icons right-aligned to ``right_x``."""
    scale = 4
    row_w = total_stars * star_sz + (total_stars - 1) * gap
    patch = Image.new("RGBA", (row_w * scale, star_sz * scale), (0, 0, 0, 0))
    pdraw = ImageDraw.Draw(patch)
    r_out = (star_sz * scale) * 0.46
    r_in = r_out * 0.42
    cy = (star_sz * scale) / 2.0

    for i in range(total_stars):
        cx = (i * (star_sz + gap) + star_sz / 2.0) * scale
        poly = _star_polygon(cx, cy, r_out, r_in)
        if i < lit_stars:
            pdraw.polygon(poly, fill=(255, 208, 46, 255), outline=(255, 240, 150, 255))
        else:
            pdraw.polygon(poly, fill=(44, 58, 76, 235), outline=(78, 98, 122, 240))

    aa = patch.resize((row_w, star_sz), Image.Resampling.LANCZOS)
    base_img.alpha_composite(aa, (right_x - row_w, top_y))


def render_header_card(
    img: Image.Image,
    data: dict[str, Any],
    allies_count: int,
    enemies_count: int,
    assets: ReportAssets,
) -> None:
    """Renders Top Header Bar (y: 28 .. 164), switching to Operation star header when active."""
    lang = assets.lang
    header_box = (MARGIN_X, HEADER_Y, CANVAS_W - MARGIN_X, HEADER_Y + HEADER_H)
    ui_common.draw_rounded_rect_aa(
        img,
        header_box,
        radius=14,
        fill=(18, 27, 39, 235),
        outline=CARD_BORDER,
        width=1,
    )
    draw = ImageDraw.Draw(img)

    # Left: Map & Game Mode + Team Counts (consistent font for measure & draw)
    map_full = f"{data['map_title']} · {data['map_code']}"
    f_map = assets.font(30, map_full)
    map_text = ui_common.fit_text_ellipsis(map_full, f_map, 880)
    draw.text((65, HEADER_Y + 22), map_text, fill=(255, 255, 255), font=f_map)

    battle_time_str = i18n.t("report.battle_time", lang, dt=data["date_time"])
    mode_full = (
        f"{data['scenario_title']} · {data['game_type_title']} "
        f"({allies_count} vs {enemies_count})   |   {battle_time_str}"
    )
    f_mode = assets.font(18, mode_full)
    mode_text = ui_common.fit_text_ellipsis(mode_full, f_mode, 900)
    draw.text((65, HEADER_Y + 76), mode_text, fill=(145, 165, 185), font=f_mode)

    # Center: VICTORY / DEFEAT / DRAW / INCOMPLETE Badge
    is_vic = data["is_victory"]
    is_draw = data["is_draw"]
    is_unfin = data.get("is_unfinished", False)
    if is_unfin:
        res_title = i18n.t("result.badge_incomplete", lang)
        res_color = (175, 195, 218)
        res_bg = (30, 42, 58, 230)
    elif is_draw:
        res_title = i18n.t("result.badge_draw", lang)
        res_color = (241, 196, 15)
        res_bg = (50, 42, 15, 225)
    elif is_vic:
        res_title = i18n.t("result.badge_victory", lang)
        res_color = ALLY_GREEN
        res_bg = (18, 55, 34, 225)
    else:
        res_title = i18n.t("result.badge_defeat", lang)
        res_color = ENEMY_RED
        res_bg = (58, 22, 28, 225)

    res_badge_box = (CANVAS_W // 2 - 210, HEADER_Y + 18, CANVAS_W // 2 + 210, HEADER_Y + 78)
    ui_common.draw_rounded_rect_aa(
        img, res_badge_box, radius=10, fill=res_bg, outline=res_color, width=2
    )
    draw = ImageDraw.Draw(img)
    f_res = assets.font(30, res_title)
    res_safe = ui_common.fit_text_ellipsis(res_title, f_res, 396)
    tw = ui_common.text_width(res_safe, f_res)
    draw.text((CANVAS_W // 2 - tw // 2, HEADER_Y + 28), res_safe, fill=res_color, font=f_res)

    dur_sec = max(0, int(data.get("duration_sec", 0)))
    dur_str = f"{dur_sec // 60:02d}:{dur_sec % 60:02d}"
    finish_reason = data.get("finish_reason") or i18n.t("finish.rules", lang)
    dur_text = i18n.t("report.duration_fmt", lang, duration=dur_str, reason=finish_reason)
    f_dur = assets.font(15, dur_text)
    dur_safe = ui_common.fit_text_ellipsis(dur_text, f_dur, 600)
    draw.text(
        (CANVAS_W // 2 - ui_common.text_width(dur_safe, f_dur) // 2, HEADER_Y + 92),
        dur_safe,
        fill=(125, 142, 162),
        font=f_dur,
    )

    # Right: Operation 5-Star Rating + Task Summary OR Conventional Team Score
    op_info = data.get("operation") or {}
    if op_info.get("is_operation"):
        stars = int(op_info.get("stars", 0))
        _draw_star_row(img, CANVAS_W - 65, HEADER_Y + 18, lit_stars=stars, total_stars=5)
        draw = ImageDraw.Draw(img)

        summary_txt = i18n.t(
            "report.ops_tasks_summary",
            lang,
            p_ok=op_info.get("primary_done", 0),
            p_tot=op_info.get("primary_total", 0),
            s_ok=op_info.get("secondary_done", 0),
            s_tot=op_info.get("secondary_total", 0),
        )
        f_op_sum = assets.font(17, summary_txt)
        sum_safe = ui_common.fit_text_ellipsis(summary_txt, f_op_sum, 480)
        sum_w = ui_common.text_width(sum_safe, f_op_sum)
        sum_col = GOLD if stars > 0 else (165, 182, 202)
        draw.text((CANVAS_W - 65 - sum_w, HEADER_Y + 56), sum_safe, fill=sum_col, font=f_op_sum)

        ver_text = i18n.t("report.client_version", lang, version=data["client_version"])
        f_ver = assets.font(15, ver_text)
        draw.text(
            (CANVAS_W - 65 - ui_common.text_width(ver_text, f_ver), HEADER_Y + 90),
            ver_text,
            fill=(105, 122, 142),
            font=f_ver,
        )
        return

    final_score = data.get("final_score", {})
    s_ally = final_score.get(0, final_score.get("0", 0))
    s_enemy = final_score.get(1, final_score.get("1", 0))
    colon_cx = CANVAS_W - 210
    f_colon = assets.font(30)
    f_score = assets.font(36)
    colon_w = ui_common.text_width(":", f_colon)
    draw.text((colon_cx - colon_w // 2, HEADER_Y + 22), ":", fill=(160, 170, 180), font=f_colon)

    ally_sc_str = f"{s_ally}"
    enemy_sc_str = f"{s_enemy}"
    ally_sc_w = ui_common.text_width(ally_sc_str, f_score)
    draw.text(
        (colon_cx - 18 - ally_sc_w, HEADER_Y + 18),
        ally_sc_str,
        fill=ALLY_GREEN,
        font=f_score,
    )
    draw.text((colon_cx + 18, HEADER_Y + 18), enemy_sc_str, fill=ENEMY_RED, font=f_score)

    lbl_sc = i18n.t("report.score_label", lang)
    f_lbl_sc = assets.font(18, lbl_sc)
    lbl_sc_w = ui_common.text_width(lbl_sc, f_lbl_sc)
    lbl_sc_x = max(
        CANVAS_W // 2 + 230,
        colon_cx - 18 - max(ally_sc_w, 72) - 14 - lbl_sc_w,
    )
    draw.text(
        (lbl_sc_x, HEADER_Y + 28),
        lbl_sc,
        fill=(140, 158, 178),
        font=f_lbl_sc,
    )

    ver_text = i18n.t("report.client_version", lang, version=data["client_version"])
    f_ver = assets.font(15, ver_text)
    draw.text(
        (CANVAS_W - 65 - ui_common.text_width(ver_text, f_ver), HEADER_Y + 78),
        ver_text,
        fill=(105, 122, 142),
        font=f_ver,
    )


def compute_operation_tasks_card_height(data: dict[str, Any]) -> int:
    """Returns compact dual-column Operation objectives card height (0 for non-operations)."""
    op_info = data.get("operation") or {}
    if not op_info.get("is_operation"):
        return 0
    tasks = op_info.get("tasks") or []
    if not tasks:
        return 0
    rows = (len(tasks) + 1) // 2
    return 36 + 10 + rows * 25 + 8


def render_operation_tasks_card(
    img: Image.Image,
    card_y: int,
    data: dict[str, Any],
    assets: ReportAssets,
) -> int:
    """Renders compact dual-column Operation objectives checklist card above scoreboards."""
    card_h = compute_operation_tasks_card_height(data)
    if card_h <= 0:
        return 0

    lang = assets.lang
    op_info = data["operation"]
    tasks = op_info["tasks"]
    card_x = MARGIN_X
    card_w = CANVAS_W - 2 * MARGIN_X
    header_h = 36

    ui_common.draw_rounded_rect_aa(
        img,
        (card_x, card_y, card_x + card_w, card_y + card_h),
        radius=12,
        fill=CARD_BG,
        outline=CARD_BORDER,
        width=1,
    )
    ui_common.draw_rounded_rect_aa(
        img,
        (card_x, card_y, card_x + card_w, card_y + header_h),
        radius=12,
        fill=CARD_HEADER_BG,
        corners=(True, True, False, False),
    )
    ui_common.draw_rounded_rect_aa(
        img,
        (card_x, card_y, card_x + 8, card_y + header_h),
        radius=12,
        fill=(*GOLD, 255),
        corners=(True, False, False, False),
    )
    draw = ImageDraw.Draw(img)

    title_txt = i18n.t("report.ops_tasks_title", lang)
    draw.text(
        (card_x + 22, card_y + 8),
        title_txt,
        fill=(255, 255, 255),
        font=assets.font(17, title_txt),
    )

    stars = int(op_info.get("stars", 0))
    right_txt = (
        f"{i18n.t('report.ops_stars', lang, stars=stars)}   ·   "
        + i18n.t(
            "report.ops_tasks_summary",
            lang,
            p_ok=op_info.get("primary_done", 0),
            p_tot=op_info.get("primary_total", 0),
            s_ok=op_info.get("secondary_done", 0),
            s_tot=op_info.get("secondary_total", 0),
        )
    )
    f_rt = assets.font(14, right_txt)
    draw.text(
        (card_x + card_w - 22 - ui_common.text_width(right_txt, f_rt), card_y + 9),
        right_txt,
        fill=GOLD if stars > 0 else (155, 172, 192),
        font=f_rt,
    )

    inner_pad = 22
    col_gap = 28
    col_w = (card_w - 2 * inner_pad - col_gap) // 2
    row_h = 25
    start_y = card_y + header_h + 9

    lbl_prim = i18n.t("report.ops_primary", lang)
    lbl_sec = i18n.t("report.ops_secondary", lang)
    f_cat = assets.font(12, lbl_prim)
    f_prog = assets.font(12, "40/40")

    for idx, task in enumerate(tasks):
        row_idx, col_idx = divmod(idx, 2)
        tx = card_x + inner_pad + col_idx * (col_w + col_gap)
        ty = start_y + row_idx * row_h
        done = bool(task.get("completed", False))
        cat = int(task.get("category", 2))

        # Crisp vector checkmark / cross badge (font-independent!)
        cx_ico = tx + 8
        cy_ico = ty + 9
        if done:
            draw.ellipse(
                (cx_ico - 7, cy_ico - 7, cx_ico + 7, cy_ico + 7),
                fill=(18, 68, 42, 235),
                outline=ALLY_GREEN,
                width=1,
            )
            draw.line(
                [(cx_ico - 4, cy_ico), (cx_ico - 1, cy_ico + 3), (cx_ico + 4, cy_ico - 3)],
                fill=ALLY_GREEN,
                width=2,
            )
        else:
            draw.ellipse(
                (cx_ico - 7, cy_ico - 7, cx_ico + 7, cy_ico + 7),
                fill=(66, 24, 32, 235),
                outline=ENEMY_RED,
                width=1,
            )
            draw.line([(cx_ico - 3, cy_ico - 3), (cx_ico + 3, cy_ico + 3)], fill=ENEMY_RED, width=2)
            draw.line([(cx_ico - 3, cy_ico + 3), (cx_ico + 3, cy_ico - 3)], fill=ENEMY_RED, width=2)

        # Category pill
        cat_txt = lbl_prim if cat == 1 else lbl_sec
        cat_w = max(36, ui_common.text_width(cat_txt, f_cat) + 12)
        px = tx + 22
        if cat == 1:
            c_bg, c_out, c_fg = (52, 42, 14, 230), (240, 195, 45, 220), GOLD
        else:
            c_bg, c_out, c_fg = (22, 42, 62, 230), (68, 128, 178, 220), (140, 205, 245)
        draw.rounded_rectangle(
            (px, ty + 1, px + cat_w, ty + 18),
            radius=4,
            fill=c_bg,
            outline=c_out,
            width=1,
        )
        ctw = ui_common.text_width(cat_txt, f_cat)
        draw.text((px + (cat_w - ctw) // 2, ty + 2), cat_txt, fill=c_fg, font=f_cat)

        # Optional right-side progress chip (e.g. 40/40)
        right_edge = tx + col_w - 4
        if task.get("show_progress"):
            prog_txt = f"{task.get('current_value', 0)}/{task.get('target_value', 0)}"
            pw = ui_common.text_width(prog_txt, f_prog) + 10
            draw.rounded_rectangle(
                (right_edge - pw, ty + 1, right_edge, ty + 18),
                radius=4,
                fill=(20, 48, 36, 220) if done else (48, 26, 32, 220),
            )
            draw.text(
                (right_edge - pw + 5, ty + 2),
                prog_txt,
                fill=ALLY_GREEN if done else (235, 130, 140),
                font=f_prog,
            )
            right_edge -= pw + 8

        # Task description
        desc_x = px + cat_w + 10
        raw_desc = str(task.get("title", ""))
        f_desc = assets.font(14, raw_desc)
        safe_desc = ui_common.fit_text_ellipsis(raw_desc, f_desc, max(60, right_edge - desc_x))
        desc_col = (232, 242, 250) if done else (142, 156, 172)
        draw.text((desc_x, ty + 1), safe_desc, fill=desc_col, font=f_desc)

    return card_h


__all__ = [
    "compute_operation_tasks_card_height",
    "render_header_card",
    "render_operation_tasks_card",
]
