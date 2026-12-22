"""Single-pass chat layout planner and dual-column battle communications card renderer."""

from __future__ import annotations

from typing import Any

from PIL import Image, ImageDraw

from renderer import i18n, ui_common
from renderer.report.model import ChatLayoutPlan, ChatRenderedItem
from renderer.report.theme import (
    ACCENT_CYAN,
    ALLY_GREEN,
    CARD_BG,
    CARD_BORDER,
    CARD_HEADER_BG,
    ENEMY_RED,
    ReportAssets,
    get_default_resman,
)


def compute_chat_layout(
    chat_list: list[dict[str, Any]],
    card_w: int,
    min_h: int,
    player_by_id: dict[int, dict[str, Any]],
    player_by_name: dict[str, dict[str, Any]],
    assets: ReportAssets,
) -> ChatLayoutPlan:
    """Computes ChatLayoutPlan ONCE (caching fonts, widths, wrapped lines, and exact heights)."""
    lang = assets.lang
    header_h = 46
    inner_pad = 18
    col_gap = 16
    col_w = (card_w - 2 * inner_pad - col_gap) // 2

    f_leg = assets.font(12)
    f_time = assets.font(13, "[00:00]")

    lbl_radio = i18n.t("report.channel_radio", lang)
    lbl_div = i18n.t("report.channel_div", lang)
    lbl_all = i18n.t("report.channel_all", lang)
    lbl_team = i18n.t("report.channel_team", lang)

    rendered_items: list[ChatRenderedItem] = []
    for item in chat_list:
        ns = item["namespace"]
        is_div = ns in ("battle_division", "battle_prebattle")
        is_all = ns == "battle_common"
        is_quick = item.get("is_quick_cmd", False)
        tag_label = (
            lbl_radio
            if is_quick
            else (lbl_div if is_div else (lbl_all if is_all else lbl_team))
        )
        badge_w = max(38, ui_common.text_width(tag_label, f_leg) + 14)

        speaker_p = player_by_id.get(item.get("player_id", -1)) or player_by_name.get(
            item.get("player_name", "")
        )
        sx_offset = 14 + 58 + badge_w + 8  # time + badge + gap

        div_tag = ""
        div_font = None
        div_w = 0
        if speaker_p and speaker_p.get("division_num", 0) > 0:
            div_tag = (
                f"[队{speaker_p['division_num']}] "
                if lang == "zh"
                else f"[D{speaker_p['division_num']}] "
            )
            div_font = assets.font(13, div_tag)
            div_w = ui_common.text_width(div_tag, div_font)
            sx_offset += div_w

        clan_tag_str = ""
        clan_font = None
        clan_w = 0
        if item.get("clan"):
            clan_tag_str = f"[{item['clan']}] "
            clan_font = assets.font(14, clan_tag_str)
            clan_w = ui_common.text_width(clan_tag_str, clan_font)
            sx_offset += clan_w

        raw_pname = f"{item.get('player_name', '')}"
        name_font = assets.font(14, raw_pname)
        max_name_w = min(160, max(60, col_w - sx_offset - 220))
        p_name_str = ui_common.fit_text_ellipsis(raw_pname, name_font, max_name_w)
        name_w = ui_common.text_width(p_name_str, name_font)
        sx_offset += name_w

        s_ship = item.get("ship_name") or (speaker_p.get("ship_name") if speaker_p else "")
        ship_tag = f" ({s_ship}): " if s_ship else ": "
        ship_font = assets.font(13, ship_tag)
        ship_w = ui_common.text_width(ship_tag, ship_font)
        sx_offset += ship_w

        msg_txt = item.get("message", "")
        msg_font = assets.font(14, msg_txt)
        first_w = max(80, col_w - sx_offset - 12)
        second_w = max(140, col_w - 84 - 12)
        lines = ui_common.wrap_text_two_lines(msg_txt, msg_font, first_w, second_w)
        bubble_h = 56 if len(lines) >= 2 else 36

        tm, ts = item["time_sec"] // 60, item["time_sec"] % 60
        time_str = f"[{tm:02d}:{ts:02d}]"

        rendered_items.append(
            ChatRenderedItem(
                item=item,
                speaker_p=speaker_p,
                tag_label=tag_label,
                badge_w=badge_w,
                div_tag=div_tag,
                div_font=div_font,
                div_w=div_w,
                clan_tag_str=clan_tag_str,
                clan_font=clan_font,
                clan_w=clan_w,
                p_name_str=p_name_str,
                name_font=name_font,
                name_w=name_w,
                ship_tag=ship_tag,
                ship_font=ship_font,
                ship_w=ship_w,
                msg_font=msg_font,
                lines=lines,
                bubble_h=bubble_h,
                sx_offset=sx_offset,
                time_str=time_str,
                time_font=f_time,
            )
        )

    row_heights: list[int] = []
    for i in range(0, len(rendered_items), 2):
        h_l = rendered_items[i].bubble_h
        h_r = rendered_items[i + 1].bubble_h if (i + 1) < len(rendered_items) else 0
        row_heights.append(max(h_l, h_r))

    total_rows_h = sum(row_heights) + max(0, len(row_heights) - 1) * 8
    natural_h = header_h + 14 + (total_rows_h if chat_list else 60) + 16
    card_h = max(min_h, natural_h)

    return ChatLayoutPlan(
        items=rendered_items,
        row_heights=row_heights,
        total_rows_h=total_rows_h,
        col_w=col_w,
        card_h=card_h,
        header_h=header_h,
        inner_pad=inner_pad,
        col_gap=col_gap,
    )


