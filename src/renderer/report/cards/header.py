"""Top header card renderer: map/mode title, outcome badge, duration, and team score."""

from __future__ import annotations

from typing import Any

from PIL import Image, ImageDraw

from renderer import i18n, ui_common
from renderer.report.theme import (
    ALLY_GREEN,
    CANVAS_W,
    CARD_BORDER,
    ENEMY_RED,
    HEADER_H,
    HEADER_Y,
    MARGIN_X,
    ReportAssets,
)


def render_header_card(
    img: Image.Image,
    data: dict[str, Any],
    allies_count: int,
    enemies_count: int,
    assets: ReportAssets,
) -> None:
    """Renders Top Header Bar (y: 28 .. 164)."""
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
    tw = ui_common.text_width(res_title, f_res)
    draw.text((CANVAS_W // 2 - tw // 2, HEADER_Y + 28), res_title, fill=res_color, font=f_res)

    dur_sec = max(0, int(data.get("duration_sec", 0)))
    dur_str = f"{dur_sec // 60:02d}:{dur_sec % 60:02d}"
    finish_reason = data.get("finish_reason") or i18n.t("finish.rules", lang)
    dur_text = i18n.t("report.duration_fmt", lang, duration=dur_str, reason=finish_reason)
    f_dur = assets.font(15, dur_text)
    draw.text(
        (CANVAS_W // 2 - ui_common.text_width(dur_text, f_dur) // 2, HEADER_Y + 92),
        dur_text,
        fill=(125, 142, 162),
        font=f_dur,
    )

    # Right: Scores mirrored around colon `:` with dynamic score-label offset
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
    draw.text(
        (colon_cx - 18 - max(ally_sc_w, 72) - 14 - lbl_sc_w, HEADER_Y + 28),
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
