"""Owner spotlight hero card renderer: identity, damage breakdown, KPIs, medals & ribbons."""

from __future__ import annotations

import math
from typing import Any

from PIL import Image, ImageDraw

from renderer import i18n, ui_common
from renderer.const import TIER_ROMAN_REPORT as TIER_ROMAN
from renderer.report.model import (
    NATION_NAMES,
    RIBBON_ORDER,
    SPECIES_NAMES,
    resolve_achievement_title,
)
from renderer.report.theme import (
    ACCENT_CYAN,
    ACCENT_CYAN_BRIGHT,
    ALLY_GREEN,
    CANVAS_W,
    CARD_BORDER,
    ENEMY_RED,
    HERO_H,
    HERO_Y,
    MARGIN_X,
    ReportAssets,
)


def _normalize_dedup_achievements(raw_items: Any) -> list[tuple[int, str, int]]:
    """Normalizes achievement entries to deduplicated (id, code, count) tuples."""
    ordered: list[str] = []
    agg: dict[str, list[Any]] = {}
    for item in raw_items or ():
        if len(item) >= 3:
            aid, code, cnt = int(item[0]), str(item[1]), int(item[2])
        elif len(item) == 2:
            aid, code, cnt = int(item[0]), str(item[1]), 1
        else:
            continue
        if cnt <= 0:
            continue
        if code not in agg:
            ordered.append(code)
            agg[code] = [aid, code, cnt]
        else:
            agg[code][2] += cnt
    return [(agg[c][0], agg[c][1], agg[c][2]) for c in ordered]


def _draw_count_pill(
    draw: ImageDraw.ImageDraw,
    right_x: int,
    bottom_y: int,
    cnt: int,
    font: Any,
) -> None:
    cnt_str = f"×{cnt}"
    cw = ui_common.text_width(cnt_str, font)
    pill_h = 16
    draw.rounded_rectangle(
        (right_x - cw - 6, bottom_y - pill_h, right_x, bottom_y),
        radius=4,
        fill=(14, 22, 34, 225),
    )
    draw.text((right_x - cw - 3, bottom_y - pill_h), cnt_str, fill=(255, 220, 60), font=font)


