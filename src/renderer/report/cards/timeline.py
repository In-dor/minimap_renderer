"""Top-right dual-layer battle rhythm card: HP + Score/Tasks + Events + Cumulative DMG/60s DPM."""

from __future__ import annotations

import math
from typing import Any

from PIL import Image, ImageDraw

from renderer import i18n, ui_common
from renderer.report.theme import (
    ACCENT_CYAN,
    ACCENT_CYAN_BRIGHT,
    ALLY_GREEN,
    CARD_BG,
    CARD_BORDER,
    CARD_HEADER_BG,
    ENEMY_RED,
    GOLD,
    ReportAssets,
)


def _format_compact_dmg(val: float) -> str:
    if val >= 1_000_000:
        return f"{val / 1_000_000:.2f}M"
    if val >= 10_000:
        return f"{val / 1_000:.1f}k"
    if val >= 1_000:
        return f"{val / 1_000:.1f}k"
    return f"{val:.0f}"


def _draw_dashed_polyline(
    draw: ImageDraw.ImageDraw,
    pts: list[tuple[float, float]],
    color: tuple[int, int, int, int],
    width: int = 3,
    dash_len: float = 12.0,
    gap_len: float = 9.0,
) -> None:
    """Draws a crisp dashed polyline on a 2x supersampled canvas."""
    if len(pts) < 2:
        return
    drawing = True
    seg_rem = dash_len
    for i in range(len(pts) - 1):
        x0, y0 = pts[i]
        x1, y1 = pts[i + 1]
        dx = x1 - x0
        dy = y1 - y0
        dist = math.hypot(dx, dy)
        if dist < 1e-3:
            continue
        ux, uy = dx / dist, dy / dist
        pos = 0.0
        while pos < dist:
            step = min(seg_rem, dist - pos)
            nx0 = x0 + ux * pos
            ny0 = y0 + uy * pos
            nx1 = x0 + ux * (pos + step)
            ny1 = y0 + uy * (pos + step)
            if drawing:
                draw.line([(nx0, ny0), (nx1, ny1)], fill=color, width=width)
            pos += step
            seg_rem -= step
            if seg_rem <= 1e-3:
                drawing = not drawing
                seg_rem = dash_len if drawing else gap_len


def _compute_60s_buckets(
    dmg_timeline: list[tuple[int, float]],
    t_min: int,
    t_max: int,
    bucket_sec: int = 60,
) -> list[tuple[int, int, float, float]]:
    """Computes (start_t, end_t, delta_dmg, dpm) per 60s window across [t_min, t_max]."""
    if not dmg_timeline or t_max <= t_min:
        return []

    buckets: list[tuple[int, int, float, float]] = []
    idx = 0
    n = len(dmg_timeline)
    cur_start = t_min
    prev_dmg = dmg_timeline[0][1]

    while cur_start < t_max:
        cur_end = min(t_max, cur_start + bucket_sec)
        end_dmg = prev_dmg
        while idx < n and dmg_timeline[idx][0] <= cur_end:
            end_dmg = dmg_timeline[idx][1]
            idx += 1
        delta = max(0.0, end_dmg - prev_dmg)
        span = max(1, cur_end - cur_start)
        # Avoid artificial spike on tiny final partial buckets (< 20s): normalize with min 30s
        eff_min = max(span, 30) / 60.0 if span < 20 else span / 60.0
        dpm = delta / eff_min
        buckets.append((cur_start, cur_end, delta, dpm))
        prev_dmg = end_dmg
        cur_start = cur_end
    return buckets


def _schedule_non_overlapping_events(
    candidates: list[dict[str, Any]],
    min_gap: int = 28,
) -> list[dict[str, Any]]:
    """Selects highest-priority timeline events maintaining at least ``min_gap`` px spacing."""
    ordered = sorted(candidates, key=lambda e: (-e["priority"], e["x"]))
    chosen: list[dict[str, Any]] = []
    for ev in ordered:
        if all(abs(ev["x"] - placed["x"]) >= min_gap for placed in chosen):
            chosen.append(ev)
    chosen.sort(key=lambda e: e["x"])
    return chosen


