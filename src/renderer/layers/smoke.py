from math import ceil, floor, pi
from typing import Optional

import numpy as np
from PIL import Image, ImageDraw
from renderer.base import LayerBase
from renderer.data import ReplayData
from renderer.render import Renderer


class LayerSmokeBase(LayerBase):
    """Draws smoke screens using O(1) identity caching and connected-cluster aa=2 patches."""

    def __init__(
        self, renderer: Renderer, replay_data: Optional[ReplayData] = None
    ):
        self._renderer = renderer
        self._replay_data = (
            replay_data if replay_data else self._renderer.replay_data
        )
        self._cached_smokes = None
        self._cached_sig = None
        self._cached_patches: Optional[
            list[tuple[Image.Image, tuple[int, int]]]
        ] = None

    def _render_cluster_patch(
        self,
        circles: list[tuple[int, int, float]],
        canvas_w: int,
        canvas_h: int,
        ring_w: int,
        pad: int,
    ) -> Optional[tuple[Image.Image, tuple[int, int]]]:
        left = max(0, floor(min(x - r for x, _, r in circles)) - pad)
        top = max(0, floor(min(y - r for _, y, r in circles)) - pad)
        right = min(canvas_w, ceil(max(x + r for x, _, r in circles)) + pad + 1)
        bottom = min(canvas_h, ceil(max(y + r for _, y, r in circles)) + pad + 1)
        if right <= left or bottom <= top:
            return None

        w, h = right - left, bottom - top
        aa = 2
        aw, ah = w * aa, h * aa
        aring_w = ring_w * aa

        fill_mask = Image.new("L", (aw, ah), 0)
        fill_draw = ImageDraw.Draw(fill_mask)
        inner_mask = Image.new("L", (aw, ah), 0)
        inner_draw = ImageDraw.Draw(inner_mask)
        ring_img = Image.new("RGBA", (aw, ah), (0, 0, 0, 0))
        ring_draw = ImageDraw.Draw(ring_img)

        dash_unit = max(4, self._renderer.px(9))
        for x, y, r in circles:
            cx = (x - left) * aa
            cy = (y - top) * aa
            ar = r * aa
            fill_draw.ellipse([(cx - ar, cy - ar), (cx + ar, cy + ar)], fill=255)
            ir = max(0.0, ar - aring_w * 1.1)
            if ir > 0:
                inner_draw.ellipse(
                    [(cx - ir, cy - ir), (cx + ir, cy + ir)], fill=255
                )
            dash_count = max(14, round(2 * pi * r / dash_unit))
            step = 360.0 / dash_count
            arc_span = step * 0.56
            bbox = [(cx - ar, cy - ar), (cx + ar, cy + ar)]
            for idx in range(dash_count):
                start = idx * step
                ring_draw.arc(
                    bbox,
                    start=start,
                    end=start + arc_span,
                    fill=(220, 234, 248, 175),
                    width=aring_w,
                )

        # Erase interior overlapping arcs so only the outer perimeter is dashed
        ring_arr = np.array(ring_img)
        inner_arr = np.array(inner_mask)
        ring_arr[:, :, 3] = np.where(inner_arr > 128, 0, ring_arr[:, :, 3])
        ring_clean = Image.fromarray(ring_arr)

        base_hi = Image.new("RGBA", (aw, ah), (0, 0, 0, 0))
        mist_layer = Image.new("RGBA", (aw, ah), (220, 232, 245, 34))  # #dce8f522
        base_hi.paste(mist_layer, (0, 0), mask=fill_mask)
        base_hi = Image.alpha_composite(base_hi, ring_clean)
        base = base_hi.resize((w, h), Image.Resampling.LANCZOS)
        return (base, (left, top))

    @staticmethod
    def _cluster_circles(
        circles: list[tuple[int, int, float]], pad: int
    ) -> list[list[tuple[int, int, float]]]:
        n = len(circles)
        if n <= 1:
            return [circles] if n == 1 else []

        parent = list(range(n))

        def find(i: int) -> int:
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        for i in range(n):
            xi, yi, ri = circles[i]
            for j in range(i + 1, n):
                xj, yj, rj = circles[j]
                thresh = ri + rj + pad
                dx = xi - xj
                dy = yi - yj
                if dx * dx + dy * dy <= thresh * thresh:
                    ri_root = find(i)
                    rj_root = find(j)
                    if ri_root != rj_root:
                        parent[rj_root] = ri_root

        groups: dict[int, list[tuple[int, int, float]]] = {}
        for idx, circle in enumerate(circles):
            groups.setdefault(find(idx), []).append(circle)
        return list(groups.values())

    def draw(self, game_time: int, image: Image.Image):
        """Draws the smokes to the minimap."""
        evt_smoke = self._replay_data.events[game_time].evt_smoke
        if not evt_smoke:
            return

        # O(1) identity fast path before building signature tuple across native subframes
        if evt_smoke is self._cached_smokes and self._cached_patches is not None:
            for patch, pos in self._cached_patches:
                image.alpha_composite(patch, pos)
            return

        smoke_sig = tuple(
            (sid, s.radius, tuple(s.points)) for sid, s in evt_smoke.items()
        )
        if smoke_sig == self._cached_sig and self._cached_patches is not None:
            self._cached_smokes = evt_smoke
            for patch, pos in self._cached_patches:
                image.alpha_composite(patch, pos)
            return

        assert self._renderer.minimap_fg
        circles: list[tuple[int, int, float]] = []
        for smoke in evt_smoke.values():
            r = self._renderer.get_scaled_r(smoke.radius)
            for point in smoke.points:
                x, y = self._renderer.get_scaled(point)
                circles.append((x, y, r))

        if not circles:
            return

        ring_w = max(1, self._renderer.px(1.5))
        pad = ring_w + 2
        patches: list[tuple[Image.Image, tuple[int, int]]] = []
        for cluster in self._cluster_circles(circles, pad):
            rendered = self._render_cluster_patch(
                cluster, image.width, image.height, ring_w, pad
            )
            if rendered is not None:
                patches.append(rendered)

        self._cached_smokes = evt_smoke
        self._cached_sig = smoke_sig
        self._cached_patches = patches
        for patch, pos in patches:
            image.alpha_composite(patch, pos)