def _compute_chat_layout(
    chat_list: list[dict[str, Any]],
    col_w: int,
    player_by_id: dict[int, dict[str, Any]],
    player_by_name: dict[str, dict[str, Any]],
) -> tuple[list[dict[str, Any]], int]:
    """Backward-compatible wrapper returning (rendered_items_dicts, total_rows_h)."""
    assets = ReportAssets(get_default_resman(), i18n.DEFAULT_LANG)
    card_w = col_w * 2 + 2 * 18 + 16
    plan = compute_chat_layout(chat_list, card_w, 0, player_by_id, player_by_name, assets)
    dict_items = [
        {
            "item": ri.item,
            "speaker_p": ri.speaker_p,
            "tag_label": ri.tag_label,
            "badge_w": ri.badge_w,
            "div_tag": ri.div_tag,
            "clan_tag_str": ri.clan_tag_str,
            "p_name_str": ri.p_name_str,
            "ship_tag": ri.ship_tag,
            "lines": ri.lines,
            "bubble_h": ri.bubble_h,
            "sx_offset": ri.sx_offset,
        }
        for ri in plan.items
    ]
    return dict_items, plan.total_rows_h


def render_chat_card(
    base_img: Image.Image,
    card_x: int,
    card_y: int,
    card_w: int,
    min_h: int,
    data: dict[str, Any],
    assets: ReportAssets,
    *,
    layout_plan: ChatLayoutPlan | None = None,
) -> int:
    """Renders Bottom-Right Card directly from a pre-computed ChatLayoutPlan."""
    lang = assets.lang
    chat_list = data.get("chat", [])
    ally_team_id = data["owner"]["team_id"]

    if layout_plan is None:
        player_by_id = {p["player_id"]: p for p in data["players"]}
        player_by_name = {p["name"]: p for p in data["players"]}
        layout_plan = compute_chat_layout(
            chat_list, card_w, min_h, player_by_id, player_by_name, assets
        )

    header_h = layout_plan.header_h
    inner_pad = layout_plan.inner_pad
    col_gap = layout_plan.col_gap
    col_w = layout_plan.col_w
    card_h = max(min_h, layout_plan.card_h)

    ui_common.draw_rounded_rect_aa(
        base_img,
        (card_x, card_y, card_x + card_w, card_y + card_h),
        radius=12,
        fill=CARD_BG,
        outline=CARD_BORDER,
        width=1,
    )
    ui_common.draw_rounded_rect_aa(
        base_img,
        (card_x, card_y, card_x + card_w, card_y + header_h),
        radius=12,
        fill=CARD_HEADER_BG,
        corners=(True, True, False, False),
    )
    ui_common.draw_rounded_rect_aa(
        base_img,
        (card_x, card_y, card_x + 8, card_y + header_h),
        radius=12,
        fill=(*ACCENT_CYAN, 255),
        corners=(True, False, False, False),
    )

    draw = ImageDraw.Draw(base_img)
    title_str = (
        f"战局通讯与战术无线电日志 (共 {len(chat_list)} 条)"
        if lang == "zh"
        else f"{i18n.t('report.chat_title', lang)} ({len(chat_list)})"
    )
    draw.text(
        (card_x + 22, card_y + 11),
        title_str,
        fill=(255, 255, 255),
        font=assets.font(19, title_str),
    )

    # Dynamic right-to-left legend placement in header right
    f_leg = assets.font(12)
    leg_items = [
        (i18n.t("report.channel_all", lang), (235, 240, 245), (40, 50, 65)),
        (i18n.t("report.channel_team", lang), ALLY_GREEN, (18, 55, 34)),
        (i18n.t("report.channel_div", lang), (255, 204, 0), (55, 42, 15)),
        (i18n.t("report.channel_radio", lang), (0, 215, 235), (18, 45, 58)),
    ]
    rx = card_x + card_w - 20
    for lbl, fg, bg in reversed(leg_items):
        tw = ui_common.text_width(lbl, f_leg)
        bw = max(38, tw + 14)
        lx = rx - bw
        draw.rounded_rectangle((lx, card_y + 12, rx, card_y + 34), radius=4, fill=bg)
        draw.text((lx + (bw - tw) // 2, card_y + 14), lbl, fill=fg, font=f_leg)
        rx = lx - 10

    rendered_items = layout_plan.items
    if not rendered_items:
        empty_msg = i18n.t("report.chat_empty", lang)
        f_empty = assets.font(16, empty_msg)
        ew = ui_common.text_width(empty_msg, f_empty)
        draw.text(
            (card_x + (card_w - ew) // 2, card_y + header_h + (card_h - header_h) // 2 - 10),
            empty_msg,
            fill=(100, 120, 140),
            font=f_empty,
        )
        return card_h

    col_left_x = card_x + inner_pad
    col_right_x = col_left_x + col_w + col_gap
    cur_y = card_y + header_h + 14

    for row_idx, i in enumerate(range(0, len(rendered_items), 2)):
        pair = rendered_items[i : i + 2]
        row_h = layout_plan.row_heights[row_idx]
        for col_idx, ri in enumerate(pair):
            start_cx = col_left_x if col_idx == 0 else col_right_x
            bubble_end_x = start_cx + col_w
            bh = ri.bubble_h
            item = ri.item
            is_ally = item["team_id"] == ally_team_id
            ns = item["namespace"]
            is_div = ns in ("battle_division", "battle_prebattle")
            is_all = ns == "battle_common"
            is_quick = item.get("is_quick_cmd", False)

            if is_quick:
                accent_col = ACCENT_CYAN
                tag_bg, tag_col = (18, 45, 58), (0, 215, 235)
                name_col = ALLY_GREEN if is_ally else (255, 120, 130)
                msg_col = (145, 238, 248)
            elif is_div:
                accent_col = (255, 204, 0)
                tag_bg, tag_col = (55, 42, 15), (255, 204, 0)
                name_col = (255, 204, 0)
                msg_col = (255, 218, 72)
            elif is_all:
                accent_col = (210, 220, 232) if is_ally else ENEMY_RED
                tag_bg, tag_col = (40, 50, 65), (235, 240, 245)
                name_col = ALLY_GREEN if is_ally else (255, 120, 130)
                msg_col = (245, 248, 252)
            else:
                accent_col = ALLY_GREEN
                tag_bg, tag_col = (18, 55, 34), ALLY_GREEN
                name_col = ALLY_GREEN
                msg_col = (120, 238, 165)

            draw.rounded_rectangle(
                (start_cx, cur_y, bubble_end_x, cur_y + bh),
                radius=6,
                fill=(24, 34, 48, 220),
                outline=(36, 52, 72, 255),
                width=1,
            )
            ui_common.draw_rounded_rect_aa(
                base_img,
                (start_cx, cur_y, start_cx + 5, cur_y + bh),
                radius=6,
                fill=(*accent_col, 255),
                corners=(True, False, False, True),
            )
            draw = ImageDraw.Draw(base_img)

            # Time (pre-formatted & cached font)
            draw.text((start_cx + 12, cur_y + 9), ri.time_str, fill=ACCENT_CYAN, font=ri.time_font)

            # Channel badge
            bw = ri.badge_w
            bx = start_cx + 70
            draw.rounded_rectangle((bx, cur_y + 7, bx + bw, cur_y + 27), radius=4, fill=tag_bg)
            tl_w = ui_common.text_width(ri.tag_label, f_leg)
            draw.text((bx + (bw - tl_w) // 2, cur_y + 8), ri.tag_label, fill=tag_col, font=f_leg)

            sx = bx + bw + 8
            if ri.div_tag and ri.div_font is not None:
                speaker_p = ri.speaker_p
                s_div_col = (
                    (255, 215, 60)
                    if (speaker_p and speaker_p.get("is_owner_division"))
                    else (ALLY_GREEN if is_ally else (255, 110, 120))
                )
                draw.text((sx, cur_y + 9), ri.div_tag, fill=s_div_col, font=ri.div_font)
                sx += ri.div_w

            if ri.clan_tag_str and ri.clan_font is not None:
                c_col = ui_common.unpack_color(item.get("clan_color", 0))
                draw.text((sx, cur_y + 8), ri.clan_tag_str, fill=c_col, font=ri.clan_font)
                sx += ri.clan_w

            draw.text((sx, cur_y + 8), ri.p_name_str, fill=name_col, font=ri.name_font)
            sx += ri.name_w

            draw.text((sx, cur_y + 9), ri.ship_tag, fill=(150, 178, 205), font=ri.ship_font)
            sx += ri.ship_w

            if ri.lines:
                draw.text((sx, cur_y + 8), ri.lines[0], fill=msg_col, font=ri.msg_font)
            if len(ri.lines) >= 2:
                draw.text((start_cx + 76, cur_y + 30), ri.lines[1], fill=msg_col, font=ri.msg_font)

        cur_y += row_h + 8

    return card_h
