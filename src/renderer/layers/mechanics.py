from __future__ import annotations

from dataclasses import dataclass
from math import atan2, ceil, cos, degrees, floor, hypot, pi, sin
from typing import Optional

from PIL import Image, ImageDraw

from renderer.base import LayerBase
from renderer.data import ReplayData
from renderer.render import Renderer

SONAR_PING_DURATION_SEC = 2.5
OIL_LEAK_DURATION_SEC = 6.0
MISSILE_DURATION_SEC = 4.0
MISSILE_DEFAULT_SPEED_BW = 140.0
DEFAULT_MINEFIELD_RADIUS_BW = 45.0
MAX_ACTIVE_AIR_DROPS = 128


@dataclass(slots=True)
class _ActivePing:
    owner_id: int
    x: float
    y: float
    yaw: float
    speed: float
    distance: float
    is_launch_marker: bool
    elapsed: float = 0.0
    duration: float = SONAR_PING_DURATION_SEC


@dataclass(slots=True)
class _ActiveOil:
    vehicle_id: int
    x: float
    y: float
    elapsed: float = 0.0
    duration: float = OIL_LEAK_DURATION_SEC


@dataclass(slots=True)
class _ActiveAirDrop:
    owner_id: int
    kind: str
    x: float
    y: float
    elapsed: float = 0.0
    duration: float = 3.0


@dataclass(slots=True)
class _ActiveMissile:
    shot_id: int
    team_id: int
    x: float
    y: float
    prev_x: float
    prev_y: float
    yaw: float
    target_x: float
    target_y: float
    elapsed: float = 0.0
    duration: float = MISSILE_DURATION_SEC


