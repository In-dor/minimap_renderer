"""Owner spotlight hero card renderer: identity, multi-dim KPIs, pen bar, kills & medals."""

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
    GOLD,
    HERO_H,
    HERO_Y,
    MARGIN_X,
    ReportAssets,
)

_PEN_COLORS: dict[str, tuple[int, int, int]] = {
    "citadel": (255, 71, 87),
    "penetration": (46, 213, 115),
    "overpenetration": (84, 160, 255),
    "ricochet": (164, 176, 190),
    "shatter": (255, 165, 2),
    "non_penetration": (116, 125, 140),
}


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
        fill=(14, 22, 34, 232),
        outline=(255, 210, 60, 170),
        width=1,
    )
    draw.text((right_x - cw - 3, bottom_y - pill_h), cnt_str, fill=(255, 220, 60), font=font)


def _draw_wrapped_medal_title(
    draw: ImageDraw.ImageDraw,
    title_raw: str,
    icon_cx: int,
    top_y: int,
    max_w: int,
    assets: ReportAssets,
    *,
    font_size: int = 11,
    max_lines: int = 2,
) -> None:
    f_at = assets.font(font_size, title_raw)
    if max_lines >= 2:
        lines = ui_common.wrap_text_two_lines(title_raw, f_at, max_w, max_w)
    else:
        lines = [ui_common.fit_text_ellipsis(title_raw, f_at, max_w)]
    line_step = font_size + 3
    for idx_l, line in enumerate(lines[:max_lines]):
        tw_a = ui_common.text_width(line, f_at)
        draw.text(
            (icon_cx - tw_a // 2, top_y + idx_l * line_step),
            line,
            fill=(255, 204, 0),
            font=f_at,
        )


def _draw_left_micro_capsules(
    draw: ImageDraw.ImageDraw,
    ow: dict[str, Any],
    start_x: int,
    start_y: int,
    max_x: int,
    max_y: int,
    lang: str,
    assets: ReportAssets,
) -> None:
    """Draws flowing micro-capsule metrics (distance, main hit rate, cap/def, spotted, talents)."""
    pills: list[tuple[str, tuple[int, int, int], tuple[int, int, int, int]]] = []

    dist_km = float(ow.get("distance_km", 0.0) or 0.0)
    if dist_km > 0.05:
        pills.append(
            (
                i18n.t("report.distance_traveled", lang, km=f"{dist_km:.1f}"),
                (145, 205, 255),
                (22, 36, 54, 225),
            )
        )

    main_shots = int(ow.get("main_shots", 0) or 0)
    main_hits = int(ow.get("main_hits", 0) or 0)
    hit_rate = ow.get("main_hit_rate")
    if main_shots > 0 and hit_rate is not None:
        pills.append(
            (
                i18n.t(
                    "report.main_hit_rate",
                    lang,
                    rate=f"{float(hit_rate):.1f}",
                    hits=main_hits,
                    shots=main_shots,
                ),
                ACCENT_CYAN_BRIGHT,
                (16, 44, 56, 225),
            )
        )

    caps = int(ow.get("capture_points", 0) or 0)
    defs = int(ow.get("defense_points", 0) or 0)
    if ow.get("has_cap_def_stats") and (caps > 0 or defs > 0):
        pills.append(
            (
                i18n.t("report.caps_and_def", lang, caps=caps, defs=defs),
                ALLY_GREEN,
                (18, 48, 36, 225),
            )
        )

    spotted = int(ow.get("spotted_count", 0) or 0)
    if spotted > 0:
        pills.append(
            (
                i18n.t("report.first_spotted", lang, count=spotted),
                (255, 215, 85),
                (44, 38, 18, 225),
            )
        )

    unique_triggers = ow.get("unique_triggers") or []
    if unique_triggers:
        pills.append(
            (
                i18n.t("report.unique_skill_badge", lang, count=len(unique_triggers)),
                GOLD,
                (54, 42, 14, 235),
            )
        )

    if not pills:
        return

    cx = start_x
    cy = start_y
    pill_h = 24
    gap_x = 8
    gap_y = 7
    avail_row_w = max_x - start_x

    for txt, fg, bg in pills:
        f_p = assets.font(12, txt)
        safe_txt = ui_common.fit_text_ellipsis(txt, f_p, avail_row_w - 16)
        pw = ui_common.text_width(safe_txt, f_p) + 16
        if cx > start_x and cx + pw > max_x:
            cx = start_x
            cy += pill_h + gap_y
        if cy + pill_h > max_y:
            break
        draw.rounded_rectangle(
            (cx, cy, cx + pw, cy + pill_h),
            radius=6,
            fill=bg,
            outline=(*fg, 160),
            width=1,
        )
        draw.text((cx + 8, cy + 4), safe_txt, fill=fg, font=f_p)
        cx += pw + gap_x


def _draw_penetration_bar(
    draw: ImageDraw.ImageDraw,
    pen_items: list[dict[str, Any]],
    x0: int,
    y0: int,
    width: int,
    lang: str,
    assets: ReportAssets,
) -> None:
    """Draws proportional color bar & compact legend for main-battery penetration breakdown."""
    total = sum(int(it.get("count", 0)) for it in pen_items)
    if total <= 0:
        return

    bar_lbl = i18n.t("report.pen_bar_title", lang)
    f_lbl = assets.font(12, bar_lbl)
    lbl_w = ui_common.text_width(bar_lbl, f_lbl)
    draw.text((x0, y0 - 1), bar_lbl, fill=(135, 155, 175), font=f_lbl)

    bx0 = x0 + lbl_w + 10
    bx1 = x0 + width
    bar_w = max(80, bx1 - bx0)
    bar_y0 = y0 + 2
    bar_y1 = y0 + 11
    draw.rounded_rectangle((bx0, bar_y0, bx1, bar_y1), radius=4, fill=(26, 38, 54, 220))

    cur_x = bx0
    remaining = total
    for idx, item in enumerate(pen_items):
        cnt = int(item["count"])
        if cnt <= 0:
            continue
        col = _PEN_COLORS.get(item["key"], (160, 175, 190))
        if idx == len(pen_items) - 1 or remaining <= cnt:
            seg_x1 = bx1
        else:
            seg_w = max(4, round(bar_w * (cnt / total)))
            seg_x1 = min(bx1, cur_x + seg_w)
        if seg_x1 > cur_x:
            draw.rectangle((cur_x, bar_y0, seg_x1, bar_y1), fill=(*col, 240))
            cur_x = seg_x1
        remaining -= cnt

    # Compact legend under bar
    ly = y0 + 16
    lx = x0
    for item in pen_items:
        cnt = int(item["count"])
        if cnt <= 0:
            continue
        col = _PEN_COLORS.get(item["key"], (160, 175, 190))
        txt = f"{item['label']} {cnt}"
        f_it = assets.font(11, txt)
        tw = ui_common.text_width(txt, f_it)
        if lx + 12 + tw > x0 + width:
            break
        draw.ellipse((lx, ly + 3, lx + 7, ly + 10), fill=col)
        draw.text((lx + 10, ly), txt, fill=(168, 184, 202), font=f_it)
        lx += 10 + tw + 14


def _draw_sunk_targets_strip(
    img: Image.Image,
    sunk_targets: list[dict[str, Any]],
    x0: int,
    y0: int,
    width: int,
    lang: str,
    assets: ReportAssets,
) -> None:
    """Draws recorder's sunk-targets list (up to 5 chips + '+N') reusing frag_icons/."""
    if not sunk_targets:
        return
    draw = ImageDraw.Draw(img)
    lbl = i18n.t("report.sunk_targets_title", lang)
    f_lbl = assets.font(13, lbl)
    lbl_w = ui_common.text_width(lbl, f_lbl)
    draw.text((x0, y0 + 6), lbl, fill=(255, 128, 140), font=f_lbl)

    cx = x0 + lbl_w + 12
    max_x = x0 + width
    chip_h = 26
    max_show = 5
    overflow = max(0, len(sunk_targets) - max_show)
    shown = sunk_targets[:max_show]

    # Reserve space for +N chip if overflow exists
    ov_reserve = 44 if overflow > 0 else 0
    avail_for_chips = max(120, max_x - cx - ov_reserve)
    per_chip_budget = max(96, (avail_for_chips - max(0, len(shown) - 1) * 7) // max(1, len(shown)))

    drawn_count = 0
    for target in shown:
        t_sec = int(target.get("time_sec", 0))
        t_str = f"{t_sec // 60:02d}:{t_sec % 60:02d}"
        tier = str(target.get("tier", ""))
        ship = str(target.get("ship_name", ""))
        label_full = f"{tier} {ship} {t_str}".strip()
        f_ch = assets.font(12, label_full)
        safe_txt = ui_common.fit_text_ellipsis(label_full, f_ch, max(48, per_chip_budget - 30))
        cw = min(per_chip_budget, ui_common.text_width(safe_txt, f_ch) + 30)
        if cx + cw > max_x - ov_reserve:
            break
        draw.rounded_rectangle(
            (cx, y0, cx + cw, y0 + chip_h),
            radius=6,
            fill=(44, 20, 28, 225),
            outline=(215, 62, 78, 195),
            width=1,
        )
        ico_name = str(target.get("icon", "frags.png"))
        ico = assets.resman.load_image_fallback(
            [ico_name, "frags.png"], path="frag_icons", size=(16, 16)
        )
        if ico is not None:
            img.paste(ico, (cx + 6, y0 + (chip_h - 16) // 2), ico)
        draw = ImageDraw.Draw(img)
        draw.text((cx + 25, y0 + 5), safe_txt, fill=(248, 232, 236), font=f_ch)
        cx += cw + 7
        drawn_count += 1

    rem = len(sunk_targets) - drawn_count
    if rem > 0 and cx + 32 <= max_x:
        ov_txt = f"+{rem}"
        f_ov = assets.font(12, ov_txt)
        ov_w = max(32, ui_common.text_width(ov_txt, f_ov) + 14)
        draw.rounded_rectangle(
            (cx, y0, cx + ov_w, y0 + chip_h),
            radius=6,
            fill=(58, 26, 36, 230),
            outline=(255, 110, 125, 220),
            width=1,
        )
        tw = ui_common.text_width(ov_txt, f_ov)
        draw.text((cx + (ov_w - tw) // 2, y0 + 5), ov_txt, fill=(255, 205, 210), font=f_ov)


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

    # Left Column: Identity + Division + Micro-Capsule Metrics Bar (x: 65 .. 600)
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
    draw.text((65, HERO_Y + 20), tag_ship, fill=ACCENT_CYAN, font=f_tag_ship)

    ship_font = assets.font(42, ow["ship_name"])
    safe_hero_ship = ui_common.fit_text_ellipsis(ow["ship_name"], ship_font, 535)
    draw.text((65, HERO_Y + 48), safe_hero_ship, fill=(255, 255, 255), font=ship_font)

    px = 65
    if ow["clan"]:
        c_col = ui_common.unpack_color(ow.get("clan_color", 0))
        c_tag = f"[{ow['clan']}] "
        f_clan = assets.font(23, c_tag)
        draw.text((px, HERO_Y + 108), c_tag, fill=c_col, font=f_clan)
        px += ui_common.text_width(c_tag, f_clan)
    name_font = assets.font(23, ow["name"])
    safe_owner_name = ui_common.fit_text_ellipsis(ow["name"], name_font, max(60, 600 - px))
    draw.text((px, HERO_Y + 108), safe_owner_name, fill=(240, 244, 248), font=name_font)

    # Survival status (consistent font for measure & draw!)
    if ow["is_sunk"]:
        st_full = i18n.t("report.sunk_by", lang, killer=ow.get("killer_name", ""))
        st_color = (255, 107, 129)
    else:
        st_full = i18n.t("report.survived", lang)
        st_color = ALLY_GREEN
    f_status = assets.font(16, st_full)
    st_text = ui_common.fit_text_ellipsis(st_full, f_status, 535)
    draw.text((65, HERO_Y + 146), st_text, fill=st_color, font=f_status)

    # Owner Division Badge in Hero card (uses anonymized division_members when --anon)
    caps_top_y = HERO_Y + 184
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
            (65, HERO_Y + 178, 65 + bw + 24, HERO_Y + 208),
            radius=6,
            fill=(48, 38, 14, 225),
            outline=(255, 195, 18, 220),
            width=1,
        )
        draw = ImageDraw.Draw(img)
        draw.text((77, HERO_Y + 184), div_title, fill=(255, 215, 60), font=f_div)
        caps_top_y = HERO_Y + 220

    _draw_left_micro_capsules(
        draw,
        ow,
        start_x=65,
        start_y=caps_top_y,
        max_x=602,
        max_y=HERO_Y + HERO_H - 12,
        lang=lang,
        assets=assets,
    )

    # Divider 1
    draw.line([(620, HERO_Y + 20), (620, HERO_Y + HERO_H - 20)], fill=CARD_BORDER, width=1)

    # Middle Column: Performance + Penetration Bar + 4 KPI Cards + Sunk Targets (x: 645 .. 1560)
    tot_dmg_lbl = i18n.t("report.total_damage", lang)
    draw.text(
        (645, HERO_Y + 16),
        tot_dmg_lbl,
        fill=(140, 158, 178),
        font=assets.font(15, tot_dmg_lbl),
    )
    dmg_num = f"{ow['total_dmg']:,.0f}"
    draw.text((645, HERO_Y + 38), dmg_num, fill=ACCENT_CYAN_BRIGHT, font=assets.font(50))

    # Aggregated weapon breakdown
    bd_agg = ow.get("damage_breakdown_agg", [])
    bd_parts = [f"{cat} {dmg:,.0f}" for cat, dmg in bd_agg if dmg > 0]
    bd_full = "   ·   ".join(bd_parts) if bd_parts else i18n.t("weapon.direct_fire", lang)
    f_bd = assets.font(14, bd_full)
    bd_str = ui_common.fit_text_ellipsis(bd_full, f_bd, 915)
    draw.text((645, HERO_Y + 94), bd_str, fill=(160, 178, 198), font=f_bd)

    # Main battery penetration color bar (when main battery hits present)
    pen_items = ow.get("main_caliber_penetration") or []
    if pen_items:
        _draw_penetration_bar(draw, pen_items, 645, HERO_Y + 120, 915, lang, assets)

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

    stat_y = HERO_Y + 162 if (pen_items or ow.get("sunk_targets")) else HERO_Y + 172
    stat_h = 88 if ow.get("sunk_targets") else 102

    for idx, (label, val, icon_name, color) in enumerate(stats_data):
        bx = 645 + idx * 228
        by = stat_y
        ui_common.draw_rounded_rect_aa(
            img,
            (bx, by, bx + 215, by + stat_h),
            radius=10,
            fill=(26, 38, 54, 220),
            outline=(42, 60, 84, 255),
            width=1,
        )
        draw = ImageDraw.Draw(img)
        f_stat_lbl = assets.font(15, label)
        safe_lbl = ui_common.fit_text_ellipsis(label, f_stat_lbl, 142)
        draw.text((bx + 16, by + 12), safe_lbl, fill=(130, 148, 168), font=f_stat_lbl)

        # Auto downshift font size for >7 digits (e.g. 10,000,000) and guard card width
        digit_cnt = sum(1 for ch in val if ch.isdigit())
        val_font_sz = 24 if digit_cnt > 7 else (26 if digit_cnt == 7 else 30)
        f_val = assets.font(val_font_sz)
        while val_font_sz > 20 and ui_common.text_width(val, f_val) > 184:
            val_font_sz -= 2
            f_val = assets.font(val_font_sz)
        draw.text((bx + 16, by + 42), val, fill=color, font=f_val)

        ic = assets.load_counter_or_frag_icon(icon_name, (34, 34))
        if ic is not None:
            img.paste(ic, (bx + 165, by + 12), ic)

    # Recorder sunk targets strip (up to 5 chips + '+N')
    sunk_targets = ow.get("sunk_targets") or []
    if sunk_targets:
        _draw_sunk_targets_strip(img, sunk_targets, 645, HERO_Y + 266, 915, lang, assets)
        draw = ImageDraw.Draw(img)

    # Divider 2
    draw.line([(1580, HERO_Y + 20), (1580, HERO_Y + HERO_H - 20)], fill=CARD_BORDER, width=1)

    # Right Column: Achievements (2-line wrapped titles, size=11) & Ribbons (x: 1605 .. 2345)
    avail_right_w = 740
    norm_achs = _normalize_dedup_achievements(ow.get("achievements", []))
    has_ach = bool(norm_achs)

    if has_ach:
        hdr_txt = i18n.t("report.medals_and_ribbons", lang)
        draw.text((1605, HERO_Y + 18), hdr_txt, fill=(140, 158, 178), font=assets.font(16, hdr_txt))
        n_achs = len(norm_achs)
        if n_achs <= 7:
            icon_sz = 56
            slot_w = min(102, max(80, avail_right_w // n_achs))
            for idx, (_, ach_code, cnt) in enumerate(norm_achs):
                ach_img = assets.load_achievement_icon(ach_code, (icon_sz, icon_sz))
                slot_x = 1605 + idx * slot_w
                icon_x = slot_x + (slot_w - icon_sz) // 2
                icon_cx = icon_x + icon_sz // 2
                if ach_img is not None:
                    img.paste(ach_img, (icon_x, HERO_Y + 46), ach_img)
                if cnt > 1:
                    _draw_count_pill(
                        draw, icon_x + icon_sz, HERO_Y + 46 + icon_sz, cnt, assets.font(12)
                    )
                title_raw = resolve_achievement_title(ach_code, lang)
                _draw_wrapped_medal_title(
                    draw,
                    title_raw,
                    icon_cx,
                    HERO_Y + 106,
                    slot_w - 4,
                    assets,
                    font_size=11,
                    max_lines=2,
                )
            r_y = HERO_Y + 144
        elif n_achs <= 9:
            icon_sz = 48
            slot_w = avail_right_w // n_achs
            for idx, (_, ach_code, cnt) in enumerate(norm_achs):
                ach_img = assets.load_achievement_icon(ach_code, (icon_sz, icon_sz))
                slot_x = 1605 + idx * slot_w
                icon_x = slot_x + (slot_w - icon_sz) // 2
                icon_cx = icon_x + icon_sz // 2
                if ach_img is not None:
                    img.paste(ach_img, (icon_x, HERO_Y + 46), ach_img)
                if cnt > 1:
                    _draw_count_pill(
                        draw, icon_x + icon_sz, HERO_Y + 46 + icon_sz, cnt, assets.font(11)
                    )
                title_raw = resolve_achievement_title(ach_code, lang)
                _draw_wrapped_medal_title(
                    draw,
                    title_raw,
                    icon_cx,
                    HERO_Y + 98,
                    slot_w - 4,
                    assets,
                    font_size=11,
                    max_lines=2,
                )
            r_y = HERO_Y + 136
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
                slot_y = HERO_Y + 44 + mr * 60
                icon_x = slot_x + (slot_w - icon_sz) // 2
                icon_cx = icon_x + icon_sz // 2
                if ach_img is not None:
                    img.paste(ach_img, (icon_x, slot_y), ach_img)
                if cnt > 1:
                    _draw_count_pill(
                        draw, icon_x + icon_sz, slot_y + icon_sz, cnt, assets.font(11)
                    )
                title_raw = resolve_achievement_title(ach_code, lang)
                _draw_wrapped_medal_title(
                    draw,
                    title_raw,
                    icon_cx,
                    slot_y + 43,
                    slot_w - 4,
                    assets,
                    font_size=11,
                    max_lines=1,
                )

            if has_overflow:
                overflow_n = n_achs - display_count
                mr, mc = divmod(display_count, cols_m)
                slot_x = 1605 + mc * slot_w
                slot_y = HERO_Y + 44 + mr * 60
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
            r_y = HERO_Y + 170
    else:
        hdr_txt = i18n.t("report.ribbons_and_perf", lang)
        f_hdr = assets.font(16, hdr_txt)
        draw.text((1605, HERO_Y + 18), hdr_txt, fill=(140, 158, 178), font=f_hdr)
        badge_txt = i18n.t("report.no_medals", lang)
        f_badge = assets.font(13, badge_txt)
        cap_x0 = 1605 + ui_common.text_width(hdr_txt, f_hdr) + 14
        max_cap_w = max(80, 1605 + avail_right_w - cap_x0)
        safe_badge = ui_common.fit_text_ellipsis(badge_txt, f_badge, max_cap_w - 20)
        cap_w = ui_common.text_width(safe_badge, f_badge) + 20
        draw.rounded_rectangle(
            (cap_x0, HERO_Y + 15, cap_x0 + cap_w, HERO_Y + 39),
            radius=4,
            fill=(24, 34, 46, 220),
            outline=(45, 65, 88, 220),
            width=1,
        )
        draw.text((cap_x0 + 10, HERO_Y + 19), safe_badge, fill=(130, 150, 170), font=f_badge)
        r_y = HERO_Y + 54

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

    max_rows_r = max(1, (HERO_Y + HERO_H - 30 - r_y) // (chip_h + gap_y))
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
    if not has_ach and ow.get("planes_killed", 0) > 0 and detail_y + 22 < HERO_Y + HERO_H - 10:
        pk_info = i18n.t("report.aa_summary", lang, count=ow["planes_killed"])
        draw.text((r_x, detail_y), pk_info, fill=ACCENT_CYAN, font=assets.font(14, pk_info))
        detail_y += 22

    if not pen_items and ow.get("main_caliber_details") and detail_y + 18 < HERO_Y + HERO_H - 8:
        mc_parts = [f"{k} {v}" for k, v in ow["main_caliber_details"].items()]
        mc_full = i18n.t("report.main_caliber_detail", lang, detail=" · ".join(mc_parts))
        f_mc = assets.font(14, mc_full)
        mc_text = ui_common.fit_text_ellipsis(mc_full, f_mc, avail_right_w)
        draw.text((r_x, detail_y), mc_text, fill=(130, 148, 168), font=f_mc)


__all__ = ["render_hero_card"]
