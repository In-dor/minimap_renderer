from collections import OrderedDict, deque
from functools import lru_cache
from math import atan2, cos, degrees, hypot, radians, sin
from typing import Optional

import numpy as np
from PIL import Image, ImageColor, ImageDraw

from renderer.base import LayerBase
from renderer.const import COLORS_NORMAL, RELATION_NORMAL_STR
from renderer.data import ReplayData
from renderer.render import Renderer

_PLANE_ICON_CACHE_MAX = 256
_PLANE_TRAIL_SEC = 3.0
_PLANE_MIN_HEADING_BW = 3.0
_PLANE_MAX_JUMP_BW_PER_SEC = 130.0


@lru_cache(maxsize=256)
def _draw_chevron_aa(
    radius: int,
    q_deg: int,
    color_rgba: tuple[int, int, int, int],
    width: int = 2,
    aa_level: int = 2,
) -> Image.Image:
    """Renders a 15-degree quantized directional chevron outside an upright plane icon."""
    r = max(6, int(radius))
    pad = max(3, int(width) + 2)
    size = (r + pad) * 2 + 1
    w = size * aa_level
    cx = cy = w / 2.0
    ar = r * aa_level
    sw = max(2, int(width) * aa_level)

    base = Image.new("RGBA", (w, w), (0, 0, 0, 0))
    draw = ImageDraw.Draw(base)

    theta = radians(float(q_deg))
    tip_r = ar + max(4, int(round(3.5 * aa_level)))
    wing_r = max(2.0, ar - max(1, int(round(1.5 * aa_level))))
    spread = radians(26.0)

    tip = (cx + tip_r * cos(theta), cy + tip_r * sin(theta))
    left = (cx + wing_r * cos(theta - spread), cy + wing_r * sin(theta - spread))
    right = (cx + wing_r * cos(theta + spread), cy + wing_r * sin(theta + spread))

    # Subtle dark halo behind chevron so it stays crisp over bright islands/smoke
    draw.line(
        [left, tip, right],
        fill=(8, 12, 18, min(200, color_rgba[3])),
        width=sw + 2 * aa_level,
        joint="curve",
    )
    draw.line(
        [left, tip, right],
        fill=color_rgba,
        width=sw,
        joint="curve",
    )
    return base.resize((size, size), resample=Image.Resampling.LANCZOS)


