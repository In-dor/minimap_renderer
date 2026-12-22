from __future__ import annotations

from collections import deque
from math import hypot
from typing import Optional

from PIL import Image, ImageDraw

from renderer.base import LayerBase
from renderer.data import ReplayData
from renderer.render import Renderer

# Four visual-budget alpha buckets from oldest to newest
TRAIL_ALPHA_BUCKETS: tuple[int, int, int, int] = (18, 38, 64, 96)
TRAIL_MAX_GAP_SEC = 3
TRAIL_MAX_SPEED_BW_PER_SEC = 45.0

_TRAIL_RGB_BY_RELATION: dict[int, tuple[int, int, int]] = {
    -1: (224, 242, 255),  # owner: soft crisp white-cyan
    0: (92, 208, 168),    # ally: desaturated sea-green
    1: (230, 106, 90),    # enemy: desaturated coral-red
}


class LayerTrailBase(LayerBase):
    """1 Hz fading ship movement trails with automatic unspot/jump segmentation.

    Maintains per-vehicle history over ``trail_seconds``, draws into the interval
    base canvas in four quantized alpha buckets (18/38/64/96), and fades naturally
    after a ship sinks or goes dark.
    """

    def __init__(
        self,
        renderer: Renderer,
        replay_data: Optional[ReplayData] = None,
        color: Optional[str] = None,
        trail_seconds: Optional[int] = None,
    ):
        self._renderer = renderer
        self._replay_data = (
            replay_data if replay_data is not None else renderer.replay_data
        )
        self._color = color
        default_sec = int(getattr(renderer, "trail_seconds", 45))
        self._trail_seconds: int = max(
            0, int(default_sec if trail_seconds is None else trail_seconds)
        )
        # vehicle_id -> deque[(battle_time_sec, x_bw, y_bw, relation)]
        self._trails: dict[int, deque[tuple[int, float, float, int]]] = {}
        self._last_recorded_time: Optional[int] = None

    def _resolve_battle_time(self, game_time: int) -> int:
        if isinstance(game_time, int):
            return game_time
        return int(getattr(self._renderer, "current_battle_time", 0))

    def _record_positions(self, game_time: int) -> int:
        cur_t = self._resolve_battle_time(game_time)
        if self._trail_seconds <= 0:
            self._last_recorded_time = cur_t
            return cur_t

        if self._last_recorded_time == cur_t:
            return cur_t
        self._last_recorded_time = cur_t

        evt = self._replay_data.events.get(game_time)
        if evt is None:
            evt = self._replay_data.events.get(cur_t)

        cutoff = cur_t - self._trail_seconds
        if evt is not None and evt.evt_vehicle:
            for vid, v in evt.evt_vehicle.items():
                if self._renderer.dual_mode and v.relation == 1:
                    continue
                if not v.is_alive or not v.is_visible:
                    continue
                if v.x == -2500 and v.y == -2500:
                    continue
                hist = self._trails.setdefault(vid, deque())
                if hist and hist[-1][0] == cur_t:
                    hist[-1] = (cur_t, float(v.x), float(v.y), int(v.relation))
                else:
                    hist.append((cur_t, float(v.x), float(v.y), int(v.relation)))

        # Prune aged points so dead/unspotted ship trails fade away naturally
        for vid in list(self._trails):
            hist = self._trails[vid]
            while hist and hist[0][0] < cutoff:
                hist.popleft()
            if not hist:
                self._trails.pop(vid, None)

        return cur_t

    def advance_state(self, game_time: int, dt: float = 1.0) -> None:
        """Pure-state fast-forward updating trail queues with zero PIL allocation."""
        self._record_positions(game_time)

    def _trail_rgb(self, relation: int) -> tuple[int, int, int]:
        if self._color:
            return _TRAIL_RGB_BY_RELATION[0 if self._color == "green" else 1]
        return _TRAIL_RGB_BY_RELATION.get(relation, _TRAIL_RGB_BY_RELATION[1])

    def draw(self, game_time: int, image: Image.Image) -> None:
        """Draws fading movement trails onto ``image`` (called at 1 Hz in base pass)."""
        cur_t = self._record_positions(game_time)
        if self._trail_seconds <= 0 or not self._trails:
            return

        # Collect segments into 4 age-quantized alpha buckets
        buckets: list[list[tuple[tuple[int, int], tuple[int, int], tuple[int, int, int], int]]] = [
            [] for _ in range(len(TRAIL_ALPHA_BUCKETS))
        ]
        base_w = max(1, self._renderer.px(1.5))
        owner_w = max(base_w, self._renderer.px(2))
        span = float(max(1, self._trail_seconds))
        n_buckets = len(TRAIL_ALPHA_BUCKETS)

        for hist in self._trails.values():
            if len(hist) < 2:
                continue
            prev_t, prev_x, prev_y, _ = hist[0]
            prev_px = self._renderer.get_scaled((prev_x, prev_y))
            for t, x, y, rel in list(hist)[1:]:
                cur_px = self._renderer.get_scaled((x, y))
                dt_s = t - prev_t
                if 0 < dt_s <= TRAIL_MAX_GAP_SEC:
                    jump_bw = hypot(x - prev_x, y - prev_y)
                    if jump_bw <= TRAIL_MAX_SPEED_BW_PER_SEC * dt_s and cur_px != prev_px:
                        age = max(0.0, float(cur_t - t))
                        freshness = max(0.0, min(1.0, 1.0 - age / span))
                        b_idx = min(n_buckets - 1, int(freshness * n_buckets))
                        rgb = self._trail_rgb(rel)
                        line_w = owner_w if rel == -1 else base_w
                        buckets[b_idx].append((prev_px, cur_px, rgb, line_w))
                prev_t, prev_x, prev_y = t, x, y
                prev_px = cur_px

        if not any(buckets):
            return

        overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        for b_idx, segs in enumerate(buckets):
            if not segs:
                continue
            alpha = TRAIL_ALPHA_BUCKETS[b_idx]
            for p0, p1, rgb, line_w in segs:
                draw.line([p0, p1], fill=(rgb[0], rgb[1], rgb[2], alpha), width=line_w)

        image.alpha_composite(overlay)