def render_hp_timeline_card(
    base_img: Image.Image,
    card_x: int,
    card_y: int,
    card_w: int,
    card_h: int,
    data: dict[str, Any],
    assets: ReportAssets,
) -> None:
    """Renders Top-Right Dual-Layer Card (390px): HP/Score/Tasks/Events + Own DMG/60s DPM."""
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
    f_axis = assets.font(12, "00:00")
    f_end_lbl = assets.font(13)
    draw.text((card_x + 22, card_y + 11), title_str, fill=(255, 255, 255), font=f_hdr)

    tactical = data.get("tactical", {})
    hp_timeline = tactical.get("hp_timeline", [])
    hp_frags = tactical.get("hp_frags", [])
    score_timeline = tactical.get("score_timeline", [])
    dmg_timeline = tactical.get("owner_dmg_timeline", [])
    cap_flips = tactical.get("cap_flips", [])
    owner_ach_events = tactical.get("owner_ach_events", [])
    owner_unique_triggers = tactical.get("owner_unique_triggers", [])
    op_info = data.get("operation") or {}
    is_operation = bool(op_info.get("is_operation"))

    if not hp_timeline:
        no_data = i18n.t("report.timeline_empty", lang)
        f_nd = assets.font(14, no_data)
        nw = ui_common.text_width(no_data, f_nd)
        draw.text(
            (card_x + (card_w - nw) // 2, card_y + card_h // 2),
            no_data,
            fill=(110, 128, 148),
            font=f_nd,
        )
        return

    final_ally_pct = hp_timeline[-1][1]
    final_enemy_pct = hp_timeline[-1][2]
    diff_pct = final_ally_pct - final_enemy_pct
    ally_alive = tactical.get("ally_alive_end", 0)
    enemy_alive = tactical.get("enemy_alive_end", 0)
    summary_str = i18n.t(
        "report.timeline_summary",
        lang,
        ally_pct=f"{final_ally_pct:.1f}",
        ally_alive=ally_alive,
        enemy_pct=f"{final_enemy_pct:.1f}",
        enemy_alive=enemy_alive,
        diff_pct=f"{diff_pct:+.1f}",
    )
    f_sum = assets.font(14, summary_str)
    title_w = ui_common.text_width(title_str, f_hdr)
    max_sum_w = max(240, card_w - 56 - title_w)
    safe_sum = ui_common.fit_text_ellipsis(summary_str, f_sum, max_sum_w)
    sw = ui_common.text_width(safe_sum, f_sum)
    sum_col = ALLY_GREEN if diff_pct >= 0 else (255, 107, 129)
    draw.text((card_x + card_w - 22 - sw, card_y + 14), safe_sum, fill=sum_col, font=f_sum)

    # Shared horizontal geometry (84px right margin >= 78px guarantees 4-lang end callouts fit)
    px0 = card_x + 62
    px1 = card_x + card_w - 84
    pw = max(100, px1 - px0)

    # Dual-subplot vertical geometry inside 390px card
    # Event strip: card_y + 49 .. card_y + 67
    # Upper subplot (HP + Score/Tasks): py0_top .. py1_top
    # Divider & DMG sub-header: py1_top + 4 .. py0_bot - 2
    # Lower subplot (Cumulative DMG + 60s DPM): py0_bot .. py1_bot
    # X-axis labels: py1_bot + 5 .. card_y + card_h
    py0_top = card_y + header_h + 24
    py1_bot = card_y + card_h - 26
    total_plot_h = max(120, py1_bot - py0_top)
    bot_h = max(62, min(84, round(total_plot_h * 0.28)))
    gap_mid = 34
    py1_top = py1_bot - bot_h - gap_mid
    py0_bot = py1_top + gap_mid
    ph_top = max(80, py1_top - py0_top)
    ph_bot = max(50, py1_bot - py0_bot)

    t_min = hp_timeline[0][0]
    t_max = max(t_min + 1, hp_timeline[-1][0])
    dur = t_max - t_min

    def t_to_x(t_val: float) -> float:
        return px0 + max(0.0, min(1.0, (t_val - t_min) / dur)) * (pw - 1)

    # Determine whether score right-axis should be shown (hidden in Ops or constant/0 score)
    unique_scores = {(a, e) for _, a, e in score_timeline}
    max_sc_obs = max((max(a, e) for _, a, e in score_timeline), default=0)
    show_score_axis = (not is_operation) and len(unique_scores) > 1 and max_sc_obs > 0
    win_score = max(100, int(data.get("win_score", 1000) or 1000), max_sc_obs)

    # Grid lines for Upper Subplot (HP%)
    for pct in (0, 25, 50, 75, 100):
        gy = round(py1_top - (pct / 100.0) * ph_top)
        draw.line(
            [(px0, gy), (px1, gy)],
            fill=(38, 54, 74, 170) if pct > 0 else (65, 88, 116, 220),
            width=1,
        )
        lbl = f"{pct}%"
        lw = ui_common.text_width(lbl, f_axis)
        lbl_y = gy - 11 if pct == 0 else gy - 7
        draw.text((px0 - lw - 10, lbl_y), lbl, fill=(125, 142, 162), font=f_axis)

    # Shared vertical time grid lines across both subplots + bottom X-axis labels
    step_sec = 60 if dur <= 360 else (120 if dur <= 720 else 180)
    tick_t = 0
    while tick_t <= t_max:
        gx = round(t_to_x(tick_t))
        if px0 <= gx <= px1:
            draw.line([(gx, py0_top), (gx, py1_top)], fill=(30, 44, 62, 130), width=1)
            draw.line([(gx, py0_bot), (gx, py1_bot)], fill=(30, 44, 62, 130), width=1)
            tlbl = f"{tick_t // 60:02d}:{tick_t % 60:02d}"
            tw = ui_common.text_width(tlbl, f_axis)
            draw.text((gx - tw // 2, py1_bot + 6), tlbl, fill=(125, 142, 162), font=f_axis)
        tick_t += step_sec

    # --- UPPER SUBPLOT (2x Supersampled AA) ---
    ss = 2
    plot_2x = Image.new("RGBA", (pw * ss, ph_top * ss), (0, 0, 0, 0))
    pdraw = ImageDraw.Draw(plot_2x)

    def to_top_2x(t_val: float, pct_val: float) -> tuple[float, float]:
        x = max(0.0, min(1.0, (t_val - t_min) / dur)) * (pw * ss - 1)
        y = (1.0 - max(0.0, min(100.0, pct_val)) / 100.0) * (ph_top * ss - 1)
        return (x, y)

    # HP advantage fill envelope
    for i in range(len(hp_timeline) - 1):
        t0, a0, e0 = hp_timeline[i]
        t1, a1, e1 = hp_timeline[i + 1]
        xa0, ya0 = to_top_2x(t0, a0)
        _, ye0 = to_top_2x(t0, e0)
        xa1, ya1 = to_top_2x(t1, a1)
        _, ye1 = to_top_2x(t1, e1)

        d0 = a0 - e0
        d1 = a1 - e1
        if (d0 >= 0 and d1 >= 0) or (d0 <= 0 and d1 <= 0):
            col = (46, 213, 115, 42) if (d0 + d1) >= 0 else (255, 71, 87, 42)
            pdraw.polygon([(xa0, ya0), (xa1, ya1), (xa1, ye1), (xa0, ye0)], fill=col)
        else:
            denom = d0 - d1
            alpha = d0 / denom if denom != 0 else 0.5
            xc = xa0 + (xa1 - xa0) * alpha
            yc = ya0 + (ya1 - ya0) * alpha
            col0 = (46, 213, 115, 42) if d0 >= 0 else (255, 71, 87, 42)
            col1 = (46, 213, 115, 42) if d1 >= 0 else (255, 71, 87, 42)
            pdraw.polygon([(xa0, ya0), (xc, yc), (xa0, ye0)], fill=col0)
            pdraw.polygon([(xc, yc), (xa1, ya1), (xa1, ye1)], fill=col1)

    # Right-axis dashed team score curves (drawn subtly under solid HP lines)
    if show_score_axis:
        ally_sc_pts = [to_top_2x(t, 100.0 * sa / win_score) for t, sa, _ in score_timeline]
        enemy_sc_pts = [to_top_2x(t, 100.0 * se / win_score) for t, _, se in score_timeline]
        _draw_dashed_polyline(pdraw, enemy_sc_pts, (255, 118, 134, 155), width=3)
        _draw_dashed_polyline(pdraw, ally_sc_pts, (72, 235, 198, 175), width=3)

    # Solid HP curves
    enemy_pts = [to_top_2x(t, e) for t, _, e in hp_timeline]
    ally_pts = [to_top_2x(t, a) for t, a, _ in hp_timeline]
    if len(enemy_pts) >= 2:
        pdraw.line(enemy_pts, fill=(255, 71, 87, 235), width=5)
    if len(ally_pts) >= 2:
        pdraw.line(ally_pts, fill=(46, 213, 115, 245), width=6)

    # Frag inflection dots
    tl_by_t = {t: (a, e) for t, a, e in hp_timeline}
    for ft, v_rel, _ in hp_frags:
        if ft not in tl_by_t:
            continue
        fa, fe = tl_by_t[ft]
        fx, fy_a = to_top_2x(ft, fa)
        _, fy_e = to_top_2x(ft, fe)
        if v_rel == 1:
            pdraw.line([(fx, fy_e), (fx, ph_top * ss - 1)], fill=(46, 213, 115, 55), width=2)
            pdraw.ellipse(
                (fx - 5, fy_e - 5, fx + 5, fy_e + 5),
                fill=(46, 213, 115, 240),
                outline=(14, 24, 36, 255),
                width=2,
            )
        else:
            pdraw.line([(fx, fy_a), (fx, ph_top * ss - 1)], fill=(255, 71, 87, 55), width=2)
            pdraw.ellipse(
                (fx - 5, fy_a - 5, fx + 5, fy_a + 5),
                fill=(255, 71, 87, 240),
                outline=(14, 24, 36, 255),
                width=2,
            )

    plot_aa = plot_2x.resize((pw, ph_top), Image.Resampling.LANCZOS)
    base_img.alpha_composite(plot_aa, (px0, py0_top))
    draw = ImageDraw.Draw(base_img)

    # Subtle inside right-axis score ticks when score curves are active
    if show_score_axis:
        f_sc_tick = assets.font(10, "1000")
        for sc_v in (win_score, win_score // 2):
            gy = round(py1_top - (sc_v / float(win_score)) * ph_top)
            stxt = str(sc_v)
            stw = ui_common.text_width(stxt, f_sc_tick)
            draw.text((px1 - stw - 4, gy + 2), stxt, fill=(118, 152, 178), font=f_sc_tick)

    # --- ANTI-OVERLAP (>=28px) KEY EVENT MARKERS STRIP ---
    event_candidates: list[dict[str, Any]] = []
    if hp_frags:
        fb_t, fb_vrel, _ = hp_frags[0]
        if t_min <= fb_t <= t_max:
            event_candidates.append(
                {
                    "kind": "fb",
                    "x": round(t_to_x(fb_t)),
                    "relation": 0 if fb_vrel == 1 else 1,
                    "priority": 90,
                }
            )
    for ach_ev in owner_ach_events:
        at = int(ach_ev.get("time_sec", 0))
        if t_min <= at <= t_max:
            event_candidates.append(
                {
                    "kind": "ach",
                    "x": round(t_to_x(at)),
                    "ach_code": str(ach_ev.get("ach_code", "")),
                    "priority": 100,
                }
            )
    for ut_ev in owner_unique_triggers:
        ut = int(ut_ev.get("time_sec", 0))
        if t_min <= ut <= t_max:
            event_candidates.append(
                {
                    "kind": "talent",
                    "x": round(t_to_x(ut)),
                    "priority": 85,
                }
            )
    for cf in cap_flips:
        ct = int(cf.get("time_sec", 0))
        if t_min <= ct <= t_max:
            event_candidates.append(
                {
                    "kind": "cap",
                    "x": round(t_to_x(ct)),
                    "letter": str(cf.get("letter", "A")),
                    "relation": int(cf.get("relation", 0)),
                    "priority": 70,
                }
            )
    if not show_score_axis and is_operation:
        for task in op_info.get("tasks") or []:
            if not task.get("completed"):
                continue
            ct = float(task.get("close_time", 0.0) or 0.0)
            if t_min < ct <= t_max:
                is_prim = int(task.get("category", 2)) == 1
                event_candidates.append(
                    {
                        "kind": "task",
                        "x": round(t_to_x(ct)),
                        "is_primary": is_prim,
                        "priority": 76 if is_prim else 62,
                    }
                )

    placed_events = _schedule_non_overlapping_events(event_candidates, min_gap=28)
    strip_cy = py0_top - 12
    f_ev_micro = assets.font(10, "FB")

    for ev in placed_events:
        ex = max(px0 + 10, min(px1 - 10, ev["x"]))
        kind = ev["kind"]
        if kind == "ach":
            draw.line([(ex, strip_cy + 8), (ex, py1_top)], fill=(255, 210, 60, 70), width=1)
            ach_ico = assets.load_achievement_icon(ev["ach_code"], (16, 16))
            if ach_ico is not None:
                base_img.alpha_composite(ach_ico, (ex - 8, strip_cy - 8))
                draw = ImageDraw.Draw(base_img)
            else:
                draw.ellipse((ex - 6, strip_cy - 6, ex + 6, strip_cy + 6), fill=GOLD)
        elif kind == "fb":
            col = ALLY_GREEN if ev["relation"] == 0 else ENEMY_RED
            bg = (18, 56, 36, 235) if ev["relation"] == 0 else (64, 22, 30, 235)
            draw.line([(ex, strip_cy + 8), (ex, py1_top)], fill=(*col, 70), width=1)
            draw.rounded_rectangle(
                (ex - 11, strip_cy - 7, ex + 11, strip_cy + 7),
                radius=3,
                fill=bg,
                outline=col,
                width=1,
            )
            fw = ui_common.text_width("FB", f_ev_micro)
            draw.text((ex - fw // 2, strip_cy - 6), "FB", fill=col, font=f_ev_micro)
        elif kind == "talent":
            draw.line([(ex, strip_cy + 8), (ex, py1_top)], fill=(255, 210, 60, 80), width=1)
            draw.rounded_rectangle(
                (ex - 8, strip_cy - 7, ex + 8, strip_cy + 7),
                radius=3,
                fill=(56, 44, 14, 235),
                outline=GOLD,
                width=1,
            )
            f_talent = assets.font(10, "★")
            tw = ui_common.text_width("★", f_talent)
            draw.text((ex - tw // 2, strip_cy - 6), "★", fill=GOLD, font=f_talent)
        elif kind == "cap":
            col = ALLY_GREEN if ev["relation"] == 0 else ENEMY_RED
            draw.line([(ex, strip_cy + 8), (ex, py1_top)], fill=(*col, 55), width=1)
            poly = [(ex, strip_cy - 7), (ex + 7, strip_cy), (ex, strip_cy + 7), (ex - 7, strip_cy)]
            draw.polygon(poly, fill=(*col, 230), outline=(14, 24, 36, 255))
            ch = ev["letter"][:1]
            cw = ui_common.text_width(ch, f_ev_micro)
            draw.text((ex - cw // 2, strip_cy - 6), ch, fill=(12, 18, 26), font=f_ev_micro)
        elif kind == "task":
            col = ALLY_GREEN if ev["is_primary"] else GOLD
            draw.line([(ex, strip_cy + 7), (ex, py1_top)], fill=(*col, 90), width=1)
            tag = "P" if ev["is_primary"] else "S"
            draw.rounded_rectangle(
                (ex - 8, strip_cy - 7, ex + 8, strip_cy + 7),
                radius=3,
                fill=(18, 48, 36, 230) if ev["is_primary"] else (50, 40, 16, 230),
                outline=col,
                width=1,
            )
            tw = ui_common.text_width(tag, f_ev_micro)
            draw.text((ex - tw // 2, strip_cy - 6), tag, fill=col, font=f_ev_micro)

    # End-of-line HP percentage callouts in right margin
    end_ay = round(py1_top - (max(0.0, min(100.0, final_ally_pct)) / 100.0) * ph_top)
    end_ey = round(py1_top - (max(0.0, min(100.0, final_enemy_pct)) / 100.0) * ph_top)
    if abs(end_ay - end_ey) < 18:
        if end_ay <= end_ey:
            end_ay -= 9
            end_ey += 9
        else:
            end_ey -= 9
            end_ay += 9
    end_ay = max(py0_top + 6, min(py1_top - 8, end_ay))
    end_ey = max(py0_top + 6, min(py1_top - 8, end_ey))
    ally_call = i18n.t("report.timeline_ally_hp", lang, pct=f"{final_ally_pct:.0f}")
    enemy_call = i18n.t("report.timeline_enemy_hp", lang, pct=f"{final_enemy_pct:.0f}")
    f_al = assets.font(13, ally_call)
    f_en = assets.font(13, enemy_call)
    draw.text((px1 + 8, end_ay - 8), ally_call, fill=ALLY_GREEN, font=f_al)
    draw.text((px1 + 8, end_ey - 8), enemy_call, fill=ENEMY_RED, font=f_en)

    # --- MIDDLE STRIP LABELS (anchored cleanly above lower subplot, clear of upper 0% axis) ---
    mid_lbl_y = py0_bot - 20
    dmg_sub_lbl = i18n.t("report.timeline_dmg_short", lang)
    f_sub = assets.font(12, dmg_sub_lbl)
    draw.text((px0, mid_lbl_y), dmg_sub_lbl, fill=ACCENT_CYAN, font=f_sub)

    # Show subtle right legend for dashed score OR task ticks
    aux_lbl = (
        i18n.t("report.timeline_score_legend", lang)
        if show_score_axis
        else (i18n.t("report.timeline_tasks_legend", lang) if is_operation else "")
    )
    buckets = _compute_60s_buckets(dmg_timeline, t_min, t_max, bucket_sec=60)
    peak_dpm = max((b[3] for b in buckets), default=0.0)
    right_mid_parts = []
    if aux_lbl:
        right_mid_parts.append(aux_lbl)
    if peak_dpm > 0:
        right_mid_parts.append(
            i18n.t("report.timeline_peak_dpm", lang, val=_format_compact_dmg(peak_dpm))
        )
    if right_mid_parts:
        rm_txt = "   ·   ".join(right_mid_parts)
        f_rm = assets.font(12, rm_txt)
        rm_w = ui_common.text_width(rm_txt, f_rm)
        draw.text((px1 - rm_w, mid_lbl_y), rm_txt, fill=(140, 165, 190), font=f_rm)

    # --- LOWER SUBPLOT: Recorder Cumulative Damage Gradient Area + 60s DPM Bars ---
    draw.line([(px0, py0_bot), (px1, py0_bot)], fill=(34, 48, 66, 180), width=1)
    mid_bot_y = py0_bot + ph_bot // 2
    draw.line([(px0, mid_bot_y), (px1, mid_bot_y)], fill=(28, 42, 58, 120), width=1)
    draw.line([(px0, py1_bot), (px1, py1_bot)], fill=(65, 88, 116, 220), width=1)

    max_cumul = max((d for _, d in dmg_timeline), default=0.0)
    owner_final_dmg = float(data.get("owner", {}).get("total_dmg", max_cumul) or max_cumul)
    display_max_dmg = max(max_cumul, owner_final_dmg)
    y_max_cumul = max(display_max_dmg, 1.0)
    max_bucket_delta = max((b[2] for b in buckets), default=0.0)

    bot_overlay = Image.new("RGBA", (pw, ph_bot), (0, 0, 0, 0))
    bdraw = ImageDraw.Draw(bot_overlay)

    # 1. Per-60s segmented DPM bars (peak interval highlighted)
    peak_idx = -1
    if max_bucket_delta > 0:
        peak_idx = max(range(len(buckets)), key=lambda i: buckets[i][2])
        for i_b, (bs, be, b_delta, _) in enumerate(buckets):
            if b_delta <= 0:
                continue
            bx0 = max(0, round(((bs - t_min) / dur) * (pw - 1)) + 2)
            bx1 = min(pw - 1, round(((be - t_min) / dur) * (pw - 1)) - 2)
            if bx1 <= bx0:
                bx1 = min(pw - 1, bx0 + 3)
            bh = max(3, round((b_delta / max_bucket_delta) * (ph_bot - 14)))
            by0 = ph_bot - 1 - bh
            if i_b == peak_idx:
                bdraw.rounded_rectangle(
                    (bx0, by0, bx1, ph_bot - 1),
                    radius=3,
                    fill=(0, 210, 235, 110),
                    outline=(255, 215, 60, 220),
                    width=1,
                )
            else:
                bdraw.rounded_rectangle(
                    (bx0, by0, bx1, ph_bot - 1),
                    radius=2,
                    fill=(0, 150, 185, 68),
                )

    # 2. Cumulative damage gradient area + bright cyan curve
    if dmg_timeline and max_cumul > 0:
        pts_bot = [
            (
                max(0.0, min(1.0, (t - t_min) / dur)) * (pw - 1),
                (1.0 - max(0.0, min(1.0, d / y_max_cumul))) * (ph_bot - 4) + 2,
            )
            for t, d in dmg_timeline
        ]
        # Soft two-stop vertical gradient fill under cumulative curve
        poly_full = [(pts_bot[0][0], ph_bot - 1), *pts_bot, (pts_bot[-1][0], ph_bot - 1)]
        bdraw.polygon(poly_full, fill=(0, 215, 235, 36))
        if len(pts_bot) >= 2:
            bdraw.line(pts_bot, fill=(*ACCENT_CYAN_BRIGHT, 245), width=2)

    base_img.alpha_composite(bot_overlay, (px0, py0_bot))
    draw = ImageDraw.Draw(base_img)

    # Label peak 60s bucket value with dark pill backdrop for contrast over cumulative curve
    if peak_idx >= 0 and max_bucket_delta > 0:
        bs, be, b_delta, _ = buckets[peak_idx]
        pk_cx = round((t_to_x(bs) + t_to_x(be)) / 2)
        pk_h = max(3, round((b_delta / max_bucket_delta) * (ph_bot - 14)))
        pk_txt = _format_compact_dmg(b_delta)
        f_pk = assets.font(10, pk_txt)
        pkw = ui_common.text_width(pk_txt, f_pk)
        pk_x = max(px0 + 4, min(px1 - pkw - 6, pk_cx - pkw // 2))
        pk_y = max(py0_bot + 2, py1_bot - pk_h - 14)
        draw.rounded_rectangle(
            (pk_x - 3, pk_y - 1, pk_x + pkw + 3, pk_y + 12),
            radius=3,
            fill=(14, 22, 34, 215),
        )
        draw.text((pk_x, pk_y), pk_txt, fill=GOLD, font=f_pk)

    # Left & Right edge labels for lower subplot (unified final-damage scale, zero conflict)
    dpm_y_lbl = _format_compact_dmg(display_max_dmg) if display_max_dmg > 0 else "0"
    dlw = ui_common.text_width(dpm_y_lbl, f_axis)
    draw.text((px0 - dlw - 10, py0_bot + 1), dpm_y_lbl, fill=(115, 165, 185), font=f_axis)
    z_lw = ui_common.text_width("0", f_axis)
    draw.text((px0 - z_lw - 10, py1_bot - 12), "0", fill=(105, 125, 145), font=f_axis)

    tot_call = _format_compact_dmg(display_max_dmg)
    draw.text((px1 + 8, py0_bot + 1), tot_call, fill=ACCENT_CYAN_BRIGHT, font=f_end_lbl)
    if peak_dpm > 0:
        dpm_lbl = f"{i18n.t('report.timeline_dpm', lang)} {_format_compact_dmg(peak_dpm)}"
        f_dpm = assets.font(11, dpm_lbl)
        safe_dpm = ui_common.fit_text_ellipsis(dpm_lbl, f_dpm, 74)
        draw.text((px1 + 8, py1_bot - 16), safe_dpm, fill=(225, 195, 85), font=f_dpm)


__all__ = ["render_hp_timeline_card"]
