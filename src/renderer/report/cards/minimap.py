"""Tactical minimap card renderer: 10x10 grid, base flags/caps, tracks, kills & legend."""

from __future__ import annotations

import math
from typing import Any

from PIL import Image, ImageDraw

from renderer import i18n, ui_common
from renderer.report.theme import (
    ACCENT_CYAN,
    ALLY_GREEN,
    CARD_BG,
    CARD_BORDER,
    CARD_HEADER_BG,
    ENEMY_RED,
    ReportAssets,
)


def render_tactical_minimap_card(
    base_img: Image.Image,
    card_x: int,
    card_y: int,
    card_w: int,
    data: dict[str, Any],
    assets: ReportAssets,
) -> int:
    """Renders Left Tactical Card (760px wide): minimap, caps/flags, tracks, kill tags & legend."""
    lang = assets.lang
    map_size = 720
    pad_x = (card_w - map_size) // 2
    header_h = 48
    top_ruler_pad = 12
    legend_h = 44
    card_h = header_h + top_ruler_pad + map_size + legend_h + 10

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
    title_str = i18n.t("report.tactical_map_title", lang)
    draw.text(
        (card_x + 22, card_y + 12),
        title_str,
        fill=(255, 255, 255),
        font=assets.font(19, title_str),
    )

    tactical = data.get("tactical", {})
    map_manifest = tactical.get("map_manifest")
    map_code = data.get("map_code", "")

    # 1. Load minimap_water + minimap land through shared ResourceManager
    water = assets.resman.load_image_fallback(
        ["minimap_water.png"], path=f"spaces.{map_code}", size=(map_size, map_size)
    )
    land = assets.resman.load_image_fallback(
        ["minimap.png"], path=f"spaces.{map_code}", size=(map_size, map_size)
    )
    if water is not None and land is not None:
        map_canvas = Image.alpha_composite(water, land)
    elif land is not None:
        map_canvas = land.copy()
    else:
        map_canvas = Image.new("RGBA", (map_size, map_size), (14, 28, 46, 255))

    dark_mask = Image.new("RGBA", (map_size, map_size), (4, 10, 18, 38))
    map_canvas = Image.alpha_composite(map_canvas, dark_mask)

    # 2. Exact 9 interior lines (10x10 grid) + border + edge A-J / 1-10 micro coordinates
    grid_overlay = Image.new("RGBA", (map_size, map_size), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(grid_overlay)
    f_grid = assets.font(11, "A1")
    cell_sz = map_size / 10.0
    for i in range(1, 10):
        pos = round(i * cell_sz)
        gdraw.line([(pos, 0), (pos, map_size - 1)], fill=(255, 255, 255, 42), width=1)
        gdraw.line([(0, pos), (map_size - 1, pos)], fill=(255, 255, 255, 42), width=1)
    gdraw.rectangle((0, 0, map_size - 1, map_size - 1), outline=(72, 102, 134, 160), width=1)
    for i in range(10):
        col_ch = "ABCDEFGHIJ"[i]
        row_ch = str(i + 1)
        cx_lbl = round(i * cell_sz + cell_sz / 2)
        cy_lbl = round(i * cell_sz + cell_sz / 2)
        cw = ui_common.text_width(col_ch, f_grid)
        gdraw.text((cx_lbl - cw // 2, 3), col_ch, fill=(195, 215, 235, 165), font=f_grid)
        gdraw.text((4, cy_lbl - 6), row_ch, fill=(195, 215, 235, 165), font=f_grid)
    map_canvas = Image.alpha_composite(map_canvas, grid_overlay)

    if map_manifest and len(map_manifest) >= 3:
        m_size, _, m_scaling = map_manifest
    else:
        m_size, m_scaling = 760, 0.475
    scale_factor = map_size / float(m_size)

    def to_map_xy(wx: float, wy: float) -> tuple[float, float]:
        return ui_common.world_to_map_xy(wx, wy, map_manifest, map_size=float(map_size))

    # 3. Capture circles (evt_control); Standard Battle base (type==5) renders cap_icons/*/flag.png
    cap_overlay = Image.new("RGBA", (map_size, map_size), (0, 0, 0, 0))
    cdraw = ImageDraw.Draw(cap_overlay)
    f_cap = assets.font(16, "A")
    for idx_cp, cp in enumerate(tactical.get("control_points", [])):
        cx, cy = to_map_xy(cp["x"], cp["y"])
        cr = max(10.0, float(cp["radius"]) * m_scaling * scale_factor)
        rel = cp.get("relation", -1)
        if rel == 0:
            c_col = ALLY_GREEN
            flag_sub = "cap_icons.ally"
        elif rel == 1:
            c_col = ENEMY_RED
            flag_sub = "cap_icons.enemy"
        else:
            c_col = (210, 222, 235)
            flag_sub = "cap_icons.ally"

        cdraw.ellipse(
            (cx - cr, cy - cr, cx + cr, cy + cr),
            fill=(*c_col, 32),
            outline=(*c_col, 175),
            width=2,
        )
        cp_type = cp.get("type", 0)
        if cp_type == 5:
            flag_sz = max(18, min(32, round(cr * 0.72)))
            flag_icon = assets.resman.load_image_fallback(
                ["flag.png"], path=flag_sub, size=(flag_sz, flag_sz)
            )
            if flag_icon is not None:
                fx = round(cx - flag_sz / 2)
                fy = round(cy - flag_sz / 2)
                cap_overlay.alpha_composite(flag_icon, (fx, fy))
                continue

        cp_idx = cp.get("index", idx_cp)
        lbl = (
            chr(65 + cp_idx)
            if 0 <= cp_idx < 26
            else (chr(65 + idx_cp) if 0 <= idx_cp < 26 else str(idx_cp + 1))
        )
        lw = ui_common.text_width(lbl, f_cap)
        cdraw.text((cx - lw / 2, cy - 9), lbl, fill=(*c_col, 235), font=f_cap)
    map_canvas = Image.alpha_composite(map_canvas, cap_overlay)

    # 4. All-team ghost trajectories
    ghost_overlay = Image.new("RGBA", (map_size, map_size), (0, 0, 0, 0))
    ghdraw = ImageDraw.Draw(ghost_overlay)
    for segs in tactical.get("ally_tracks", []):
        for seg in segs:
            pts = [to_map_xy(x, y) for x, y in seg]
            if len(pts) >= 2:
                ghdraw.line(pts, fill=(46, 213, 115, 62), width=2)
    for segs in tactical.get("enemy_tracks", []):
        for seg in segs:
            pts = [to_map_xy(x, y) for x, y in seg]
            if len(pts) >= 2:
                ghdraw.line(pts, fill=(255, 71, 87, 56), width=2)
    map_canvas = Image.alpha_composite(map_canvas, ghost_overlay)

    # 5. Owner time-gradient highlight track (2x supersampled AA)
    owner_track = tactical.get("owner_track", [])
    placed_boxes: list[tuple[int, int, int, int]] = []

    if len(owner_track) >= 2:
        ss = 2
        track_2x = Image.new("RGBA", (map_size * ss, map_size * ss), (0, 0, 0, 0))
        tdraw = ImageDraw.Draw(track_2x)
        pts_2x = [(to_map_xy(x, y)[0] * ss, to_map_xy(x, y)[1] * ss) for _, x, y in owner_track]

        for i in range(len(pts_2x) - 1):
            p0, p1 = pts_2x[i], pts_2x[i + 1]
            if math.hypot(p1[0] - p0[0], p1[1] - p0[1]) > 140 * ss:
                continue
            tdraw.line([p0, p1], fill=(8, 14, 22, 215), width=10)
            tdraw.ellipse((p0[0] - 5, p0[1] - 5, p0[0] + 5, p0[1] + 5), fill=(8, 14, 22, 215))

        total_seg = max(1, len(pts_2x) - 1)
        for i in range(total_seg):
            p0, p1 = pts_2x[i], pts_2x[i + 1]
            if math.hypot(p1[0] - p0[0], p1[1] - p0[1]) > 140 * ss:
                continue
            u = i / total_seg
            if u <= 0.5:
                k = u / 0.5
                c = (
                    round(56 + (0 - 56) * k),
                    round(189 + (235 - 189) * k),
                    round(248 + (255 - 248) * k),
                )
            else:
                k = (u - 0.5) / 0.5
                c = (
                    round(0 + (255 - 0) * k),
                    round(235 + (211 - 235) * k),
                    round(255 + (42 - 255) * k),
                )
            tdraw.line([p0, p1], fill=(*c, 245), width=5)
            tdraw.ellipse((p0[0] - 2.5, p0[1] - 2.5, p0[0] + 2.5, p0[1] + 2.5), fill=(*c, 245))

        track_aa = track_2x.resize((map_size, map_size), Image.Resampling.LANCZOS)
        map_canvas = Image.alpha_composite(map_canvas, track_aa)

    # 6. Sunk crosses & owner kill anchors with collision-avoiding tags
    marker_overlay = Image.new("RGBA", (map_size, map_size), (0, 0, 0, 0))
    mdraw = ImageDraw.Draw(marker_overlay)

    sunk_markers = tactical.get("sunk_markers", [])
    for sm in sunk_markers:
        if sm.get("killed_by_owner") or sm.get("relation") == -1:
            continue
        sx, sy = to_map_xy(sm["x"], sm["y"])
        col = (46, 213, 115, 145) if sm.get("relation") == 0 else (255, 71, 87, 155)
        mdraw.line([(sx - 4, sy - 4), (sx + 4, sy + 4)], fill=col, width=2)
        mdraw.line([(sx - 4, sy + 4), (sx + 4, sy - 4)], fill=col, width=2)

    f_pill = assets.font(11, "START")
    if owner_track:
        _, sx0, sy0 = owner_track[0]
        m_sx, m_sy = to_map_xy(sx0, sy0)
        mdraw.ellipse(
            (m_sx - 6, m_sy - 6, m_sx + 6, m_sy + 6),
            fill=(56, 189, 248, 255),
            outline=(255, 255, 255, 240),
            width=2,
        )
        st_lbl = "START"
        sw = ui_common.text_width(st_lbl, f_pill) + 10
        sh = 16
        lx = max(6, min(map_size - sw - 6, round(m_sx - sw / 2)))
        ly = round(m_sy - 24) if m_sy > 28 else round(m_sy + 10)
        mdraw.rounded_rectangle(
            (lx, ly, lx + sw, ly + sh),
            radius=4,
            fill=(14, 24, 38, 220),
            outline=(56, 189, 248, 220),
            width=1,
        )
        mdraw.text((lx + 5, ly + 1), st_lbl, fill=(140, 225, 255, 255), font=f_pill)
        placed_boxes.append((lx, ly, lx + sw, ly + sh))

        _, ex0, ey0 = owner_track[-1]
        m_ex, m_ey = to_map_xy(ex0, ey0)
        if data.get("owner", {}).get("is_sunk"):
            mdraw.ellipse(
                (m_ex - 7, m_ey - 7, m_ex + 7, m_ey + 7),
                fill=(255, 71, 87, 235),
                outline=(255, 211, 42, 255),
                width=2,
            )
            mdraw.line(
                [(m_ex - 4, m_ey - 4), (m_ex + 4, m_ey + 4)],
                fill=(255, 255, 255, 255),
                width=2,
            )
            mdraw.line(
                [(m_ex - 4, m_ey + 4), (m_ex + 4, m_ey - 4)],
                fill=(255, 255, 255, 255),
                width=2,
            )
        else:
            mdraw.ellipse(
                (m_ex - 7, m_ey - 7, m_ex + 7, m_ey + 7),
                fill=(255, 211, 42, 255),
                outline=(255, 255, 255, 255),
                width=2,
            )

    owner_kills = sorted(
        [sm for sm in sunk_markers if sm.get("killed_by_owner")], key=lambda s: s["time_sec"]
    )
    for km in owner_kills:
        kx, ky = to_map_xy(km["x"], km["y"])
        mdraw.ellipse(
            (kx - 8, ky - 8, kx + 8, ky + 8),
            fill=(215, 42, 58, 240),
            outline=(255, 211, 42, 255),
            width=2,
        )
        mdraw.line([(kx - 4, ky), (kx + 4, ky)], fill=(255, 255, 255, 245), width=2)
        mdraw.line([(kx, ky - 4), (kx, ky + 4)], fill=(255, 255, 255, 245), width=2)

        kt = km["time_sec"]
        k_txt = f"[{kt // 60:02d}:{kt % 60:02d}] {km['ship_name']}"
        f_ktag = assets.font(11, k_txt)
        k_txt = ui_common.fit_text_ellipsis(k_txt, f_ktag, 145)
        tw = ui_common.text_width(k_txt, f_ktag) + 10
        th = 17
        candidates = []
        for rad in (12, 26, 42, 58):
            candidates.extend(
                [
                    (round(kx + rad), round(ky - th / 2)),
                    (round(kx + rad * 0.75), round(ky - th - rad * 0.6)),
                    (round(kx + rad * 0.75), round(ky + rad * 0.6)),
                    (round(kx - tw - rad), round(ky - th / 2)),
                    (round(kx - tw - rad * 0.75), round(ky - th - rad * 0.6)),
                    (round(kx - tw - rad * 0.75), round(ky + rad * 0.6)),
                    (round(kx - tw / 2), round(ky - th - rad)),
                    (round(kx - tw / 2), round(ky + rad)),
                ]
            )
        chosen = None
        for cx_c, cy_c in candidates:
            bx0 = max(4, min(map_size - tw - 4, cx_c))
            by0 = max(16, min(map_size - th - 4, cy_c))
            box = (bx0, by0, bx0 + tw, by0 + th)
            if not any(
                not (
                    box[2] < pb[0] - 2
                    or box[0] > pb[2] + 2
                    or box[3] < pb[1] - 2
                    or box[1] > pb[3] + 2
                )
                for pb in placed_boxes
            ):
                chosen = box
                break
        if chosen is None:
            bx0 = max(4, min(map_size - tw - 4, candidates[0][0]))
            by0 = max(16, min(map_size - th - 4, candidates[0][1]))
            chosen = (bx0, by0, bx0 + tw, by0 + th)
        placed_boxes.append(chosen)
        tag_cx = (chosen[0] + chosen[2]) / 2
        tag_cy = (chosen[1] + chosen[3]) / 2
        if math.hypot(tag_cx - kx, tag_cy - ky) > 38:
            mdraw.line([(kx, ky), (tag_cx, tag_cy)], fill=(255, 195, 42, 140), width=1)
        mdraw.rounded_rectangle(
            chosen, radius=4, fill=(22, 14, 20, 225), outline=(255, 195, 42, 220), width=1
        )
        mdraw.text((chosen[0] + 5, chosen[1] + 2), k_txt, fill=(255, 225, 130, 255), font=f_ktag)

    map_canvas = Image.alpha_composite(map_canvas, marker_overlay)
    base_img.alpha_composite(map_canvas, (card_x + pad_x, card_y + header_h + top_ruler_pad))

    # 7. Dynamic flowing bottom legend strip (prevents multilingual overlap)
    leg_y = card_y + header_h + top_ruler_pad + map_size + 12
    draw = ImageDraw.Draw(base_img)
    lx = card_x + 20
    max_lx = card_x + card_w - 18
    gap = 16

    lbl_owner = i18n.t("report.legend_owner", lang)
    f_l1 = assets.font(13, lbl_owner)
    draw.line([(lx, leg_y + 9), (lx + 14, leg_y + 9)], fill=(56, 189, 248), width=3)
    draw.line([(lx + 14, leg_y + 9), (lx + 28, leg_y + 9)], fill=(255, 211, 42), width=3)
    draw.text((lx + 34, leg_y + 1), lbl_owner, fill=(215, 232, 248), font=f_l1)
    lx += 34 + ui_common.text_width(lbl_owner, f_l1) + gap

    lbl_ally = i18n.t("report.legend_ally", lang)
    f_l2 = assets.font(13, lbl_ally)
    draw.line([(lx, leg_y + 9), (lx + 20, leg_y + 9)], fill=(46, 213, 115, 180), width=2)
    draw.text((lx + 26, leg_y + 1), lbl_ally, fill=(160, 180, 200), font=f_l2)
    lx += 26 + ui_common.text_width(lbl_ally, f_l2) + gap

    lbl_enemy = i18n.t("report.legend_enemy", lang)
    f_l3 = assets.font(13, lbl_enemy)
    draw.line([(lx, leg_y + 9), (lx + 20, leg_y + 9)], fill=(255, 71, 87, 180), width=2)
    draw.text((lx + 26, leg_y + 1), lbl_enemy, fill=(160, 180, 200), font=f_l3)
    lx += 26 + ui_common.text_width(lbl_enemy, f_l3) + gap

    lbl_sunk = i18n.t("report.legend_sunk", lang)
    f_l4 = assets.font(13, lbl_sunk)
    draw.line([(lx + 2, leg_y + 5), (lx + 10, leg_y + 13)], fill=ENEMY_RED, width=2)
    draw.line([(lx + 2, leg_y + 13), (lx + 10, leg_y + 5)], fill=ENEMY_RED, width=2)
    draw.text((lx + 16, leg_y + 1), lbl_sunk, fill=(160, 180, 200), font=f_l4)
    lx += 16 + ui_common.text_width(lbl_sunk, f_l4) + gap

    lbl_own_kill = i18n.t("report.legend_own_kill", lang)
    f_l5 = assets.font(13, lbl_own_kill)
    safe_own_kill = ui_common.fit_text_ellipsis(lbl_own_kill, f_l5, max(40, max_lx - lx - 18))
    draw.ellipse(
        (lx, leg_y + 3, lx + 12, leg_y + 15),
        fill=(215, 42, 58),
        outline=(255, 211, 42),
        width=2,
    )
    draw.text((lx + 18, leg_y + 1), safe_own_kill, fill=(255, 215, 110), font=f_l5)

    return card_h
