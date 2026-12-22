"""Dual-team scoreboard panels renderer with class silhouette bar and --compact-ops folding."""

from __future__ import annotations

from typing import Any

from PIL import Image, ImageDraw

from renderer import i18n, ui_common
from renderer.const import SPECIES_ORDER
from renderer.const import TIER_ROMAN_REPORT as TIER_ROMAN
from renderer.report.model import SPECIES_SHORT
from renderer.report.theme import (
    ACCENT_CYAN,
    ALLY_GREEN,
    CARD_BG,
    CARD_BORDER,
    CARD_HEADER_BG,
    COLUMN_GAP,
    ENEMY_RED,
    GOLD,
    HALF_W,
    MARGIN_X,
    PANEL_Y,
    ReportAssets,
)

_ALL_SPECIES_ORDER = (*SPECIES_ORDER, "Auxiliary")


def apply_compact_ops_folding(
    allies: list[dict[str, Any]],
    enemies: list[dict[str, Any]],
    *,
    enabled: bool = False,
    is_operation: bool = False,
    top_limit: int = 15,
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """Hierarchically folds low-threat AI waves in large (>15 enemy) PvE/Operation matches.

    Keeps all non-bots, all ``frags > 0`` ships, any ship that killed the owner, plus top
    damage AI up to ``max(len(allies), top_limit)`` (excluding 0-dmg & 0-frag AI), and folds
    the rest into a single summary dict.
    """
    if not enabled or len(enemies) <= top_limit:
        return enemies, None

    bot_count = sum(1 for p in enemies if p.get("is_bot"))
    if not is_operation and bot_count < len(enemies) // 2:
        return enemies, None

    protected_ids: set[int] = set()
    for idx, p in enumerate(enemies):
        if (not p.get("is_bot")) or int(p.get("frags", 0)) > 0 or p.get("killed_owner"):
            protected_ids.add(idx)

    # Active remaining AI (damage > 0) sorted by damage desc
    active_candidates = [
        idx
        for idx, p in enumerate(enemies)
        if idx not in protected_ids and float(p.get("damage_dealt", 0.0)) > 0.0
    ]
    active_candidates.sort(
        key=lambda i: (
            float(enemies[i].get("damage_dealt", 0.0)),
            int(enemies[i].get("base_xp", 0)),
        ),
        reverse=True,
    )

    cap = max(len(allies), top_limit)
    keep_ids = set(protected_ids)
    for idx in active_candidates:
        if len(keep_ids) >= cap:
            break
        keep_ids.add(idx)

    if len(keep_ids) >= len(enemies):
        return enemies, None

    kept = [p for idx, p in enumerate(enemies) if idx in keep_ids]
    folded = [p for idx, p in enumerate(enemies) if idx not in keep_ids]
    summary = {
        "count": len(folded),
        "sunk": sum(1 for p in folded if p.get("is_sunk")),
        "alive": sum(1 for p in folded if not p.get("is_sunk")),
        "damage": sum(float(p.get("damage_dealt", 0.0)) for p in folded),
        "frags": sum(int(p.get("frags", 0)) for p in folded),
        "planes": sum(int(p.get("planes_killed", 0)) for p in folded),
    }
    return kept, summary


def _normalize_player_medals(raw_medals: Any) -> list[tuple[int, str, int]]:
    ordered: list[str] = []
    agg: dict[str, list[Any]] = {}
    for item in raw_medals or ():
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


def _draw_class_survival_bar(
    img: Image.Image,
    start_x: int,
    bar_y: int,
    full_plist: list[dict[str, Any]],
    team_color: tuple[int, int, int],
    assets: ReportAssets,
) -> None:
    """Draws per-ship survival silhouettes (<=20 ships) or class count badges (>20 ships)."""
    lang = assets.lang
    pdraw = ImageDraw.Draw(img)
    pdraw.rectangle(
        (start_x + 1, bar_y, start_x + HALF_W - 1, bar_y + 28),
        fill=(15, 22, 33, 220),
    )
    pdraw.line(
        [(start_x + 14, bar_y + 28), (start_x + HALF_W - 14, bar_y + 28)],
        fill=(28, 42, 60, 255),
        width=1,
    )

    alive_total = sum(1 for p in full_plist if not p.get("is_sunk"))
    total_ships = len(full_plist)
    ratio_txt = i18n.t("report.alive_ratio", lang, alive=alive_total, total=total_ships)
    f_ratio = assets.font(12, ratio_txt)
    ratio_w = ui_common.text_width(ratio_txt, f_ratio)
    pdraw.text(
        (start_x + HALF_W - 22 - ratio_w, bar_y + 6),
        ratio_txt,
        fill=team_color if alive_total > 0 else (120, 134, 150),
        font=f_ratio,
    )

    species_rank = {sp: idx for idx, sp in enumerate(_ALL_SPECIES_ORDER)}
    cx = start_x + 22
    max_x = start_x + HALF_W - 32 - ratio_w

    if total_ships <= 20:
        ordered = sorted(
            full_plist,
            key=lambda p: (
                species_rank.get(p.get("species", ""), 99),
                1 if p.get("is_sunk") else 0,
            ),
        )
        ico_w, ico_h = 24, 13
        gap = 6
        if ordered and len(ordered) * (ico_w + gap) > (max_x - cx):
            ico_w, ico_h, gap = 20, 11, 4
        for p in ordered:
            if cx + ico_w > max_x:
                break
            sp = str(p.get("species", "Battleship"))
            is_sunk = bool(p.get("is_sunk"))
            ico = assets.load_tinted_ship_icon(sp, team_color, ico_w, ico_h)
            if ico is not None:
                if is_sunk:
                    a = ico.getchannel("A").point(lambda v: int(v * 0.30))
                    ico.putalpha(a)
                img.alpha_composite(ico, (cx, bar_y + (28 - ico_h) // 2))
            cx += ico_w + gap
    else:
        f_badge = assets.font(12, "BB 0/99")
        for sp in _ALL_SPECIES_ORDER:
            sp_ships = [p for p in full_plist if p.get("species") == sp]
            if not sp_ships:
                continue
            sp_alive = sum(1 for p in sp_ships if not p.get("is_sunk"))
            sp_tot = len(sp_ships)
            short = SPECIES_SHORT.get(sp, sp[:2].upper())
            badge_txt = f"{short} {sp_alive}/{sp_tot}"
            tw = ui_common.text_width(badge_txt, f_badge)
            bw = 26 + tw + 12
            if cx + bw > max_x:
                break
            fg = team_color if sp_alive > 0 else (120, 134, 150)
            bg = (22, 34, 48, 230) if sp_alive > 0 else (18, 26, 38, 190)
            pdraw.rounded_rectangle(
                (cx, bar_y + 4, cx + bw, bar_y + 24),
                radius=5,
                fill=bg,
                outline=(*fg, 140),
                width=1,
            )
            ico = assets.load_tinted_ship_icon(sp, fg, 18, 10)
            if ico is not None:
                img.alpha_composite(ico, (cx + 6, bar_y + 9))
            pdraw = ImageDraw.Draw(img)
            pdraw.text((cx + 28, bar_y + 6), badge_txt, fill=fg, font=f_badge)
            cx += bw + 10


def _render_single_team_panel(
    img: Image.Image,
    start_x: int,
    panel_y: int,
    panel_h: int,
    max_rows: int,
    row_h: int,
    team_name: str,
    team_color: tuple[int, int, int],
    team_dmg: float,
    team_k: int,
    team_pk: int,
    plist: list[dict[str, Any]],
    full_plist: list[dict[str, Any]],
    ally_team_id: int,
    max_match_dmg: float,
    has_pb: bool,
    use_raw_xp: bool,
    assets: ReportAssets,
    num_divs: int = 0,
    is_winning_side: bool = False,
    folded_summary: dict[str, Any] | None = None,
) -> None:
    lang = assets.lang
    p_box = (start_x, panel_y, start_x + HALF_W, panel_y + panel_h)
    ui_common.draw_rounded_rect_aa(
        img, p_box, radius=12, fill=CARD_BG, outline=CARD_BORDER, width=1
    )

    ui_common.draw_rounded_rect_aa(
        img,
        (start_x, panel_y, start_x + HALF_W, panel_y + 52),
        radius=12,
        fill=CARD_HEADER_BG,
        corners=(True, True, False, False),
    )
    ui_common.draw_rounded_rect_aa(
        img,
        (start_x, panel_y, start_x + 8, panel_y + 52),
        radius=12,
        fill=(*team_color, 255),
        corners=(True, False, False, False),
    )
    pdraw = ImageDraw.Draw(img)

    f_tname = assets.font(21, team_name)
    safe_tname = ui_common.fit_text_ellipsis(team_name, f_tname, 520)
    pdraw.text((start_x + 25, panel_y + 14), safe_tname, fill=(255, 255, 255), font=f_tname)

    div_str = i18n.t("report.team_divs", lang, count=num_divs) if num_divs > 0 else ""
    team_summary = (
        i18n.t("report.team_summary", lang, frags=team_k, planes=team_pk, damage=f"{team_dmg:,.0f}")
        + div_str
    )
    f_sum = assets.font(16, team_summary)
    sum_safe = ui_common.fit_text_ellipsis(team_summary, f_sum, 560)
    sum_w = ui_common.text_width(sum_safe, f_sum)
    pdraw.text(
        (start_x + HALF_W - 22 - sum_w, panel_y + 16),
        sum_safe,
        fill=team_color,
        font=f_sum,
    )

    # Ship class survival silhouette bar right below team header (height 28px)
    _draw_class_survival_bar(img, start_x, panel_y + 52, full_plist, team_color, assets)
    pdraw = ImageDraw.Draw(img)

    # Column Subheaders (all numeric headers share right-aligned anchors with their values)
    col_y = panel_y + 88
    hdr_col = (110, 128, 148)

    def _draw_hdr_left(left_x: int, txt: str, color=hdr_col) -> None:
        fh = assets.font(14, txt)
        pdraw.text((left_x, col_y), txt, fill=color, font=fh)

    def _draw_hdr_center(center_x: int, txt: str, color=hdr_col) -> None:
        fh = assets.font(14, txt)
        pdraw.text((center_x - ui_common.text_width(txt, fh) // 2, col_y), txt, fill=color, font=fh)

    def _draw_hdr_right(right_x: int, txt: str, color=hdr_col) -> None:
        fh = assets.font(14, txt)
        pdraw.text((right_x - ui_common.text_width(txt, fh), col_y), txt, fill=color, font=fh)

    if has_pb:
        _draw_hdr_left(start_x + 18, i18n.t("report.col_ship", lang))
        _draw_hdr_left(start_x + 222, i18n.t("report.col_player", lang))
        _draw_hdr_center(start_x + 470, i18n.t("report.col_frags", lang))
        _draw_hdr_center(start_x + 511, i18n.t("report.col_planes", lang))
        _draw_hdr_right(start_x + 630, i18n.t("report.col_damage", lang))
        _draw_hdr_right(start_x + 714, i18n.t("report.col_spotting", lang))
        _draw_hdr_right(start_x + 798, i18n.t("report.col_received", lang))
        _draw_hdr_right(start_x + 892, i18n.t("report.col_potential", lang))
        if use_raw_xp:
            xp_hdr = i18n.t("report.col_raw_xp", lang)
            xp_hdr_col = (180, 200, 225)
        else:
            xp_hdr_key = "report.col_base_xp_win" if is_winning_side else "report.col_base_xp"
            xp_hdr = i18n.t(xp_hdr_key, lang)
            xp_hdr_col = (215, 195, 110) if is_winning_side else hdr_col
        _draw_hdr_right(start_x + 964, xp_hdr, color=xp_hdr_col)
        _draw_hdr_left(start_x + 978, i18n.t("report.col_status_honors", lang))
    else:
        _draw_hdr_left(start_x + 18, i18n.t("report.col_ship", lang))
        _draw_hdr_left(start_x + 275, i18n.t("report.col_player", lang))
        _draw_hdr_center(start_x + 599, i18n.t("report.col_frags", lang))
        _draw_hdr_center(start_x + 655, i18n.t("report.col_planes", lang))
        _draw_hdr_right(start_x + 820, i18n.t("report.col_damage", lang))
        _draw_hdr_right(start_x + 950, i18n.t("report.col_received", lang))
        _draw_hdr_left(start_x + 980, i18n.t("report.col_status_honors", lang))

    pdraw.line(
        [(start_x + 20, col_y + 24), (start_x + HALF_W - 20, col_y + 24)],
        fill=(28, 42, 60, 255),
        width=1,
    )

    row_y = col_y + 32
    f_num16 = assets.font(16)
    f_num15 = assets.font(15)
    f_num14 = assets.font(14)
    f_num13 = assets.font(13)

    for idx, p in enumerate(plist):
        ry = row_y + idx * row_h
        div_num = p.get("division_num", 0)
        is_own_div = p.get("is_owner_division", False)
        row_box = (start_x + 10, ry - 3, start_x + HALF_W - 10, ry + row_h - 7)

        if p["is_owner"]:
            ui_common.draw_rounded_rect_aa(
                img, row_box, radius=8, fill=(20, 48, 62, 235), outline=(0, 235, 255, 255), width=1
            )
            pdraw = ImageDraw.Draw(img)
        elif is_own_div:
            ui_common.draw_rounded_rect_aa(
                img, row_box, radius=8, fill=(35, 30, 16, 185), outline=(243, 156, 18, 170), width=1
            )
            pdraw = ImageDraw.Draw(img)
        elif idx % 2 == 1:
            pdraw.rounded_rectangle(row_box, radius=8, fill=(20, 29, 42, 160))

        if div_num > 0:
            if is_own_div:
                strip_col = (255, 195, 18)
            elif p["team_id"] == ally_team_id:
                strip_col = ALLY_GREEN
            else:
                enemy_strip_cols = [ENEMY_RED, (218, 92, 235), (243, 156, 18)]
                strip_col = enemy_strip_cols[(div_num - 1) % len(enemy_strip_cols)]
            pdraw.rounded_rectangle(
                (start_x + 10, ry + 4, start_x + 15, ry + row_h - 14), radius=2, fill=strip_col
            )

        tier = TIER_ROMAN.get(p["level"], str(p["level"]))
        ship_label = f"{tier} {p['ship_name']}"

        if p["is_sunk"]:
            name_color = (175, 185, 195)
            ship_color = (155, 168, 180)
        else:
            name_color = (255, 255, 255)
            ship_color = (235, 242, 250)

        if p["is_owner"]:
            name_color = (0, 235, 255)
            icon_tint = (0, 235, 255)
        elif is_own_div:
            name_color = (255, 215, 60) if not p["is_sunk"] else (210, 180, 80)
            icon_tint = (255, 205, 50)
        else:
            icon_tint = (
                team_color
                if not p["is_sunk"]
                else (
                    max(40, int(team_color[0] * 0.68)),
                    max(40, int(team_color[1] * 0.68)),
                    max(40, int(team_color[2] * 0.68)),
                )
            )

        sp_icon = assets.load_tinted_ship_icon(p["species"], icon_tint, 24, 13)
        if sp_icon is not None:
            img.paste(sp_icon, (start_x + 20, ry + 13), sp_icon)
        else:
            spec_fb = SPECIES_SHORT.get(p["species"], "SH")
            pdraw.text((start_x + 20, ry + 10), spec_fb, fill=icon_tint, font=f_num13)

        ship_max_w = 166 if has_pb else 218
        f_ship = assets.font(16 if has_pb else 17, ship_label)
        safe_ship = ui_common.fit_text_ellipsis(ship_label, f_ship, ship_max_w)
        pdraw.text((start_x + 48, ry + 8), safe_ship, fill=ship_color, font=f_ship)

        # Player name slot
        px_cur = start_x + (222 if has_pb else 275)
        name_slot_end = start_x + (446 if has_pb else 575)

        if div_num > 0:
            b_text = i18n.t("report.div_short", lang, num=div_num)
            f_b = assets.font(13, b_text)
            bw = ui_common.text_width(b_text, f_b)
            badge_w = max(34, bw + 12)
            badge_h = 22
            badge_box = (px_cur, ry + 7, px_cur + badge_w, ry + 7 + badge_h)
            if is_own_div:
                b_fill, b_out, t_col = (65, 48, 12, 240), (255, 195, 18, 255), (255, 215, 50)
            elif p["team_id"] == ally_team_id:
                b_fill, b_out, t_col = (15, 52, 35, 240), (46, 213, 115, 255), ALLY_GREEN
            else:
                enemy_badges = [
                    ((60, 20, 26, 240), (255, 71, 87, 255), (255, 110, 120)),
                    ((52, 20, 58, 240), (218, 92, 235, 255), (230, 130, 240)),
                    ((58, 36, 12, 240), (243, 156, 18, 255), (250, 175, 45)),
                ]
                b_fill, b_out, t_col = enemy_badges[(div_num - 1) % len(enemy_badges)]

            pdraw.rounded_rectangle(badge_box, radius=4, fill=b_fill, outline=b_out, width=1)
            pdraw.text((px_cur + (badge_w - bw) // 2, ry + 9), b_text, fill=t_col, font=f_b)
            px_cur += badge_w + 6

        if p["clan"]:
            c_col = ui_common.unpack_color(p.get("clan_color", 0))
            c_tag = f"[{p['clan']}] "
            f_clan = assets.font(15, c_tag)
            c_w = ui_common.text_width(c_tag, f_clan)
            if px_cur + c_w + 35 < name_slot_end:
                pdraw.text((px_cur, ry + 8), c_tag, fill=c_col, font=f_clan)
                px_cur += c_w

        f_pname = assets.font(16, p["name"])
        safe_pname = ui_common.fit_text_ellipsis(
            p["name"], f_pname, max(24, name_slot_end - px_cur)
        )
        pdraw.text((px_cur, ry + 8), safe_pname, fill=name_color, font=f_pname)

        # Frags
        k = p["frags"]
        frag_x = start_x + (456 if has_pb else 585)
        if k > 0:
            k_box = (frag_x, ry + 7, frag_x + 28, ry + 35)
            k_bg = ENEMY_RED if k >= 2 else (230, 126, 34)
            pdraw.rounded_rectangle(k_box, radius=5, fill=k_bg)
            kw = ui_common.text_width(f"{k}", f_num15)
            pdraw.text((frag_x + 14 - kw // 2, ry + 9), f"{k}", fill=(255, 255, 255), font=f_num15)
        else:
            pdraw.text((frag_x + 10, ry + 8), "-", fill=(75, 90, 110), font=f_num16)

        # Planes Killed
        pk = p.get("planes_killed", 0)
        plane_x = start_x + (496 if has_pb else 640)
        if pk > 0:
            pk_box = (plane_x, ry + 7, plane_x + 30, ry + 35)
            pk_bg = (16, 52, 68, 240)
            pk_out = (0, 206, 201, 240) if pk >= 15 else (0, 160, 180, 180)
            pk_col = (0, 235, 255) if pk >= 15 else (180, 230, 245)
            pdraw.rounded_rectangle(pk_box, radius=5, fill=pk_bg, outline=pk_out, width=1)
            pkw = ui_common.text_width(f"{pk}", f_num14)
            pdraw.text((plane_x + 15 - pkw // 2, ry + 9), f"{pk}", fill=pk_col, font=f_num14)
        else:
            pdraw.text((plane_x + 11, ry + 8), "-", fill=(75, 90, 110), font=f_num16)

        # Damage Dealt + normalized data bar
        dmg_right_x = start_x + (630 if has_pb else 820)
        dmg_bar_left = start_x + (542 if has_pb else 700)
        dmg_ratio = max(0.0, min(1.0, p["damage_dealt"] / max_match_dmg))
        if dmg_ratio > 0:
            bar_w = max(3, round((dmg_right_x - dmg_bar_left) * dmg_ratio))
            bar_col = (0, 225, 255, 115) if p["is_owner"] else (*team_color, 90)
            pdraw.rounded_rectangle(
                (dmg_bar_left, ry + 32, dmg_right_x, ry + 36), radius=2, fill=(28, 40, 56, 120)
            )
            pdraw.rounded_rectangle(
                (dmg_right_x - bar_w, ry + 32, dmg_right_x, ry + 36), radius=2, fill=bar_col
            )

        d_val = f"{p['damage_dealt']:,.0f}"
        d_col = (
            (0, 235, 255)
            if p["damage_dealt"] > 100000
            else ((245, 245, 245) if p["damage_dealt"] > 50000 else (165, 180, 195))
        )
        dw = ui_common.text_width(d_val, f_num16)
        pdraw.text((dmg_right_x - dw, ry + 7), d_val, fill=d_col, font=f_num16)

        if has_pb:
            sp_dmg = p.get("spotting_damage", 0)
            sp_val = f"{sp_dmg:,d}" if sp_dmg > 0 else "-"
            sp_col = (0, 215, 210) if sp_dmg >= 60000 else (145, 172, 195)
            spw = ui_common.text_width(sp_val, f_num16)
            pdraw.text((start_x + 714 - spw, ry + 7), sp_val, fill=sp_col, font=f_num16)

            t_val = f"{p['damage_taken']:,.0f}"
            tw = ui_common.text_width(t_val, f_num16)
            pdraw.text((start_x + 798 - tw, ry + 7), t_val, fill=(150, 165, 180), font=f_num16)

            agro_dmg = p.get("potential_damage", 0)
            agro_val = f"{agro_dmg:,d}" if agro_dmg > 0 else "-"
            agro_col = (130, 185, 235) if agro_dmg >= 1000000 else (145, 165, 185)
            agrow = ui_common.text_width(agro_val, f_num16)
            pdraw.text((start_x + 892 - agrow, ry + 7), agro_val, fill=agro_col, font=f_num16)

            xp_num = p.get("raw_xp", 0) if use_raw_xp else p.get("base_xp", 0)
            xp_val = f"{xp_num:,d}" if xp_num > 0 else "-"
            xp_col = (
                GOLD
                if xp_num >= 1500
                else ((245, 245, 245) if xp_num >= 1000 else (185, 200, 215))
            )
            xpw = ui_common.text_width(xp_val, f_num16)
            pdraw.text((start_x + 964 - xpw, ry + 7), xp_val, fill=xp_col, font=f_num16)

            status_x = start_x + 978
        else:
            t_val = f"{p['damage_taken']:,.0f}"
            tw = ui_common.text_width(t_val, f_num16)
            pdraw.text((start_x + 950 - tw, ry + 7), t_val, fill=(150, 165, 180), font=f_num16)
            status_x = start_x + 980

        # Status & Killer info
        if p["is_sunk"]:
            sunk_txt = i18n.t("report.status_sunk", lang)
            pdraw.text(
                (status_x, ry + 4),
                sunk_txt,
                fill=(255, 107, 129),
                font=assets.font(14, sunk_txt),
            )
            k_ship = p.get("killer_ship_name", "")
            k_user = p.get("killer_name", "")
            if k_ship and k_user:
                k_str = i18n.t("report.sunk_by_short", lang, ship=k_ship, killer=k_user)
            elif k_ship:
                k_str = f"by {k_ship}"
            elif k_user:
                k_str = f"by {k_user}"
            else:
                k_str = ""

            if k_str:
                max_k_w = start_x + HALF_W - 14 - status_x
                f_killer = assets.font(12, k_str)
                safe_k = ui_common.fit_text_ellipsis(k_str, f_killer, max_k_w)
                pdraw.text((status_x, ry + 26), safe_k, fill=(145, 158, 172), font=f_killer)
        else:
            alive_txt = f"● {i18n.t('report.status_alive', lang)}"
            pdraw.text(
                (status_x, ry + 7),
                alive_txt,
                fill=ALLY_GREEN,
                font=assets.font(15, alive_txt),
            )

        # Deduplicated per-player medals with count & +N overflow
        p_medals = _normalize_player_medals(p.get("achievements", []))
        if p_medals:
            icon_size = 22
            icon_gap = 3
            has_more = len(p_medals) > 4
            medals_to_show = p_medals[:3] if has_more else p_medals[:4]
            slots_count = len(medals_to_show) + (1 if has_more else 0)
            tot_medals_w = slots_count * icon_size + (slots_count - 1) * icon_gap
            m_start_x = (start_x + HALF_W - 16) - tot_medals_w
            for _, a_code, a_cnt in medals_to_show:
                a_icon = assets.load_achievement_icon(a_code, (icon_size, icon_size))
                if a_icon is not None:
                    img.paste(a_icon, (m_start_x, ry + 4), a_icon)
                if a_cnt > 1:
                    cnt_s = f"×{a_cnt}"
                    f_mc = assets.font(10)
                    cw = ui_common.text_width(cnt_s, f_mc)
                    pdraw.rounded_rectangle(
                        (
                            m_start_x + icon_size - cw - 3,
                            ry + 4 + icon_size - 11,
                            m_start_x + icon_size,
                            ry + 4 + icon_size,
                        ),
                        radius=2,
                        fill=(14, 22, 34, 225),
                    )
                    pdraw.text(
                        (m_start_x + icon_size - cw - 1, ry + 4 + icon_size - 11),
                        cnt_s,
                        fill=(255, 220, 60),
                        font=f_mc,
                    )
                m_start_x += icon_size + icon_gap

            if has_more:
                ov_s = f"+{len(p_medals) - 3}"
                f_ov = assets.font(11)
                ov_w = ui_common.text_width(ov_s, f_ov)
                pdraw.rounded_rectangle(
                    (m_start_x, ry + 4, m_start_x + icon_size, ry + 4 + icon_size),
                    radius=4,
                    fill=(30, 44, 62, 230),
                    outline=(255, 204, 0, 190),
                    width=1,
                )
                pdraw.text(
                    (m_start_x + (icon_size - ov_w) // 2, ry + 8),
                    ov_s,
                    fill=GOLD,
                    font=f_ov,
                )

    drawn_rows = len(plist)
    if folded_summary is not None:
        ry = row_y + drawn_rows * row_h
        sum_box = (start_x + 10, ry - 2, start_x + HALF_W - 10, ry + row_h - 8)
        ui_common.draw_rounded_rect_aa(
            img,
            sum_box,
            radius=8,
            fill=(26, 36, 52, 235),
            outline=(*ACCENT_CYAN, 200),
            width=1,
        )
        pdraw = ImageDraw.Draw(img)
        fold_txt = i18n.t(
            "report.compact_ops_row",
            lang,
            count=folded_summary["count"],
            sunk=folded_summary["sunk"],
            alive=folded_summary["alive"],
            damage=f"{folded_summary['damage']:,.0f}",
        )
        f_fold = assets.font(15, fold_txt)
        safe_fold = ui_common.fit_text_ellipsis(fold_txt, f_fold, HALF_W - 60)
        fw = ui_common.text_width(safe_fold, f_fold)
        pdraw.text(
            (start_x + (HALF_W - fw) // 2, ry + (row_h - 24) // 2),
            safe_fold,
            fill=(165, 228, 240),
            font=f_fold,
        )
        drawn_rows += 1

    if drawn_rows < max_rows:
        empty_top = row_y + drawn_rows * row_h + 12
        if panel_y + panel_h - empty_top >= 48:
            note = i18n.t("report.multi_wave_note", lang, count=len(full_plist))
            f_note = assets.font(13, note)
            safe_note = ui_common.fit_text_ellipsis(note, f_note, HALF_W - 60)
            nw = ui_common.text_width(safe_note, f_note)
            pdraw.text(
                (start_x + (HALF_W - nw) // 2, empty_top + 10),
                safe_note,
                fill=(85, 105, 128),
                font=f_note,
            )


def render_team_scoreboards(
    img: Image.Image,
    data: dict[str, Any],
    allies: list[dict[str, Any]],
    enemies: list[dict[str, Any]],
    panel_h: int,
    max_rows: int,
    row_h: int,
    assets: ReportAssets,
    *,
    panel_y: int = PANEL_Y,
    full_enemies: list[dict[str, Any]] | None = None,
    enemy_folded_summary: dict[str, Any] | None = None,
) -> None:
    """Renders left (ally) and right (enemy) team scoreboard panels."""
    lang = assets.lang
    ally_team_id = data["owner"]["team_id"]
    has_pb = bool(data.get("has_post_battle", False))
    use_raw_xp = bool(data.get("use_raw_xp_fallback", False))
    is_vic = bool(data["is_victory"])
    is_draw = bool(data["is_draw"])
    is_unfin = bool(data.get("is_unfinished", False))

    all_enemies = full_enemies if full_enemies is not None else enemies

    tot_ally_dmg = sum(p["damage_dealt"] for p in allies)
    tot_ally_k = sum(p["frags"] for p in allies)
    tot_ally_pk = sum(p.get("planes_killed", 0) for p in allies)
    tot_enemy_dmg = sum(p["damage_dealt"] for p in all_enemies)
    tot_enemy_k = sum(p["frags"] for p in all_enemies)
    tot_enemy_pk = sum(p.get("planes_killed", 0) for p in all_enemies)
    max_match_dmg = max([p["damage_dealt"] for p in data["players"]] + [1.0])

    team_divs = data.get("team_division_counts", {})
    ally_div_count = team_divs.get(ally_team_id, 0)
    enemy_div_count = sum(cnt for tid, cnt in team_divs.items() if tid != ally_team_id)

    ally_panel_title = i18n.t("report.ally_team_header", lang, count=len(allies))
    _render_single_team_panel(
        img,
        MARGIN_X,
        panel_y,
        panel_h,
        max_rows,
        row_h,
        ally_panel_title,
        ALLY_GREEN,
        tot_ally_dmg,
        tot_ally_k,
        tot_ally_pk,
        allies,
        allies,
        ally_team_id,
        max_match_dmg,
        has_pb,
        use_raw_xp,
        assets,
        num_divs=ally_div_count,
        is_winning_side=bool(is_vic and has_pb),
    )

    enemy_panel_title = i18n.t("report.enemy_team_header", lang, count=len(all_enemies))
    _render_single_team_panel(
        img,
        MARGIN_X + HALF_W + COLUMN_GAP,
        panel_y,
        panel_h,
        max_rows,
        row_h,
        enemy_panel_title,
        ENEMY_RED,
        tot_enemy_dmg,
        tot_enemy_k,
        tot_enemy_pk,
        enemies,
        all_enemies,
        ally_team_id,
        max_match_dmg,
        has_pb,
        use_raw_xp,
        assets,
        num_divs=enemy_div_count,
        is_winning_side=bool((not is_vic) and (not is_draw) and (not is_unfin) and has_pb),
        folded_summary=enemy_folded_summary,
    )


__all__ = ["apply_compact_ops_folding", "render_team_scoreboards"]