def render_hero_card(
    img: Image.Image,
    data: dict[str, Any],
    assets: ReportAssets,
) -> None:
    """Renders Owner Spotlight Hero Card (y: 180 .. 500)."""
    lang = assets.lang
    ow = data["owner"]

    card_box = (MARGIN_X, HERO_Y, CANVAS_W - MARGIN_X, HERO_Y + HERO_H)
    ui_common.draw_rounded_rect_aa(
        img,
        card_box,
        radius=14,
        fill=(20, 30, 44, 240),
        outline=(0, 206, 201, 165),
        width=1,
    )
    draw = ImageDraw.Draw(img)

    # Left Column: Identity (x: 65 .. 600)
    tier_str = TIER_ROMAN.get(ow["level"], str(ow["level"]))
    spec_str = i18n.t(
        f"species.{ow['species']}", lang, default=SPECIES_NAMES.get(ow["species"], ow["species"])
    )
    nation_code = ow.get("nation", "")
    nation_str = i18n.t(
        f"nation.{nation_code}", lang, default=NATION_NAMES.get(nation_code, nation_code)
    )
    tag_ship_full = f"[{tier_str} {spec_str} · {nation_str}]"
    f_tag_ship = assets.font(17, tag_ship_full)
    tag_ship = ui_common.fit_text_ellipsis(tag_ship_full, f_tag_ship, 535)
    draw.text((65, HERO_Y + 25), tag_ship, fill=ACCENT_CYAN, font=f_tag_ship)

    ship_font = assets.font(44, ow["ship_name"])
    safe_hero_ship = ui_common.fit_text_ellipsis(ow["ship_name"], ship_font, 535)
    draw.text((65, HERO_Y + 54), safe_hero_ship, fill=(255, 255, 255), font=ship_font)

    px = 65
    if ow["clan"]:
        c_col = ui_common.unpack_color(ow.get("clan_color", 0))
        c_tag = f"[{ow['clan']}] "
        f_clan = assets.font(24, c_tag)
        draw.text((px, HERO_Y + 120), c_tag, fill=c_col, font=f_clan)
        px += ui_common.text_width(c_tag, f_clan)
    name_font = assets.font(24, ow["name"])
    safe_owner_name = ui_common.fit_text_ellipsis(ow["name"], name_font, max(60, 600 - px))
    draw.text((px, HERO_Y + 120), safe_owner_name, fill=(240, 244, 248), font=name_font)

    # Survival status (consistent font for measure & draw!)
    if ow["is_sunk"]:
        st_full = i18n.t("report.sunk_by", lang, killer=ow.get("killer_name", ""))
        st_color = (255, 107, 129)
    else:
        st_full = i18n.t("report.survived", lang)
        st_color = ALLY_GREEN
    f_status = assets.font(17, st_full)
    st_text = ui_common.fit_text_ellipsis(st_full, f_status, 535)
    draw.text((65, HERO_Y + 162), st_text, fill=st_color, font=f_status)

    # Owner Division Badge in Hero card (consistent font for measure & draw!)
    if ow.get("division_num", 0) > 0:
        div_no = ow["division_num"]
        mates = [m for m in ow.get("division_members", []) if m != ow["name"]]
        mates_txt = (
            i18n.t("report.division_mates", lang, mates=", ".join(mates)) if mates else ""
        )
        div_full = i18n.t("report.division_badge", lang, num=div_no) + mates_txt
        f_div = assets.font(14, div_full)
        div_title = ui_common.fit_text_ellipsis(div_full, f_div, 510)
        bw = ui_common.text_width(div_title, f_div)
        ui_common.draw_rounded_rect_aa(
            img,
            (65, HERO_Y + 196, 65 + bw + 24, HERO_Y + 228),
            radius=6,
            fill=(48, 38, 14, 225),
            outline=(255, 195, 18, 220),
            width=1,
        )
        draw = ImageDraw.Draw(img)
        draw.text((77, HERO_Y + 202), div_title, fill=(255, 215, 60), font=f_div)

    # Divider 1
    draw.line([(620, HERO_Y + 20), (620, HERO_Y + HERO_H - 20)], fill=CARD_BORDER, width=1)

    # Middle Column: Performance (x: 645 .. 1560)
    tot_dmg_lbl = i18n.t("report.total_damage", lang)
    draw.text(
        (645, HERO_Y + 20),
        tot_dmg_lbl,
        fill=(140, 158, 178),
        font=assets.font(16, tot_dmg_lbl),
    )
    dmg_num = f"{ow['total_dmg']:,.0f}"
    draw.text((645, HERO_Y + 45), dmg_num, fill=ACCENT_CYAN_BRIGHT, font=assets.font(56))

    # Aggregated weapon breakdown (sorted descending, no duplicate tags)
    bd_agg = ow.get("damage_breakdown_agg", [])
    bd_parts = [f"{cat} {dmg:,.0f}" for cat, dmg in bd_agg if dmg > 0]
    bd_full = "   ·   ".join(bd_parts) if bd_parts else i18n.t("weapon.direct_fire", lang)
    f_bd = assets.font(15, bd_full)
    bd_str = ui_common.fit_text_ellipsis(bd_full, f_bd, 915)
    draw.text((645, HERO_Y + 120), bd_str, fill=(160, 178, 198), font=f_bd)

    stats_data = [
        (i18n.t("report.stat_frags", lang), f"{ow['frags']}", "frags.png", ENEMY_RED),
        (
            i18n.t("report.stat_planes", lang),
            f"{ow['planes_killed']}",
            "caused_avia_damage.png",
            (255, 211, 42),
        ),
        (
            i18n.t("report.stat_spotting", lang),
            f"{ow['spot_dmg']:,.0f}",
            "assisted_damage.png",
            ACCENT_CYAN,
        ),
        (
            i18n.t("report.stat_potential", lang),
            f"{ow['agro_dmg']:,.0f}",
            "blocked_damage.png",
            (112, 161, 255),
        ),
    ]

    for idx, (label, val, icon_name, color) in enumerate(stats_data):
        bx = 645 + idx * 228
        by = HERO_Y + 172
        ui_common.draw_rounded_rect_aa(
            img,
            (bx, by, bx + 215, by + 105),
            radius=10,
            fill=(26, 38, 54, 220),
            outline=(42, 60, 84, 255),
            width=1,
        )
        draw = ImageDraw.Draw(img)
        f_stat_lbl = assets.font(15, label)
        safe_lbl = ui_common.fit_text_ellipsis(label, f_stat_lbl, 142)
        draw.text((bx + 16, by + 14), safe_lbl, fill=(130, 148, 168), font=f_stat_lbl)
        val_font_sz = 26 if len(val) >= 10 else 30
        draw.text((bx + 16, by + 46), val, fill=color, font=assets.font(val_font_sz))

        ic = assets.load_counter_or_frag_icon(icon_name, (34, 34))
        if ic is not None:
            img.paste(ic, (bx + 165, by + 14), ic)

    # Divider 2
    draw.line([(1580, HERO_Y + 20), (1580, HERO_Y + HERO_H - 20)], fill=CARD_BORDER, width=1)

    # Right Column: Achievements & Ribbons (x: 1605 .. 2345, width 740px)
    avail_right_w = 740
    norm_achs = _normalize_dedup_achievements(ow.get("achievements", []))
    has_ach = bool(norm_achs)

    if has_ach:
        hdr_txt = i18n.t("report.medals_and_ribbons", lang)
        draw.text((1605, HERO_Y + 20), hdr_txt, fill=(140, 158, 178), font=assets.font(16, hdr_txt))
        n_achs = len(norm_achs)
        if n_achs <= 7:
            icon_sz = 60
            slot_w = min(98, max(76, avail_right_w // n_achs))
            for idx, (_, ach_code, cnt) in enumerate(norm_achs):
                ach_img = assets.load_achievement_icon(ach_code, (icon_sz, icon_sz))
                slot_x = 1605 + idx * slot_w
                icon_x = slot_x + (slot_w - icon_sz) // 2
                icon_cx = icon_x + icon_sz // 2
                if ach_img is not None:
                    img.paste(ach_img, (icon_x, HERO_Y + 48), ach_img)
                if cnt > 1:
                    _draw_count_pill(
                        draw, icon_x + icon_sz, HERO_Y + 48 + icon_sz, cnt, assets.font(12)
                    )
                title_raw = resolve_achievement_title(ach_code, lang)
                f_at = assets.font(13, title_raw)
                ach_title = ui_common.fit_text_ellipsis(title_raw, f_at, slot_w - 4)
                tw_a = ui_common.text_width(ach_title, f_at)
                draw.text(
                    (icon_cx - tw_a // 2, HERO_Y + 114),
                    ach_title,
                    fill=(255, 204, 0),
                    font=f_at,
                )
            r_y = HERO_Y + 148
        elif n_achs <= 9:
            icon_sz = 50
            slot_w = avail_right_w // n_achs
            for idx, (_, ach_code, cnt) in enumerate(norm_achs):
                ach_img = assets.load_achievement_icon(ach_code, (icon_sz, icon_sz))
                slot_x = 1605 + idx * slot_w
                icon_x = slot_x + (slot_w - icon_sz) // 2
                icon_cx = icon_x + icon_sz // 2
                if ach_img is not None:
                    img.paste(ach_img, (icon_x, HERO_Y + 48), ach_img)
                if cnt > 1:
                    _draw_count_pill(
                        draw, icon_x + icon_sz, HERO_Y + 48 + icon_sz, cnt, assets.font(11)
                    )
                title_raw = resolve_achievement_title(ach_code, lang)
                f_at = assets.font(12, title_raw)
                ach_title = ui_common.fit_text_ellipsis(title_raw, f_at, slot_w - 4)
                tw_a = ui_common.text_width(ach_title, f_at)
                draw.text(
                    (icon_cx - tw_a // 2, HERO_Y + 104),
                    ach_title,
                    fill=(255, 204, 0),
                    font=f_at,
                )
            r_y = HERO_Y + 138
        else:
            # 2-row compact medal grid for >9 medals; >18 displays +N overflow slot
            cols_m = min(9, math.ceil(min(n_achs, 18) / 2))
            max_slots = cols_m * 2
            icon_sz = 42
            slot_w = avail_right_w // cols_m
            has_overflow = n_achs > max_slots
            display_count = max_slots - 1 if has_overflow else n_achs

            for idx, (_, ach_code, cnt) in enumerate(norm_achs[:display_count]):
                mr, mc = divmod(idx, cols_m)
                ach_img = assets.load_achievement_icon(ach_code, (icon_sz, icon_sz))
                slot_x = 1605 + mc * slot_w
                slot_y = HERO_Y + 46 + mr * 60
                icon_x = slot_x + (slot_w - icon_sz) // 2
                icon_cx = icon_x + icon_sz // 2
                if ach_img is not None:
                    img.paste(ach_img, (icon_x, slot_y), ach_img)
                if cnt > 1:
                    _draw_count_pill(
                        draw, icon_x + icon_sz, slot_y + icon_sz, cnt, assets.font(11)
                    )
                title_raw = resolve_achievement_title(ach_code, lang)
                f_at = assets.font(11, title_raw)
                ach_title = ui_common.fit_text_ellipsis(title_raw, f_at, slot_w - 4)
                tw_a = ui_common.text_width(ach_title, f_at)
                draw.text(
                    (icon_cx - tw_a // 2, slot_y + 43),
                    ach_title,
                    fill=(255, 204, 0),
                    font=f_at,
                )

            if has_overflow:
                overflow_n = n_achs - display_count
                mr, mc = divmod(display_count, cols_m)
                slot_x = 1605 + mc * slot_w
                slot_y = HERO_Y + 46 + mr * 60
                icon_x = slot_x + (slot_w - icon_sz) // 2
                draw.rounded_rectangle(
                    (icon_x, slot_y, icon_x + icon_sz, slot_y + icon_sz),
                    radius=8,
                    fill=(30, 44, 62, 230),
                    outline=(255, 204, 0, 210),
                    width=1,
                )
                ov_txt = f"+{overflow_n}"
                f_ov = assets.font(15)
                ov_w = ui_common.text_width(ov_txt, f_ov)
                draw.text(
                    (icon_x + (icon_sz - ov_w) // 2, slot_y + (icon_sz - 18) // 2),
                    ov_txt,
                    fill=(255, 215, 60),
                    font=f_ov,
                )
            r_y = HERO_Y + 172
    else:
        hdr_txt = i18n.t("report.ribbons_and_perf", lang)
        f_hdr = assets.font(16, hdr_txt)
        draw.text((1605, HERO_Y + 20), hdr_txt, fill=(140, 158, 178), font=f_hdr)
        badge_txt = i18n.t("report.no_medals", lang)
        f_badge = assets.font(13, badge_txt)
        cap_x0 = 1605 + ui_common.text_width(hdr_txt, f_hdr) + 14
        cap_w = ui_common.text_width(badge_txt, f_badge) + 20
        draw.rounded_rectangle(
            (cap_x0, HERO_Y + 17, cap_x0 + cap_w, HERO_Y + 41),
            radius=4,
            fill=(24, 34, 46, 220),
            outline=(45, 65, 88, 220),
            width=1,
        )
        draw.text((cap_x0 + 10, HERO_Y + 21), badge_txt, fill=(130, 150, 170), font=f_badge)
        r_y = HERO_Y + 56

    # Active ribbons in priority order + overflow +N chip if exceeding grid capacity
    ow_ribbons = ow.get("ribbons", {})
    active_ribbons: list[tuple[str, int]] = []
    seen_r: set[str] = set()
    for r_key in RIBBON_ORDER:
        cnt = ow_ribbons.get(r_key, 0)
        if cnt > 0:
            active_ribbons.append((r_key, cnt))
            seen_r.add(r_key)
    for r_key, cnt in ow_ribbons.items():
        if r_key not in seen_r and cnt > 0:
            active_ribbons.append((r_key, cnt))

    r_x = 1605
    n_ribs = len(active_ribbons)
    if n_ribs <= 10:
        cols_r = 5
        chip_w, chip_h, gap_x, gap_y = 138, 44, 12, 10
    elif n_ribs <= 12:
        cols_r = 6
        chip_w, chip_h, gap_x, gap_y = 115, 40, 10, 8
    else:
        cols_r = 6
        chip_w, chip_h, gap_x, gap_y = 115, 34, 10, 6

    max_rows_r = max(1, (HERO_Y + HERO_H - 36 - r_y) // (chip_h + gap_y))
    max_chips = cols_r * max_rows_r
    ribbon_overflow = n_ribs > max_chips
    show_ribs = max_chips - 1 if ribbon_overflow else n_ribs

    last_row_used = 0
    for idx_r, (r_key, r_cnt) in enumerate(active_ribbons[:show_ribs]):
        row_idx, col_idx = divmod(idx_r, cols_r)
        last_row_used = row_idx + 1
        cx = r_x + col_idx * (chip_w + gap_x)
        cy = r_y + row_idx * (chip_h + gap_y)

        draw.rounded_rectangle(
            (cx, cy, cx + chip_w, cy + chip_h),
            radius=8,
            fill=(26, 38, 54, 220),
            outline=(42, 60, 84, 255),
            width=1,
        )
        r_icon_w = 54 if cols_r == 6 else 60
        r_icon_h = 22 if chip_h <= 36 else 26
        r_img = assets.load_ribbon_icon(r_key, (r_icon_w, r_icon_h))
        if r_img is not None:
            img.paste(r_img, (cx + 6, cy + (chip_h - r_icon_h) // 2), r_img)
        txt_r = f"×{r_cnt}"
        f_rib = assets.font(15 if cols_r == 6 else 17)
        draw.text(
            (cx + r_icon_w + 10, cy + (chip_h - 18) // 2),
            txt_r,
            fill=(245, 245, 245),
            font=f_rib,
        )

    if ribbon_overflow:
        row_idx, col_idx = divmod(show_ribs, cols_r)
        last_row_used = row_idx + 1
        cx = r_x + col_idx * (chip_w + gap_x)
        cy = r_y + row_idx * (chip_h + gap_y)
        draw.rounded_rectangle(
            (cx, cy, cx + chip_w, cy + chip_h),
            radius=8,
            fill=(30, 44, 62, 230),
            outline=(0, 206, 201, 200),
            width=1,
        )
        ov_txt = f"+{n_ribs - show_ribs}"
        f_ov = assets.font(15 if cols_r == 6 else 17)
        ov_w = ui_common.text_width(ov_txt, f_ov)
        draw.text(
            (cx + (chip_w - ov_w) // 2, cy + (chip_h - 18) // 2),
            ov_txt,
            fill=ACCENT_CYAN_BRIGHT,
            font=f_ov,
        )

    detail_y = r_y + last_row_used * (chip_h + gap_y) + 6
    if not has_ach and ow.get("planes_killed", 0) > 0 and detail_y + 24 < HERO_Y + HERO_H - 12:
        pk_info = i18n.t("report.aa_summary", lang, count=ow["planes_killed"])
        draw.text((r_x, detail_y), pk_info, fill=ACCENT_CYAN, font=assets.font(14, pk_info))
        detail_y += 22

    if ow.get("main_caliber_details") and detail_y + 18 < HERO_Y + HERO_H - 8:
        mc_parts = [f"{k} {v}" for k, v in ow["main_caliber_details"].items()]
        mc_full = i18n.t("report.main_caliber_detail", lang, detail=" · ".join(mc_parts))
        f_mc = assets.font(14, mc_full)
        mc_text = ui_common.fit_text_ellipsis(mc_full, f_mc, avail_right_w)
        draw.text((r_x, detail_y), mc_text, fill=(130, 148, 168), font=f_mc)
