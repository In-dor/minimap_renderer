from collections import deque
from math import ceil, floor
from typing import Optional

from PIL import Image, ImageColor, ImageDraw
from renderer.base import LayerBase
from renderer.const import COLORS_NORMAL
from renderer.render import Renderer

from ..data import ReplayData


SHELL_COLORS = {
    "HE": (247, 167, 47),
    "AP": (200, 244, 255),   # #c8f4ff crisp ice cyan-white for high contrast
    "CS": (255, 92, 200),    # #ff5cc8 distinct bright magenta for SAP
}
SECONDARY_SHELL_COLORS = {k: (*v, 95) for k, v in SHELL_COLORS.items()}
OPAQUE_SHELL_COLORS = {k: (*v, 255) for k, v in SHELL_COLORS.items()}


class LayerShotBase(LayerBase):
    """The class that handles/draws artillery shots."""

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
        self._projectiles: dict[int, deque] = {}
        self._projectiles_data = self._renderer.resman.load_json(
            "projectiles.json"
        )
        self._ships = renderer.resman.load_json("ships.json")
        self._relations = {
            v.ship_id: v.relation
            for v in self._replay_data.player_info.values()
        }
        self._vehicle_components = {
            v.ship_id: (v.ship_params_id, v.ship_components)
            for v in self._replay_data.player_info.values()
        }
        self._main_ammo: dict[int, set[int]] = {}
        for v in self._replay_data.player_info.values():
            spid = v.ship_params_id
            scomp = v.ship_components or {}
            ship_data = self._ships.get(spid, {})
            artillery_key = scomp.get("artillery")
            main_list = (
                ship_data.get("components", {})
                .get(artillery_key, {})
                .get("ammo_list", ())
            )
            self._main_ammo[v.ship_id] = set(main_list)
        self._relation_rgb = {
            rel: ImageColor.getrgb(hex_c)[:3]
            for rel, hex_c in COLORS_NORMAL.items()
        }
        self._empties = 0
        self._hits: set[int] = set()
        self._projectile_phase: dict[int, float] = {}

    def _ingest_shots(
        self,
        evt_shots,
        *,
        game_time: Optional[int] = None,
        target_start_time: Optional[int] = None,
    ) -> None:
        get_scaled = self._renderer.get_scaled
        for shot in evt_shots:
            parts = max(1, int(shot.t_time))
            if (
                target_start_time is not None
                and isinstance(game_time, int)
                and game_time + parts <= target_start_time
            ):
                continue

            ox, oy = float(shot.origin[0]), float(-shot.origin[1])
            dx = (float(shot.destination[0]) - ox) / parts
            dy = (float(-shot.destination[1]) - oy) / parts

            p = self._projectiles.setdefault(shot.shot_id, deque())
            prev_x, prev_y = get_scaled((round(ox), round(oy)), False)

            # Skip index 0 so we never emit a zero-length (origin, origin) first segment.
            for idx in range(1, parts + 1):
                sx, sy = get_scaled(
                    (round(ox + dx * idx), round(oy + dy * idx)), False
                )
                p.append(
                    (
                        shot.owner_id,
                        shot.params_id,
                        sx,
                        sy,
                        prev_x if prev_x is not None else sx,
                        prev_y if prev_y is not None else sy,
                    )
                )
                prev_x, prev_y = sx, sy

    def _advance_projectiles(self, dt: float, *, collect: bool) -> list:
        projectiles = []
        step = float(dt)

        for sid in list(self._projectiles):
            path = self._projectiles.get(sid)
            if not path:
                self._projectiles.pop(sid, None)
                self._projectile_phase.pop(sid, None)
                continue

            # Final segment: render once and expire immediately (no 1-second impact freeze).
            if len(path) == 1:
                if collect:
                    projectiles.append(path[0])
                self._projectiles.pop(sid, None)
                self._projectile_phase.pop(sid, None)
                continue

            phase = self._projectile_phase.get(sid, 0.0)
            if collect:
                current = path[0]
                following = path[1]
                projectile = current[:2] + tuple(
                    a + (b - a) * phase
                    for a, b in zip(current[2:], following[2:])
                )
                projectiles.append(projectile)

            phase += step
            while phase >= 1.0 and path:
                path.popleft()
                phase -= 1.0
            if not path:
                self._projectiles.pop(sid, None)
                self._projectile_phase.pop(sid, None)
            else:
                self._projectile_phase[sid] = phase

        return projectiles

    def advance_state(
        self,
        game_time: int,
        dt: float = 1.0,
        *,
        target_start_time: Optional[int] = None,
    ) -> None:
        """Pure-state fast-forward advancing active shot deques with zero PIL allocation."""
        evt = self._replay_data.events.get(game_time)
        if evt is None:
            return
        if not evt.evt_shot and not self._projectiles:
            return
        if evt.evt_shot:
            self._ingest_shots(
                evt.evt_shot,
                game_time=game_time,
                target_start_time=target_start_time,
            )
        if self._projectiles:
            self._advance_projectiles(dt, collect=False)

    def draw(self, game_time: int, image: Image.Image):
        """Draws artillery shells onto the minimap image."""
        events = self._replay_data.events

        if not events[game_time].evt_shot and not self._projectiles:
            return

        if events[game_time].evt_shot:
            self._ingest_shots(events[game_time].evt_shot)

        projectiles = self._advance_projectiles(
            self._renderer.frame_delta, collect=True
        )

        projectiles.sort(
            key=lambda o: str(self._projectiles_data.get(o[1], "")),
            reverse=True,
        )

        if not projectiles:
            return

        line_width = max(1, self._renderer.px(2))
        padding = line_width + 1

        opaque_lines = []
        alpha_lines = []

        for projectile in projectiles:
            cid, params_id, cx, cy, px, py = projectile
            is_secondary = params_id not in self._main_ammo.get(cid, ())

            if self._renderer.team_tracers:
                rel = self._relations.get(cid)
                if rel is None:
                    continue
                if rel == 1 and self._renderer.dual_mode:
                    continue

                if self._color:
                    rgb = self._relation_rgb[0 if self._color == "green" else 1]
                else:
                    rgb = self._relation_rgb.get(rel, self._relation_rgb[1])

                if is_secondary:
                    alpha_lines.append((cx, cy, px, py, (*rgb, 85)))
                else:
                    opaque_lines.append((cx, cy, px, py, (*rgb, 255)))
            else:
                shell_type = self._projectiles_data.get(params_id)
                if not isinstance(shell_type, str) or shell_type not in SHELL_COLORS:
                    continue
                if is_secondary:
                    alpha_lines.append(
                        (cx, cy, px, py, SECONDARY_SHELL_COLORS[shell_type])
                    )
                else:
                    opaque_lines.append(
                        (cx, cy, px, py, OPAQUE_SHELL_COLORS[shell_type])
                    )

        # Secondary shells use tight local bbox alpha_composite; main shells draw directly.
        if alpha_lines:
            min_x = min_y = float("inf")
            max_x = max_y = float("-inf")
            for cx, cy, px, py, _ in alpha_lines:
                if cx < min_x:
                    min_x = cx
                if px < min_x:
                    min_x = px
                if cx > max_x:
                    max_x = cx
                if px > max_x:
                    max_x = px
                if cy < min_y:
                    min_y = cy
                if py < min_y:
                    min_y = py
                if cy > max_y:
                    max_y = cy
                if py > max_y:
                    max_y = py

            left = max(0, floor(min_x) - padding)
            top = max(0, floor(min_y) - padding)
            right = min(image.width, ceil(max_x) + padding + 1)
            bottom = min(image.height, ceil(max_y) + padding + 1)
            if right > left and bottom > top:
                base = Image.new("RGBA", (right - left, bottom - top))
                draw_sec = ImageDraw.Draw(base)
                for cx, cy, px, py, color in alpha_lines:
                    draw_sec.line(
                        [(cx - left, cy - top), (px - left, py - top)],
                        fill=color,
                        width=line_width,
                    )
                image.alpha_composite(base, (left, top))

        if opaque_lines:
            draw = ImageDraw.Draw(image)
            for cx, cy, px, py, color in opaque_lines:
                draw.line(
                    [(cx, cy), (px, py)],
                    fill=color,
                    width=line_width,
                )