class LayerPlaneBase(LayerBase):
    """Handles and draws planes with upright icons, 15-deg chevrons, 3s fade trails, and HP bars."""

    def __init__(
        self,
        renderer: Renderer,
        replay_data: Optional[ReplayData] = None,
        color: Optional[str] = None,
    ):
        self._renderer = renderer
        self._replay_data = (
            replay_data if replay_data else self._renderer.replay_data
        )
        self._color = color
        self._planes = renderer.resman.load_json("planes.json")
        self._vehicle_id_to_player = {
            v.ship_id: v for v in self._replay_data.player_info.values()
        }
        self._plane_icon_cache: OrderedDict[
            tuple[int, int, int, int], Optional[Image.Image]
        ] = OrderedDict()
        # plane_id -> deque[(sim_t, x_bw, y_bw)]
        self._history: dict[int, deque[tuple[float, float, float]]] = {}
        # plane_id -> last quantized heading angle in screen degrees (0..345 step 15)
        self._headings: dict[int, int] = {}
        self._sim_time: float = 0.0
        self._relation_rgb = {
            rel: ImageColor.getrgb(hex_c)[:3]
            for rel, hex_c in COLORS_NORMAL.items()
        }

    def _plane_rgb(self, plane_relation: int) -> tuple[int, int, int]:
        if self._color:
            return self._relation_rgb[0 if self._color == "green" else 1]
        return self._relation_rgb.get(plane_relation, self._relation_rgb[1])

    def _update_tracking(self, planes: dict, dt: float) -> None:
        self._sim_time += max(0.0, float(dt))
        now = self._sim_time
        cutoff = now - _PLANE_TRAIL_SEC

        active_ids = set(planes.keys()) if planes else set()
        for pid in list(self._history):
            if pid not in active_ids:
                self._history.pop(pid, None)
                self._headings.pop(pid, None)

        if not planes:
            return

        for pid, plane in planes.items():
            if plane.relation == 1 and self._renderer.dual_mode:
                continue
            px, py = float(plane.position[0]), float(plane.position[1])
            hist = self._history.setdefault(pid, deque())
            if hist:
                prev_t, prev_x, prev_y = hist[-1]
                dt_s = max(0.05, now - prev_t)
                if hypot(px - prev_x, py - prev_y) > _PLANE_MAX_JUMP_BW_PER_SEC * max(1.0, dt_s):
                    hist.clear()
                    self._headings.pop(pid, None)
            hist.append((now, px, py))
            while len(hist) > 2 and hist[0][0] < cutoff:
                hist.popleft()

            # Compute smoothed heading from 1-2s displacement (exempt patrol & < 3 BW hover)
            if plane.purpose in (2, 3):
                self._headings.pop(pid, None)
                continue
            anchor = hist[0]
            for pt in hist:
                if now - pt[0] >= 0.9:
                    anchor = pt
                else:
                    break
            dx_bw = px - anchor[1]
            dy_bw = py - anchor[2]
            if hypot(dx_bw, dy_bw) >= _PLANE_MIN_HEADING_BW:
                # Screen y is flipped relative to BigWorld y
                ang_deg = degrees(atan2(-dy_bw, dx_bw))
                q_deg = (round(ang_deg / 15.0) * 15) % 360
                self._headings[pid] = q_deg

    def advance_state(self, game_time: int, dt: float = 1.0) -> None:
        """Pure-state fast-forward updating plane trails and heading vectors."""
        evt = self._replay_data.events.get(game_time)
        planes = evt.evt_plane if evt is not None else {}
        self._update_tracking(planes, dt)

    @staticmethod
    def _composite_clipped(
        target: Image.Image, sprite: Image.Image, dx: int, dy: int
    ) -> None:
        src_x = max(0, -dx)
        src_y = max(0, -dy)
        dst_x = max(0, dx)
        dst_y = max(0, dy)
        vis_w = min(sprite.width - src_x, target.width - dst_x)
        vis_h = min(sprite.height - src_y, target.height - dst_y)
        if vis_w <= 0 or vis_h <= 0:
            return
        target.alpha_composite(
            sprite,
            dest=(dst_x, dst_y),
            source=(src_x, src_y, src_x + vis_w, src_y + vis_h),
        )

    def draw(self, game_time: int, image: Image.Image):
        """Draws plane trails, heading chevrons, upright icons, and 2px squadron HP bars."""
        evt = self._replay_data.events[game_time]
        planes = evt.evt_plane
        dt = float(getattr(self._renderer, "frame_delta", 1.0))
        self._update_tracking(planes, dt)

        if not planes:
            return

        # 1. Draw 3s short fading trails for non-patrolling squadrons
        now = self._sim_time
        trail_segs: list[tuple[tuple[int, int], tuple[int, int], tuple[int, int, int, int]]] = []
        for plane in planes.values():
            if plane.relation == 1 and self._renderer.dual_mode:
                continue
            if plane.purpose in (2, 3):
                continue
            hist = self._history.get(plane.plane_id)
            if not hist or len(hist) < 2:
                continue
            rgb = self._plane_rgb(plane.relation)
            max_a = 45 if plane.purpose == 1 else 88
            pts = list(hist)
            p_prev = self._renderer.get_scaled((pts[0][1], pts[0][2]))
            for t_i, x_i, y_i in pts[1:]:
                p_cur = self._renderer.get_scaled((x_i, y_i))
                if p_cur != p_prev:
                    age = max(0.0, now - t_i)
                    fresh = max(0.0, min(1.0, 1.0 - age / _PLANE_TRAIL_SEC))
                    alpha = max(12, round(max_a * fresh))
                    trail_segs.append((p_prev, p_cur, (rgb[0], rgb[1], rgb[2], alpha)))
                p_prev = p_cur

        if trail_segs:
            trail_overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
            t_draw = ImageDraw.Draw(trail_overlay)
            tw = max(1, self._renderer.px(1))
            for p0, p1, rgba in trail_segs:
                t_draw.line([p0, p1], fill=rgba, width=tw)
            image.alpha_composite(trail_overlay)

        sq_hp_map = getattr(evt, "evt_squadron_hp", None)
        hp_bars: list[tuple[int, int, int, int, float]] = []
        chev_w = max(1, self._renderer.px(1.5))

        for plane in planes.values():
            if plane.relation == 1 and self._renderer.dual_mode:
                continue

            x, y = self._renderer.get_scaled(plane.position)
            icon = self._get_plane_icon(
                plane.owner_id,
                plane.params_id,
                plane.purpose,
                plane.relation,
            )
            if icon is None:
                continue
            m1 = round(icon.width / 2)
            m2 = round(icon.height / 2)

            # 2. 15-degree quantized heading chevron (keeps UI icon crisp & upright)
            q_deg = self._headings.get(plane.plane_id)
            if q_deg is not None and plane.purpose not in (2, 3):
                rgb = self._plane_rgb(plane.relation)
                c_alpha = 96 if plane.purpose == 1 else 210
                chev_r = max(7, round(max(icon.width, icon.height) * 0.62))
                chev = _draw_chevron_aa(
                    chev_r, q_deg, (rgb[0], rgb[1], rgb[2], c_alpha), width=chev_w
                )
                self._composite_clipped(
                    image, chev, x - chev.width // 2, y - chev.height // 2
                )

            # 3. Upright plane UI symbol
            self._composite_clipped(image, icon, x - m1, y - m2)

            # 4. Ultra-slim 2px squadron HP bar from Wave 2C evt_squadron_hp
            if sq_hp_map and plane.plane_id in sq_hp_map:
                hp_entry = sq_hp_map[plane.plane_id]
                if isinstance(hp_entry, (tuple, list)) and hp_entry:
                    ratio = max(0.0, min(1.0, float(hp_entry[0])))
                    bar_w = max(10, icon.width + self._renderer.px(2))
                    bar_h = max(2, self._renderer.px(2))
                    bx = x - bar_w // 2
                    by = y + m2 + max(2, self._renderer.px(2))
                    hp_bars.append((bx, by, bar_w, bar_h, ratio))

        if hp_bars:
            hp_overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
            h_draw = ImageDraw.Draw(hp_overlay)
            for bx, by, bar_w, bar_h, ratio in hp_bars:
                x0 = max(0, bx)
                y0 = max(0, by)
                x1 = min(image.width - 1, bx + bar_w)
                y1 = min(image.height - 1, by + bar_h - 1)
                if x1 <= x0 or y1 < y0:
                    continue
                h_draw.rectangle([(x0, y0), (x1, y1)], fill=(8, 12, 18, 195))
                fill_w = round((x1 - x0) * ratio)
                if fill_w > 0:
                    if ratio > 0.6:
                        fc = (76, 232, 170, 235)
                    elif ratio > 0.3:
                        fc = (255, 206, 68, 235)
                    else:
                        fc = (254, 77, 42, 235)
                    h_draw.rectangle([(x0, y0), (x0 + fill_w, y1)], fill=fc)
            image.alpha_composite(hp_overlay)

    def _get_plane_icon(
        self, owner_id: int, params_id: int, purpose: int, plane_relation: int
    ) -> Optional[Image.Image]:
        """Loads the plane icon from the resources with bounded instance LRU cache."""
        cache_key = (owner_id, params_id, purpose, plane_relation)
        if cache_key in self._plane_icon_cache:
            self._plane_icon_cache.move_to_end(cache_key)
            return self._plane_icon_cache[cache_key]

        player = self._vehicle_id_to_player.get(owner_id)
        upgrade = False
        if player is not None:
            try:
                upgrade = 22 in player.skills.AirCarrier
            except (IndexError, AttributeError, TypeError):
                upgrade = False

        plane_entry = self._planes.get(params_id, ("Auxiliary", None))
        if isinstance(plane_entry, (list, tuple)) and len(plane_entry) >= 2:
            ptype, ammo = plane_entry[0], plane_entry[1]
        else:
            ptype, ammo = "Auxiliary", None

        if self._color:
            relation = "ally" if self._color == "green" else "enemy"
        else:
            relation = RELATION_NORMAL_STR.get(plane_relation, "enemy")

        icon_res = f"plane_icons.{relation}"

        if purpose in (0, 1):
            if ptype == "Dive":
                candidates = [
                    f"{ptype}_{ammo}.png",
                    f"{ptype}.png",
                    "Auxiliary.png",
                    "Scout.png",
                ]
            else:
                candidates = [
                    f"{ptype}.png",
                    *([] if ammo is None else [f"{ptype}_{ammo}.png"]),
                    "Auxiliary.png",
                    "Scout.png",
                ]
        elif purpose in (2, 3):
            relation = "ally" if plane_relation == -1 else relation
            icon_res = f"plane_icons.{relation}"
            if purpose == 2 and upgrade:
                candidates = [
                    "Cap_upgrade.png",
                    "Cap.png",
                    "Auxiliary.png",
                    "Scout.png",
                ]
            else:
                candidates = ["Cap.png", "Auxiliary.png", "Scout.png"]
        elif purpose == 6:
            candidates = [
                f"Airstrike_{ammo}.png",
                f"{ptype}_{ammo}.png",
                f"{ptype}.png",
                "Auxiliary.png",
                "Scout.png",
            ]
        else:
            candidates = ["Scout.png", "Auxiliary.png"]

        icon = self.load_image_fallback(candidates, path=icon_res)
        if icon is None:
            icon = self.load_image_fallback(
                ["Auxiliary.png", "Scout.png"], path="plane_icons.ally"
            )
        if icon is None:
            self._plane_icon_cache[cache_key] = None
            if len(self._plane_icon_cache) > _PLANE_ICON_CACHE_MAX:
                self._plane_icon_cache.popitem(last=False)
            return None

        if purpose == 1:
            icon_px = np.array(icon, copy=True)
            icon_px[:, :, 3] = (
                icon_px[:, :, 3].astype(np.uint16) * 64 // 255
            ).astype(np.uint8)
            icon = Image.fromarray(icon_px)

        self._plane_icon_cache[cache_key] = icon
        if len(self._plane_icon_cache) > _PLANE_ICON_CACHE_MAX:
            self._plane_icon_cache.popitem(last=False)
        return icon
