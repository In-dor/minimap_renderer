from __future__ import annotations

from collections.abc import Sequence
from typing import Optional

from PIL import Image, ImageDraw

from renderer.base import LayerBase
from renderer.const import COLORS_NORMAL
from renderer.data import ReplayData
from renderer.render import Renderer


def _fmt_mmss(sec: float) -> str:
    clamped = max(0, int(round(sec)))
    return f"{clamped // 60:02d}:{clamped % 60:02d}"


class LayerTimelineBase(LayerBase):
    """Bottom-bar match timeline with pre-rendered kill/cap/achievement/slowmo markers.

    Occupies ``LayoutMetrics.bottom_bar_h`` without overlapping the square minimap
    or right HUD cards. Per-frame drawing only composites a thin horizontal strip
    containing the progress fill, playhead cursor, and elapsed timestamp.
    """

    def __init__(
        self,
        renderer: Renderer,
        replay_data: Optional[ReplayData] = None,
        *,
        event_keys: Optional[Sequence[int]] = None,
        slowmo_windows: Optional[Sequence[tuple[float, float]]] = None,
    ):
        self._renderer = renderer
        self._replay_data = (
            replay_data if replay_data is not None else renderer.replay_data
        )
        all_keys = (
            list(event_keys)
            if event_keys is not None
            else sorted(
                k for k in self._replay_data.events if isinstance(k, int)
            )
        )
        self._t_start: float = float(all_keys[0]) if all_keys else 0.0
        self._t_end: float = float(all_keys[-1]) if all_keys else 1.0
        self._span: float = max(1.0, self._t_end - self._t_start)
        self._total_label: str = _fmt_mmss(self._t_end)
        self._slowmo_windows: tuple[tuple[float, float], ...] = tuple(
            (float(s), float(e)) for s, e in (slowmo_windows or ()) if e > s
        )

        self._bar_w: int = 0
        self._bar_h: int = 0
        self._bar_y0: int = 0
        self._track_x0: int = 0
        self._track_x1: int = 0
        self._track_y0: int = 0
        self._track_y1: int = 0
        self._font = renderer.resman.load_default_font(size=10)
        self._bg_strip: Optional[Image.Image] = None
        self._markers_strip: Optional[Image.Image] = None

        layout = getattr(renderer, "layout", None)
        if layout is not None and layout.bottom_bar_h > 0:
            self._build_static_strips(all_keys)

    def _time_to_x(self, t_sec: float) -> int:
        frac = max(0.0, min(1.0, (float(t_sec) - self._t_start) / self._span))
        return round(
            self._track_x0 + frac * max(1, self._track_x1 - self._track_x0)
        )

    def _build_static_strips(self, event_keys: list[int]) -> None:
        layout = self._renderer.layout
        if layout is None or layout.bottom_bar_h <= 0:
            return

        w = layout.width
        h = layout.bottom_bar_h
        self._bar_w = w
        self._bar_h = h
        self._bar_y0 = layout.bottom_bar_y0

        side_pad = max(36, self._renderer.px(52))
        self._track_x0 = side_pad
        self._track_x1 = max(side_pad + 20, w - side_pad)
        track_h = max(4, min(h - 8, self._renderer.px(6)))
        self._track_y0 = (h - track_h) // 2
        self._track_y1 = self._track_y0 + track_h

        bg = Image.new("RGBA", (w, h), (9, 19, 34, 255))
        bg_draw = ImageDraw.Draw(bg)
        # Top separator line cleanly dividing canvas from timeline bar
        bg_draw.line(
            [(0, 0), (w - 1, 0)],
            fill=(66, 118, 164, 165),
            width=max(1, self._renderer.px(1)),
        )
        # Base track groove
        groove_r = max(2, track_h // 2)
        bg_draw.rounded_rectangle(
            [(self._track_x0, self._track_y0), (self._track_x1, self._track_y1)],
            radius=groove_r,
            fill=(24, 46, 72, 235),
            outline=(58, 98, 138, 160),
            width=1,
        )

        # Cyan slow-motion highlight zones
        for ws, we in self._slowmo_windows:
            sx0 = max(self._track_x0, self._time_to_x(ws))
            sx1 = min(self._track_x1, max(sx0 + 2, self._time_to_x(we)))
            bg_draw.rectangle(
                [(sx0, self._track_y0 - 1), (sx1, self._track_y1 + 1)],
                fill=(56, 212, 255, 115),
            )

        # Total duration label on the right
        tb = self._font.getbbox(self._total_label)
        ty = (h - (tb[3] - tb[1])) // 2 - tb[1]
        bg_draw.text(
            (self._track_x1 + max(6, self._renderer.px(8)), ty),
            self._total_label,
            fill=(166, 196, 224, 235),
            font=self._font,
        )

        # Pre-scan key battle events into a transparent marker overlay
        markers = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        m_draw = ImageDraw.Draw(markers)
        events = self._replay_data.events
        owner_vid = self._replay_data.owner_vehicle_id
        owner_id = self._replay_data.owner_id
        owner_avatar_id = self._replay_data.owner_avatar_id
        ally_vids = {
            p.ship_id
            for p in self._replay_data.player_info.values()
            if p.relation in (-1, 0)
        }
        ally_vids.update(
            b.id
            for b in self._replay_data.building_info.values()
            if b.relation in (-1, 0)
        )

        prev_cp_rel: dict[int, int] = {}
        prev_ach_counts: dict[int, int] = {}
        gold_times: list[int] = []
        frag_marks: list[tuple[int, bool, bool]] = []  # (t, enemy_sunk, by_owner)

        for k in event_keys:
            evt = events.get(k)
            if evt is None:
                continue
            if evt.evt_control:
                for cid, cp in evt.evt_control.items():
                    if not cp.is_visible:
                        continue
                    cur_rel = int(cp.relation)
                    if (
                        cid in prev_cp_rel
                        and prev_cp_rel[cid] != cur_rel
                        and cur_rel in (0, 1)
                    ):
                        gold_times.append(k)
                    prev_cp_rel[cid] = cur_rel

            if evt.evt_achievement:
                own_ach = (
                    evt.evt_achievement.get(owner_id)
                    or evt.evt_achievement.get(owner_avatar_id)
                    or {}
                )
                if isinstance(own_ach, dict):
                    gained = False
                    for raw_aid, raw_cnt in own_ach.items():
                        aid = int(raw_aid)
                        cnt = int(raw_cnt)
                        if cnt > prev_ach_counts.get(aid, 0):
                            gained = True
                            prev_ach_counts[aid] = cnt
                    if gained:
                        gold_times.append(k)

            if evt.evt_frag:
                for fr in evt.evt_frag:
                    enemy_sunk = fr.killed_id not in ally_vids
                    by_owner = fr.fragger_id == owner_vid
                    frag_marks.append((k, enemy_sunk, by_owner))

        # Gold ticks for cap flips & owner achievements
        tick_half = max(3, min(h // 2 - 2, self._renderer.px(5)))
        mid_y = (self._track_y0 + self._track_y1) // 2
        tick_w = max(1, self._renderer.px(1.5))
        for gt in gold_times:
            tx = self._time_to_x(gt)
            m_draw.line(
                [(tx, mid_y - tick_half), (tx, mid_y + tick_half)],
                fill=(255, 212, 76, 235),
                width=tick_w,
            )

        # Green/red diamond markers for frags
        d_r = max(3, min(h // 2 - 2, self._renderer.px(4)))
        for ft, enemy_sunk, by_owner in frag_marks:
            fx = self._time_to_x(ft)
            fill_c = COLORS_NORMAL[0] if enemy_sunk else COLORS_NORMAL[1]
            outline_c = "#ffd24c" if by_owner else (8, 14, 22, 230)
            pts = [
                (fx, mid_y - d_r),
                (fx + d_r, mid_y),
                (fx, mid_y + d_r),
                (fx - d_r, mid_y),
            ]
            m_draw.polygon(pts, fill=fill_c, outline=outline_c)

        self._bg_strip = bg
        self._markers_strip = markers

    def draw(
        self,
        game_time: int,
        image: Image.Image,
        *,
        current_time_sec: Optional[float] = None,
    ) -> None:
        """Draws the timeline progress strip onto ``image`` (RGBA or RGB)."""
        if self._bg_strip is None or self._bar_h <= 0:
            return

        if current_time_sec is not None:
            t_sec = float(current_time_sec)
        elif isinstance(game_time, int):
            t_sec = float(game_time)
        else:
            t_sec = float(getattr(self._renderer, "current_battle_time", 0))

        strip = self._bg_strip.copy()
        draw = ImageDraw.Draw(strip)
        cur_x = self._time_to_x(t_sec)

        # Progress fill bar
        if cur_x > self._track_x0:
            groove_r = max(2, (self._track_y1 - self._track_y0) // 2)
            draw.rounded_rectangle(
                [(self._track_x0, self._track_y0), (cur_x, self._track_y1)],
                radius=groove_r,
                fill=(72, 184, 238, 195),
            )

        if self._markers_strip is not None:
            strip.alpha_composite(self._markers_strip, (0, 0))

        # Playhead cursor pip
        mid_y = (self._track_y0 + self._track_y1) // 2
        cur_r = max(3, min(self._bar_h // 2 - 2, self._renderer.px(5)))
        draw.ellipse(
            [(cur_x - cur_r, mid_y - cur_r), (cur_x + cur_r, mid_y + cur_r)],
            fill=(255, 255, 255, 255),
            outline=(14, 34, 56, 240),
            width=1,
        )

        # Elapsed MM:SS on the left
        elapsed_label = _fmt_mmss(t_sec)
        eb = self._font.getbbox(elapsed_label)
        ew = eb[2] - eb[0]
        ey = (self._bar_h - (eb[3] - eb[1])) // 2 - eb[1]
        ex = max(4, self._track_x0 - max(6, self._renderer.px(8)) - ew - eb[0])
        draw.text(
            (ex, ey),
            elapsed_label,
            fill=(232, 244, 255, 245),
            font=self._font,
        )

        if image.mode == "RGBA":
            image.alpha_composite(strip, (0, self._bar_y0))
        else:
            image.paste(strip.convert("RGB"), (0, self._bar_y0))
