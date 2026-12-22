"""Top-right team HP timeline card renderer."""

from __future__ import annotations

from typing import Any

from PIL import Image, ImageDraw

from renderer import i18n, ui_common
from renderer.report.theme import (
    ALLY_GREEN,
    CARD_BG,
    CARD_BORDER,
    CARD_HEADER_BG,
    ENEMY_RED,
    ReportAssets,
)


def render_hp_timeline_card(
    base_img: Image.Image,
    card_x: int,
    card_y: int,
    card_w: int,
    card_h: int,
    data: dict[str, Any],
    assets: ReportAssets,
) -> None:
    """Renders Top-Right Card: Team HP Advantage Envelope & Frag Inflection Chart."""
    lang = assets.lang
    ui_common.draw_rounded_rect_aa(
        base_img,
        (card_x, card_y, card_x + card_w, card_y + card_h),
        radius=12,
        fill=CARD_BG,
        outline=CARD_BORDER,
        width=1,
    )
    header_h = 46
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
        fill=(*ALLY_GREEN, 255),
        corners=(True, False, False, False),
    )

    draw = ImageDraw.Draw(base_img)
    title_str = i18n.t("report.timeline_title", lang)
    f_hdr = assets.font(19, title_str)
    f_axis = assets.font(13, "00:00")
    f_end_lbl = assets.font(13)
    draw.text((card_x + 22, card_y + 11), title_str, fill=(255, 255, 255), font=f_hdr)

    tactical = data.get("tactical", {})
    hp_timeline = tactical.get("hp_timeline", [])
    hp_frags = tactical.get("hp_frags", [])

    if not hp_timeline:
        no_data = "暂无血量时序记录" if lang == "zh" else "No HP timeline recorded"
        draw.text(
            (card_x + card_w // 2 - 120, card_y + card_h // 2),
            no_data,
            fill=(110, 128, 148),
            font=assets.font(14, no_data),
        )
        return

    final_ally_pct = hp_timeline[-1][1]
    final_enemy_pct = hp_timeline[-1][2]
    diff_pct = final_ally_pct - final_enemy_pct
    ally_alive = tactical.get("ally_alive_end", 0)
    enemy_alive = tactical.get("enemy_alive_end", 0)
    if lang == "zh":
        summary_str = (
            f"终局血量: 友方 {final_ally_pct:.1f}% ({ally_alive}存活)   vs   "
            f"敌方 {final_enemy_pct:.1f}% ({enemy_alive}存活)   |   血量差 {diff_pct:+.1f}%"
        )
    else:
        ally_lbl = i18n.t("report.timeline_ally_hp", lang, pct=f"{final_ally_pct:.1f}")
        enemy_lbl = i18n.t("report.timeline_enemy_hp", lang, pct=f"{final_enemy_pct:.1f}")
        summary_str = (
            f"{ally_lbl} ({ally_alive})   vs   "
            f"{enemy_lbl} ({enemy_alive})   |   "
            f"Δ {diff_pct:+.1f}%"
        )
    f_sum = assets.font(14, summary_str)
    sw = ui_common.text_width(summary_str, f_sum)
    sum_col = ALLY_GREEN if diff_pct >= 0 else (255, 107, 129)
    draw.text((card_x + card_w - 22 - sw, card_y + 14), summary_str, fill=sum_col, font=f_sum)

    # Plot rectangle (78px right padding so all 4 languages' end callouts have breathing room)
    px0 = card_x + 62
    py0 = card_y + header_h + 18
    px1 = card_x + card_w - 78
    py1 = card_y + card_h - 36
    pw = px1 - px0
    ph = py1 - py0

    for pct in (0, 25, 50, 75, 100):
        gy = round(py1 - (pct / 100.0) * ph)
        draw.line(
            [(px0, gy), (px1, gy)],
            fill=(38, 54, 74, 180) if pct > 0 else (65, 88, 116, 220),
            width=1,
        )
        lbl = f"{pct}%"
        lw = ui_common.text_width(lbl, f_axis)
        draw.text((px0 - lw - 10, gy - 8), lbl, fill=(125, 142, 162), font=f_axis)

    t_min = hp_timeline[0][0]
    t_max = max(t_min + 1, hp_timeline[-1][0])
    dur = t_max - t_min
    step_sec = 60 if dur <= 360 else (120 if dur <= 720 else 180)
    tick_t = 0
    while tick_t <= t_max:
        gx = round(px0 + ((tick_t - t_min) / dur) * pw)
        if px0 <= gx <= px1:
            draw.line([(gx, py0), (gx, py1)], fill=(30, 44, 62, 140), width=1)
            tlbl = f"{tick_t // 60:02d}:{tick_t % 60:02d}"
            tw = ui_common.text_width(tlbl, f_axis)
            draw.text((gx - tw // 2, py1 + 7), tlbl, fill=(125, 142, 162), font=f_axis)
        tick_t += step_sec

    ss = 2
    plot_2x = Image.new("RGBA", (pw * ss, ph * ss), (0, 0, 0, 0))
    pdraw = ImageDraw.Draw(plot_2x)

    def to_px_2x(t_val: float, pct_val: float) -> tuple[float, float]:
        x = ((t_val - t_min) / dur) * (pw * ss - 1)
        y = (1.0 - max(0.0, min(100.0, pct_val)) / 100.0) * (ph * ss - 1)
        return (x, y)

    for i in range(len(hp_timeline) - 1):
        t0, a0, e0 = hp_timeline[i]
        t1, a1, e1 = hp_timeline[i + 1]
        xa0, ya0 = to_px_2x(t0, a0)
        _, ye0 = to_px_2x(t0, e0)
        xa1, ya1 = to_px_2x(t1, a1)
        _, ye1 = to_px_2x(t1, e1)

        d0 = a0 - e0
        d1 = a1 - e1
        if (d0 >= 0 and d1 >= 0) or (d0 <= 0 and d1 <= 0):
            col = (46, 213, 115, 44) if (d0 + d1) >= 0 else (255, 71, 87, 44)
            pdraw.polygon([(xa0, ya0), (xa1, ya1), (xa1, ye1), (xa0, ye0)], fill=col)
        else:
            denom = d0 - d1
            alpha = d0 / denom if denom != 0 else 0.5
            xc = xa0 + (xa1 - xa0) * alpha
            yc = ya0 + (ya1 - ya0) * alpha
            col0 = (46, 213, 115, 44) if d0 >= 0 else (255, 71, 87, 44)
            col1 = (46, 213, 115, 44) if d1 >= 0 else (255, 71, 87, 44)
            pdraw.polygon([(xa0, ya0), (xc, yc), (xa0, ye0)], fill=col0)
            pdraw.polygon([(xc, yc), (xa1, ya1), (xa1, ye1)], fill=col1)

    enemy_pts = [to_px_2x(t, e) for t, _, e in hp_timeline]
    ally_pts = [to_px_2x(t, a) for t, a, _ in hp_timeline]
    if len(enemy_pts) >= 2:
        pdraw.line(enemy_pts, fill=(255, 71, 87, 235), width=5)
    if len(ally_pts) >= 2:
        pdraw.line(ally_pts, fill=(46, 213, 115, 245), width=6)

    tl_by_t = {t: (a, e) for t, a, e in hp_timeline}
    for ft, v_rel, _ in hp_frags:
        if ft not in tl_by_t:
            continue
        fa, fe = tl_by_t[ft]
        fx, fy_a = to_px_2x(ft, fa)
        _, fy_e = to_px_2x(ft, fe)
        if v_rel == 1:
            pdraw.line([(fx, fy_e), (fx, ph * ss - 1)], fill=(46, 213, 115, 65), width=2)
            pdraw.ellipse(
                (fx - 6, fy_e - 6, fx + 6, fy_e + 6),
                fill=(46, 213, 115, 240),
                outline=(14, 24, 36, 255),
                width=2,
            )
        else:
            pdraw.line([(fx, fy_a), (fx, ph * ss - 1)], fill=(255, 71, 87, 65), width=2)
            pdraw.ellipse(
                (fx - 6, fy_a - 6, fx + 6, fy_a + 6),
                fill=(255, 71, 87, 240),
                outline=(14, 24, 36, 255),
                width=2,
            )

    plot_aa = plot_2x.resize((pw, ph), Image.Resampling.LANCZOS)
    base_img.alpha_composite(plot_aa, (px0, py0))

    # End-of-line percentage callouts on right edge
    draw = ImageDraw.Draw(base_img)
    end_ay = round(py1 - (max(0.0, min(100.0, final_ally_pct)) / 100.0) * ph)
    end_ey = round(py1 - (max(0.0, min(100.0, final_enemy_pct)) / 100.0) * ph)
    if abs(end_ay - end_ey) < 18:
        if end_ay <= end_ey:
            end_ay -= 9
            end_ey += 9
        else:
            end_ey -= 9
            end_ay += 9
    end_ay = max(py0 + 6, min(py1 - 8, end_ay))
    end_ey = max(py0 + 6, min(py1 - 8, end_ey))
    ally_call = i18n.t("report.timeline_ally_hp", lang, pct=f"{final_ally_pct:.0f}")
    enemy_call = i18n.t("report.timeline_enemy_hp", lang, pct=f"{final_enemy_pct:.0f}")
    draw.text((px1 + 8, end_ay - 8), ally_call, fill=ALLY_GREEN, font=f_end_lbl)
    draw.text((px1 + 8, end_ey - 8), enemy_call, fill=ENEMY_RED, font=f_end_lbl)