class LayerMechanicsBase(LayerBase):
    """Visual-budget-controlled battlefield mechanics layer consuming Wave 2C data.

    Activates each sub-renderer strictly on demand (O(1) no-op when absent) and obeys
    strict Z-Order across four passes:
    - ``draw_background`` (1 Hz): moving storm circles (alpha<=35), airship routes
      (alpha<=45), minefield cluster zones (alpha<=45).
    - ``draw_midground`` (1 Hz): airship progress markers, Arms Race buff drop zones.
    - ``draw_dynamic`` (60 FPS): 2.5s sonar ping arcs, oil leaks, lightweight air-drop reticles.
    - ``draw_projectiles`` (60 FPS): guided missile flight streaks.
    """

    def __init__(
        self,
        renderer: Renderer,
        replay_data: Optional[ReplayData] = None,
    ):
        self._renderer = renderer
        self._replay_data = (
            replay_data if replay_data is not None else renderer.replay_data
        )
        owner = self._replay_data.player_info.get(self._replay_data.owner_id)
        self._owner_team_id: int = owner.team_id if owner is not None else 0
        self._vehicle_relation: dict[int, int] = {
            p.ship_id: p.relation for p in self._replay_data.player_info.values()
        }

        # Deduplicated airship paths (real replays may record index + target_id pairs)
        self._airship_paths_by_id: dict[int, tuple[tuple[float, float], ...]] = {}
        self._unique_airship_paths: list[tuple[tuple[float, float], ...]] = []
        self._airship_cum_lens: dict[
            tuple[tuple[float, float], ...], list[float]
        ] = {}
        seen_paths: set[tuple[tuple[float, float], ...]] = set()
        for tid, pts in getattr(self._replay_data, "airship_paths", ()) or ():
            pts_t = tuple((float(p[0]), float(p[1])) for p in pts if len(p) >= 2)
            if len(pts_t) < 2:
                continue
            self._airship_paths_by_id[int(tid)] = pts_t
            if pts_t not in seen_paths:
                seen_paths.add(pts_t)
                self._unique_airship_paths.append(pts_t)
                cum = [0.0]
                for i in range(len(pts_t) - 1):
                    cum.append(
                        cum[-1]
                        + hypot(
                            pts_t[i + 1][0] - pts_t[i][0],
                            pts_t[i + 1][1] - pts_t[i][1],
                        )
                    )
                self._airship_cum_lens[pts_t] = cum

        # Cached background layers
        self._airship_routes_cache: Optional[Image.Image] = None
        self._weather_sig: Optional[tuple] = None
        self._weather_cache: Optional[Image.Image] = None
        self._minefield_sig: Optional[tuple] = None
        self._minefield_patches: Optional[
            list[tuple[Image.Image, tuple[int, int]]]
        ] = None

        # Active timed transient states
        self._active_pings: list[_ActivePing] = []
        self._active_oil: list[_ActiveOil] = []
        self._active_air_drops: list[_ActiveAirDrop] = []
        self._active_missiles: list[_ActiveMissile] = []

    def _ingest_dynamic_transients(self, evt) -> None:
        pings = getattr(evt, "evt_sonar_pings", ()) or ()
        for sp in pings:
            self._active_pings.append(
                _ActivePing(
                    owner_id=int(sp.owner_id),
                    x=float(sp.x),
                    y=float(sp.y),
                    yaw=float(sp.yaw),
                    speed=float(sp.speed or 0.0),
                    distance=float(sp.distance or 0.0),
                    is_launch_marker=bool(sp.is_launch_marker),
                )
            )

        oils = getattr(evt, "evt_oil_leaks", ()) or ()
        for ol in oils:
            self._active_oil.append(
                _ActiveOil(
                    vehicle_id=int(ol.vehicle_id),
                    x=float(ol.x),
                    y=float(ol.y),
                )
            )

        drops = getattr(evt, "evt_air_drops", ()) or ()
        for ad in drops:
            dur = max(2.0, min(6.0, float(ad.fall_time or 0.0) + 1.5))
            self._active_air_drops.append(
                _ActiveAirDrop(
                    owner_id=int(ad.owner_id),
                    kind=str(ad.kind or "depth_charge"),
                    x=float(ad.x),
                    y=float(ad.y),
                    duration=dur,
                )
            )
        if len(self._active_air_drops) > MAX_ACTIVE_AIR_DROPS:
            self._active_air_drops = self._active_air_drops[-MAX_ACTIVE_AIR_DROPS:]

    def _ingest_missiles(self, evt) -> None:
        missiles = getattr(evt, "evt_missiles", ()) or ()
        for m in missiles:
            self._active_missiles.append(
                _ActiveMissile(
                    shot_id=int(m.shot_id),
                    team_id=int(m.team_id),
                    x=float(m.x),
                    y=float(m.y),
                    prev_x=float(m.x),
                    prev_y=float(m.y),
                    yaw=float(m.yaw),
                    target_x=float(m.target_x),
                    target_y=float(m.target_y),
                )
            )

    def _ingest_transients(self, evt) -> None:
        self._ingest_dynamic_transients(evt)
        self._ingest_missiles(evt)

    def _step_transients(self, dt: float) -> None:
        step = max(0.0, float(dt))
        if self._active_pings:
            alive_p: list[_ActivePing] = []
            for p in self._active_pings:
                p.elapsed += step
                if p.elapsed < p.duration:
                    alive_p.append(p)
            self._active_pings = alive_p

        if self._active_oil:
            alive_o: list[_ActiveOil] = []
            for ol in self._active_oil:
                ol.elapsed += step
                if ol.elapsed < ol.duration:
                    alive_o.append(ol)
            self._active_oil = alive_o

        if self._active_air_drops:
            alive_d: list[_ActiveAirDrop] = []
            for ad in self._active_air_drops:
                ad.elapsed += step
                if ad.elapsed < ad.duration:
                    alive_d.append(ad)
            self._active_air_drops = alive_d

        if self._active_missiles:
            space_size = getattr(self._renderer, "minimap_space_size", 0)
            oob = (space_size / 2.0 + 40.0) if space_size and space_size > 0 else 0.0
            alive_m: list[_ActiveMissile] = []
            for m in self._active_missiles:
                m.elapsed += step
                if m.elapsed >= m.duration:
                    continue
                m.prev_x, m.prev_y = m.x, m.y
                step_bw = MISSILE_DEFAULT_SPEED_BW * step
                if m.target_x != 0.0 or m.target_y != 0.0:
                    dx = m.target_x - m.x
                    dy = m.target_y - m.y
                    rem = hypot(dx, dy)
                    if rem <= max(5.0, step_bw):
                        continue
                    m.x += dx / rem * step_bw
                    m.y += dy / rem * step_bw
                else:
                    # BigWorld yaw: 0 = +Y (North), positive clockwise -> dx=sin(yaw), dy=cos(yaw)
                    m.x += sin(m.yaw) * step_bw
                    m.y += cos(m.yaw) * step_bw
                if oob > 0.0 and (abs(m.x) > oob or abs(m.y) > oob):
                    continue
                alive_m.append(m)
            self._active_missiles = alive_m

    def advance_state(self, game_time: int, dt: float = 1.0) -> None:
        """Pure-state fast-forward advancing active pings, oil, drops, and missiles."""
        evt = self._replay_data.events.get(game_time)
        if evt is not None:
            self._ingest_transients(evt)
        self._step_transients(dt)

    # ------------------------------------------------------------------
    # Background pass (1 Hz): Weather storms, Airship routes, Minefields
    # ------------------------------------------------------------------

    def _draw_weather(self, evt, image: Image.Image) -> None:
        weather = getattr(evt, "evt_weather", None)
        if weather is None or not weather.local_zones:
            return
        sig = (image.size, weather.local_zones)
        if sig == self._weather_sig and self._weather_cache is not None:
            image.alpha_composite(self._weather_cache)
            return

        overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        ring_w = max(1, self._renderer.px(1.5))

        for zone in weather.local_zones:
            if len(zone) < 4:
                continue
            _, wx, wy, radius_bw = zone[:4]
            if radius_bw <= 0:
                continue
            cx, cy = self._renderer.get_scaled((wx, wy))
            r_px = self._renderer.get_scaled_r(float(radius_bw))
            if r_px < 2:
                continue
            bbox = [(cx - r_px, cy - r_px), (cx + r_px, cy + r_px)]
            # Strict visual budget: storm fill alpha <= 35
            draw.ellipse(bbox, fill=(120, 158, 198, 30))
            dash_n = max(24, min(72, round(2 * pi * r_px / max(10, self._renderer.px(16)))))
            step = 360.0 / dash_n
            for i in range(dash_n):
                draw.arc(
                    bbox,
                    start=i * step,
                    end=i * step + step * 0.55,
                    fill=(164, 206, 238, 90),
                    width=ring_w,
                )

        self._weather_sig = sig
        self._weather_cache = overlay
        image.alpha_composite(overlay)

    def _draw_airship_routes(self, image: Image.Image) -> None:
        if not self._unique_airship_paths:
            return
        if (
            self._airship_routes_cache is None
            or self._airship_routes_cache.size != image.size
        ):
            overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
            draw = ImageDraw.Draw(overlay)
            line_w = max(1, self._renderer.px(2))
            for pts in self._unique_airship_paths:
                scaled = [self._renderer.get_scaled(p) for p in pts]
                # Soft low-alpha guide polyline (alpha <= 45)
                for i in range(len(scaled) - 1):
                    p0, p1 = scaled[i], scaled[i + 1]
                    if i % 2 == 0:
                        draw.line([p0, p1], fill=(195, 224, 248, 42), width=line_w)
                    else:
                        draw.line([p0, p1], fill=(195, 224, 248, 24), width=line_w)
                # Subtle destination marker ring at path end
                ex, ey = scaled[-1]
                er = max(4, self._renderer.px(6))
                draw.ellipse(
                    [(ex - er, ey - er), (ex + er, ey + er)],
                    outline=(220, 238, 255, 45),
                    width=max(1, self._renderer.px(1)),
                )
            self._airship_routes_cache = overlay
        image.alpha_composite(self._airship_routes_cache)

    @staticmethod
    def _cluster_minefields(
        circles: list[tuple[int, int, float, int, tuple[tuple[int, int], ...]]],
        pad: int,
    ) -> list[list[tuple[int, int, float, int, tuple[tuple[int, int], ...]]]]:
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
            xi, yi, ri = circles[i][0], circles[i][1], circles[i][2]
            for j in range(i + 1, n):
                xj, yj, rj = circles[j][0], circles[j][1], circles[j][2]
                thresh = ri + rj + pad
                if (xi - xj) ** 2 + (yi - yj) ** 2 <= thresh * thresh:
                    ri_r, rj_r = find(i), find(j)
                    if ri_r != rj_r:
                        parent[rj_r] = ri_r

        groups: dict[int, list] = {}
        for idx, item in enumerate(circles):
            groups.setdefault(find(idx), []).append(item)
        return list(groups.values())

    def _draw_minefields(self, evt, image: Image.Image) -> None:
        minefields = getattr(evt, "evt_minefields", None)
        if not minefields:
            return
        sig = (
            image.size,
            tuple(
                (fid, mf.x, mf.y, mf.team_id, len(mf.mines))
                for fid, mf in sorted(minefields.items())
            ),
        )
        if sig == self._minefield_sig and self._minefield_patches is not None:
            for patch, pos in self._minefield_patches:
                image.alpha_composite(patch, pos)
            return

        items = []
        default_r = self._renderer.get_scaled_r(DEFAULT_MINEFIELD_RADIUS_BW)
        for mf in minefields.values():
            cx, cy = self._renderer.get_scaled((mf.x, mf.y))
            mine_pts = tuple(self._renderer.get_scaled(p) for p in mf.mines)
            if mine_pts:
                max_d = max(hypot(px - cx, py - cy) for px, py in mine_pts)
                r_px = max(default_r * 0.65, max_d + max(4, self._renderer.px(6)))
            else:
                r_px = max(6.0, default_r)
            is_ally = mf.team_id == self._owner_team_id
            items.append((cx, cy, r_px, 0 if is_ally else 1, mine_pts))

        pad = max(4, self._renderer.px(5))
        ring_w = max(1, self._renderer.px(1.5))
        dot_r = max(1, self._renderer.px(1.5))
        patches: list[tuple[Image.Image, tuple[int, int]]] = []

        for cluster in self._cluster_minefields(items, pad):
            left = max(0, floor(min(c[0] - c[2] for c in cluster)) - pad)
            top = max(0, floor(min(c[1] - c[2] for c in cluster)) - pad)
            right = min(image.width, ceil(max(c[0] + c[2] for c in cluster)) + pad + 1)
            bottom = min(image.height, ceil(max(c[1] + c[2] for c in cluster)) + pad + 1)
            if right <= left or bottom <= top:
                continue
            patch = Image.new("RGBA", (right - left, bottom - top), (0, 0, 0, 0))
            draw = ImageDraw.Draw(patch)
            for cx, cy, r_px, rel, mine_pts in cluster:
                lx, ly = cx - left, cy - top
                # Strict visual budget: alpha <= 45 for minefield zone fill
                fill_c = (76, 232, 170, 34) if rel == 0 else (254, 96, 56, 38)
                rim_c = (96, 236, 182, 110) if rel == 0 else (255, 118, 76, 120)
                dot_c = (150, 248, 212, 175) if rel == 0 else (255, 176, 112, 185)
                bbox = [(lx - r_px, ly - r_px), (lx + r_px, ly + r_px)]
                draw.ellipse(bbox, fill=fill_c)
                dash_n = max(12, min(40, round(2 * pi * r_px / max(6, self._renderer.px(10)))))
                step = 360.0 / dash_n
                for i in range(dash_n):
                    draw.arc(
                        bbox,
                        start=i * step,
                        end=i * step + step * 0.5,
                        fill=rim_c,
                        width=ring_w,
                    )
                for mx, my in mine_pts:
                    lmx, lmy = mx - left, my - top
                    draw.ellipse(
                        [(lmx - dot_r, lmy - dot_r), (lmx + dot_r, lmy + dot_r)],
                        fill=dot_c,
                    )
            patches.append((patch, (left, top)))

        self._minefield_sig = sig
        self._minefield_patches = patches
        for patch, pos in patches:
            image.alpha_composite(patch, pos)

    def draw_background(self, game_time: int, image: Image.Image) -> None:
        """1 Hz background mechanics pass: weather, airship paths, minefields."""
        evt = self._replay_data.events.get(game_time)
        if evt is not None:
            self._draw_weather(evt, image)
        self._draw_airship_routes(image)
        if evt is not None:
            self._draw_minefields(evt, image)

    # ------------------------------------------------------------------
    # Midground pass (1 Hz): Airship progress icons & Arms Race drops
    # ------------------------------------------------------------------

    def _sample_polyline(
        self, pts: tuple[tuple[float, float], ...], frac: float
    ) -> tuple[float, float, float]:
        cum = self._airship_cum_lens.get(pts)
        if not cum or cum[-1] <= 0.0:
            return pts[0][0], pts[0][1], 0.0
        target_d = max(0.0, min(1.0, frac)) * cum[-1]
        for i in range(len(pts) - 1):
            if target_d <= cum[i + 1] or i == len(pts) - 2:
                seg_len = max(1e-6, cum[i + 1] - cum[i])
                t = max(0.0, min(1.0, (target_d - cum[i]) / seg_len))
                x = pts[i][0] + (pts[i + 1][0] - pts[i][0]) * t
                y = pts[i][1] + (pts[i + 1][1] - pts[i][1]) * t
                dx = pts[i + 1][0] - pts[i][0]
                dy = pts[i + 1][1] - pts[i][1]
                return x, y, atan2(-dy, dx)  # screen angle (y flipped)
        return pts[-1][0], pts[-1][1], 0.0

    def _draw_airships(self, evt, image: Image.Image) -> None:
        airships = getattr(evt, "evt_airships", ()) or ()
        if not airships or not self._unique_airship_paths:
            return

        overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        escort_r = max(10, round(self._renderer.get_scaled_r(100.0)))
        icon_len = max(7, self._renderer.px(10))
        icon_wid = max(4, self._renderer.px(5))
        ring_w = max(1, self._renderer.px(1.5))

        for idx, pt in enumerate(airships):
            pts = self._airship_paths_by_id.get(int(pt.target_id))
            if pts is None and idx < len(self._unique_airship_paths):
                pts = self._unique_airship_paths[idx]
            if pts is None:
                continue

            if pt.path_length and pt.path_length > 0:
                frac = max(0.0, min(1.0, float(pt.progress) / float(pt.path_length)))
            else:
                frac = max(0.0, min(1.0, float(pt.progress)))

            wx, wy, screen_ang = self._sample_polyline(pts, frac)
            cx, cy = self._renderer.get_scaled((wx, wy))

            if pt.defenders_team_id == self._owner_team_id:
                zone_fill = (76, 232, 170, 32)
                rim_c = (76, 232, 170, 165)
                body_c = (116, 244, 196, 235)
            elif pt.defenders_team_id >= 0:
                zone_fill = (254, 77, 42, 32)
                rim_c = (254, 77, 42, 165)
                body_c = (255, 112, 84, 235)
            else:
                zone_fill = (255, 210, 76, 30)
                rim_c = (255, 210, 76, 160)
                body_c = (255, 224, 118, 235)

            # Soft escort zone ring (alpha <= 45)
            draw.ellipse(
                [(cx - escort_r, cy - escort_r), (cx + escort_r, cy + escort_r)],
                fill=zone_fill,
                outline=rim_c,
                width=ring_w,
            )
            # Oriented blimp/diamond airship silhouette
            ca, sa = cos(screen_ang), sin(screen_ang)
            nose = (cx + icon_len * ca, cy + icon_len * sa)
            tail = (cx - icon_len * ca, cy - icon_len * sa)
            port = (cx - icon_wid * sa, cy + icon_wid * ca)
            stbd = (cx + icon_wid * sa, cy - icon_wid * ca)
            draw.polygon([nose, port, tail, stbd], fill=body_c, outline=(10, 18, 28, 230))

        image.alpha_composite(overlay)

    def _draw_drops(self, evt, image: Image.Image) -> None:
        drops = getattr(evt, "evt_drops", ()) or ()
        if not drops:
            return

        cur_t = int(getattr(self._renderer, "current_battle_time", 0))
        overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        ring_w = max(1, self._renderer.px(1.5))
        dia_r = max(3, self._renderer.px(5))
        has_any = False

        for drop in drops:
            if drop.radius <= 0 and drop.x == 0 and drop.y == 0:
                continue
            cx, cy = self._renderer.get_scaled((drop.x, drop.y))
            r_px = max(6.0, self._renderer.get_scaled_r(float(drop.radius or 35.0)))
            is_active = cur_t >= int(drop.start_time)
            bbox = [(cx - r_px, cy - r_px), (cx + r_px, cy + r_px)]
            has_any = True

            if is_active:
                fill_c = (255, 160, 72, 36) if drop.is_contested else (255, 214, 86, 32)
                rim_c = (255, 120, 64, 185) if drop.is_contested else (255, 222, 108, 160)
                draw.ellipse(bbox, fill=fill_c, outline=rim_c, width=ring_w)
                pts = [
                    (cx, cy - dia_r),
                    (cx + dia_r, cy),
                    (cx, cy + dia_r),
                    (cx - dia_r, cy),
                ]
                draw.polygon(pts, fill=(255, 226, 118, 230), outline=(14, 22, 34, 220))
            else:
                # Pending buff drop: faint dashed amber outline
                dash_n = max(12, min(32, round(2 * pi * r_px / max(6, self._renderer.px(10)))))
                step = 360.0 / dash_n
                for i in range(dash_n):
                    draw.arc(
                        bbox,
                        start=i * step,
                        end=i * step + step * 0.45,
                        fill=(255, 214, 96, 105),
                        width=ring_w,
                    )

        if has_any:
            image.alpha_composite(overlay)

    def draw_midground(self, game_time: int, image: Image.Image) -> None:
        """1 Hz midground mechanics pass: airship progress icons & Arms Race drops."""
        evt = self._replay_data.events.get(game_time)
        if evt is None:
            return
        self._draw_airships(evt, image)
        self._draw_drops(evt, image)

    # ------------------------------------------------------------------
    # Dynamic pass (60 FPS): Sonar pings, Oil leaks, Air drops
    # ------------------------------------------------------------------

    def draw_dynamic(self, game_time: int, image: Image.Image) -> None:
        """60 FPS dynamic mechanics pass: sonar ping arcs, oil leaks, air-drop markers."""
        evt = self._replay_data.events.get(game_time)
        if evt is not None:
            self._ingest_dynamic_transients(evt)

        if (
            not self._active_pings
            and not self._active_oil
            and not self._active_air_drops
        ):
            return

        overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        line_w = max(1, self._renderer.px(2))

        # ④ Sonar pings (2.5s traveling wave arc & surface launch crescent)
        for p in self._active_pings:
            frac = max(0.0, min(1.0, p.elapsed / max(0.1, p.duration)))
            alpha = max(0, min(255, round(195 * (1.0 - frac))))
            if alpha <= 4:
                continue
            # Screen PIL angle from BigWorld yaw (yaw=0 -> North=-90 deg, CW positive)
            pil_deg = -90.0 + degrees(p.yaw)
            if p.is_launch_marker:
                cx, cy = self._renderer.get_scaled((p.x, p.y))
                r_px = max(5, round(self._renderer.px(8 + 14 * frac)))
                draw.arc(
                    [(cx - r_px, cy - r_px), (cx + r_px, cy + r_px)],
                    start=pil_deg - 42.0,
                    end=pil_deg + 42.0,
                    fill=(170, 245, 255, alpha),
                    width=line_w,
                )
            else:
                travel_bw = min(
                    p.distance if p.distance > 0 else 250.0,
                    max(0.0, p.speed * p.elapsed),
                )
                px_bw = p.x + sin(p.yaw) * travel_bw
                py_bw = p.y + cos(p.yaw) * travel_bw
                cx, cy = self._renderer.get_scaled((px_bw, py_bw))
                r_px = max(6, round(self._renderer.px(9 + 10 * frac)))
                draw.arc(
                    [(cx - r_px, cy - r_px), (cx + r_px, cy + r_px)],
                    start=pil_deg - 34.0,
                    end=pil_deg + 34.0,
                    fill=(132, 236, 255, alpha),
                    width=line_w,
                )

        # ④ Submarine oil leaks (fading concentric amber/dark buoy rings)
        for ol in self._active_oil:
            frac = max(0.0, min(1.0, ol.elapsed / max(0.1, ol.duration)))
            alpha = max(0, min(255, round(175 * (1.0 - frac))))
            if alpha <= 4:
                continue
            cx, cy = self._renderer.get_scaled((ol.x, ol.y))
            r_in = max(2, self._renderer.px(3))
            r_out = max(5, round(self._renderer.px(6 + 6 * frac)))
            draw.ellipse(
                [(cx - r_out, cy - r_out), (cx + r_out, cy + r_out)],
                outline=(212, 166, 86, alpha),
                width=max(1, self._renderer.px(1.5)),
            )
            draw.ellipse(
                [(cx - r_in, cy - r_in), (cx + r_in, cy + r_in)],
                fill=(42, 36, 28, alpha),
                outline=(235, 194, 118, alpha),
                width=1,
            )

        # ⑤ Lightweight air drops (ASW depth charges / bombs / rockets)
        for ad in self._active_air_drops:
            frac = max(0.0, min(1.0, ad.elapsed / max(0.1, ad.duration)))
            alpha = max(0, min(255, round(135 * (1.0 - frac))))
            if alpha <= 4:
                continue
            cx, cy = self._renderer.get_scaled((ad.x, ad.y))
            if ad.kind == "depth_charge":
                r_px = max(3, round(self._renderer.px(4 + 5 * frac)))
                draw.ellipse(
                    [(cx - r_px, cy - r_px), (cx + r_px, cy + r_px)],
                    outline=(140, 228, 255, alpha),
                    width=max(1, self._renderer.px(1)),
                )
            else:
                r_px = max(2, round(self._renderer.px(3 + 3 * frac)))
                draw.ellipse(
                    [(cx - r_px, cy - r_px), (cx + r_px, cy + r_px)],
                    outline=(255, 198, 102, alpha),
                    width=max(1, self._renderer.px(1)),
                )

        image.alpha_composite(overlay)

    # ------------------------------------------------------------------
    # Projectiles pass (60 FPS): Guided Missiles
    # ------------------------------------------------------------------

    def draw_projectiles(self, game_time: int, image: Image.Image) -> None:
        """60 FPS guided missile streaks pass, then advances timed mechanics by frame_delta."""
        evt = self._replay_data.events.get(game_time)
        if evt is not None:
            self._ingest_missiles(evt)
        if self._active_missiles:
            overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
            draw = ImageDraw.Draw(overlay)
            line_w = max(2, self._renderer.px(2))
            nose_r = max(2, self._renderer.px(2))

            for m in self._active_missiles:
                frac = max(0.0, min(1.0, m.elapsed / max(0.1, m.duration)))
                alpha = max(60, min(255, round(240 * (1.0 - 0.5 * frac))))
                hx, hy = self._renderer.get_scaled((m.x, m.y))
                # Draw a crisp tail extending backward along heading/path
                tail_bw = 26.0
                if hypot(m.x - m.prev_x, m.y - m.prev_y) > 0.5:
                    dx, dy = m.x - m.prev_x, m.y - m.prev_y
                    dlen = hypot(dx, dy)
                    tx_bw = m.x - dx / dlen * tail_bw
                    ty_bw = m.y - dy / dlen * tail_bw
                else:
                    tx_bw = m.x - sin(m.yaw) * tail_bw
                    ty_bw = m.y - cos(m.yaw) * tail_bw
                tx, ty = self._renderer.get_scaled((tx_bw, ty_bw))

                is_ally = m.team_id == self._owner_team_id
                tail_c = (110, 246, 200, alpha) if is_ally else (255, 108, 72, alpha)
                draw.line([(tx, ty), (hx, hy)], fill=tail_c, width=line_w)
                draw.ellipse(
                    [(hx - nose_r, hy - nose_r), (hx + nose_r, hy + nose_r)],
                    fill=(255, 250, 230, alpha),
                )
            image.alpha_composite(overlay)

        dt = float(getattr(self._renderer, "frame_delta", 1.0))
        self._step_transients(dt)

    def draw(self, game_time: int, image: Image.Image) -> None:
        """Full combined pass for non-native rendering and standalone layer tests."""
        self.draw_background(game_time, image)
        self.draw_midground(game_time, image)
        self.draw_dynamic(game_time, image)
        self.draw_projectiles(game_time, image)
