from dataclasses import dataclass
from math import ceil, cos, degrees, floor, pi, sin
from typing import Optional, Union

from PIL import Image, ImageDraw
from renderer.base import LayerBase
from renderer.const import COLORS_NORMAL
from renderer.data import AcousticTorpedo, ReplayData
from renderer.render import Renderer

_HALF_PI = pi / 2.0

DEFAULT_TORPEDO_MAX_RANGE_BW = 700.0
TORPEDO_RANGE_MARGIN = 1.08
TORPEDO_OOB_MARGIN_BW = 20.0


@dataclass(slots=True)
class _ActiveTorpedo:
    owner_id: int
    params_id: int
    x: float
    y: float
    yaw: float
    speed_bw: float
    shot_id: int
    max_range_bw: float
    traveled_bw: float = 0.0
    yaw_speed: float = 0.0
    just_spawned: bool = True


class LayerTorpedoBase(LayerBase):
    """Class that handles/draws torpedoes to the minimap."""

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
        self._active_torpedoes: dict[int, _ActiveTorpedo] = {}
        self._projectiles: dict = self._renderer.resman.load_json(
            "projectiles.json"
        )
        self._relations = {
            v.ship_id: v.relation
            for v in self._replay_data.player_info.values()
        }
        self._hits: set[int] = set()
        self._acoustic_torpedo_buf: dict[int, AcousticTorpedo] = {}
        self._acoustic_ids: set[int] = set()

    def _get_max_range_bw(self, params_id: int) -> float:
        entry = self._projectiles.get(params_id)
        if (
            isinstance(entry, (list, tuple))
            and len(entry) >= 2
            and isinstance(entry[1], (int, float))
            and entry[1] > 0
        ):
            return (float(entry[1]) / 0.03) * TORPEDO_RANGE_MARGIN
        return DEFAULT_TORPEDO_MAX_RANGE_BW

    def _draw_torpedo_dot(
        self,
        draw: ImageDraw.ImageDraw,
        x: int,
        y: int,
        color: str,
        is_acoustic: bool,
    ) -> None:
        radius = max(2, self._renderer.px(2))
        outline_w = max(1, self._renderer.px(1))
        if is_acoustic:
            ring_r = radius + max(1, self._renderer.px(2))
            draw.ellipse(
                [
                    (x - ring_r - outline_w, y - ring_r - outline_w),
                    (x + ring_r + outline_w, y + ring_r + outline_w),
                ],
                fill=(8, 12, 18, 225),
            )
            draw.ellipse(
                [(x - ring_r, y - ring_r), (x + ring_r, y + ring_r)],
                outline="#9ef6ff",
                width=max(1, self._renderer.px(1)),
            )
        else:
            draw.ellipse(
                [
                    (x - radius - outline_w, y - radius - outline_w),
                    (x + radius + outline_w, y + radius + outline_w),
                ],
                fill=(8, 12, 18, 220),
            )
        draw.ellipse(
            [(x - radius, y - radius), (x + radius, y + radius)],
            fill=color,
        )

    def _torpedo_color(self, relation: int) -> str:
        if self._color:
            return COLORS_NORMAL[0 if self._color == "green" else 1]
        return COLORS_NORMAL.get(relation, COLORS_NORMAL[1])

    def _step_torpedoes(
        self, game_time: int, dt: float, *, collect_dots: bool
    ) -> list[tuple[int, int, str, bool]]:
        events = self._replay_data.events.get(game_time)
        if events is None:
            return []
        self._hits.update(events.evt_hits)

        if not events.evt_torpedo and not self._active_torpedoes:
            return []

        if self._hits and self._active_torpedoes:
            intersection = self._hits.intersection(self._active_torpedoes)
            if intersection:
                for hit in intersection:
                    self._active_torpedoes.pop(hit, None)
                    self._acoustic_ids.discard(hit)
                    self._acoustic_torpedo_buf.pop(hit, None)
                self._hits.difference_update(intersection)

        if events.evt_acoustic_torpedo:
            self._acoustic_ids.update(events.evt_acoustic_torpedo.keys())
            self._acoustic_torpedo_buf.update(events.evt_acoustic_torpedo)

        for sid, torpedo in events.evt_torpedo.items():
            relation = self._relations.get(torpedo.owner_id, 1)
            if relation == 1 and self._renderer.dual_mode:
                continue
            self._active_torpedoes[sid] = _ActiveTorpedo(
                owner_id=torpedo.owner_id,
                params_id=torpedo.params_id,
                x=float(torpedo.origin[0]),
                y=float(torpedo.origin[1]),
                yaw=float(torpedo.yaw),
                speed_bw=float(torpedo.speed_bw),
                shot_id=torpedo.shot_id,
                max_range_bw=self._get_max_range_bw(torpedo.params_id),
                traveled_bw=0.0,
                yaw_speed=0.0,
                just_spawned=True,
            )

        if self._acoustic_torpedo_buf:
            for sid in list(self._acoustic_torpedo_buf):
                state = self._active_torpedoes.get(sid)
                if state is None:
                    continue
                a_torpedo = self._acoustic_torpedo_buf.pop(sid)
                state.x = float(a_torpedo.x)
                state.y = float(a_torpedo.y)
                if round(degrees(a_torpedo.yaw)) != 360:
                    state.yaw = float(a_torpedo.yaw)
                state.yaw_speed = float(a_torpedo.yaw_speed)

        space_size = getattr(self._renderer, "minimap_space_size", 0)
        oob_bound = (
            space_size / 2.0 + TORPEDO_OOB_MARGIN_BW
            if space_size and space_size > 0
            else 0.0
        )
        step_dt = float(dt)
        dots: list[tuple[int, int, str, bool]] = []

        for sid in list(self._active_torpedoes):
            state = self._active_torpedoes[sid]
            relation = self._relations.get(state.owner_id, 1)
            if relation == 1 and self._renderer.dual_mode:
                self._active_torpedoes.pop(sid, None)
                continue

            if state.just_spawned:
                state.just_spawned = False
            else:
                if state.yaw_speed:
                    state.yaw += state.yaw_speed * step_dt
                angle = state.yaw - _HALF_PI
                step_bw = state.speed_bw * step_dt
                state.x += step_bw * cos(angle)
                state.y -= step_bw * sin(angle)
                state.traveled_bw += abs(step_bw)

                if state.traveled_bw > state.max_range_bw or (
                    oob_bound > 0.0
                    and (abs(state.x) > oob_bound or abs(state.y) > oob_bound)
                ):
                    self._active_torpedoes.pop(sid, None)
                    self._acoustic_ids.discard(sid)
                    self._acoustic_torpedo_buf.pop(sid, None)
                    continue

            if collect_dots:
                x, y = self._renderer.get_scaled((state.x, state.y))
                color = self._torpedo_color(relation)
                dots.append((x, y, color, sid in self._acoustic_ids))

        return dots

    def advance_state(self, game_time: int, dt: float = 1.0) -> None:
        """Pure-state fast-forward updating torpedo kinematics, hits, and expiry."""
        self._step_torpedoes(game_time, dt, collect_dots=False)

    def draw(
        self,
        game_time: int,
        draw_or_image: Union[ImageDraw.ImageDraw, Image.Image],
    ):
        """Draws the torpedoes to the minimap."""
        dots = self._step_torpedoes(
            game_time, float(self._renderer.frame_delta), collect_dots=True
        )
        if not dots:
            return

        if isinstance(draw_or_image, ImageDraw.ImageDraw):
            for x, y, color, is_acoustic in dots:
                self._draw_torpedo_dot(draw_or_image, x, y, color, is_acoustic)
            return

        radius = max(2, self._renderer.px(2))
        outline_w = max(1, self._renderer.px(1))
        max_r = radius + max(1, self._renderer.px(2)) + outline_w + 1
        min_x = min(d[0] for d in dots)
        max_x = max(d[0] for d in dots)
        min_y = min(d[1] for d in dots)
        max_y = max(d[1] for d in dots)

        left = max(0, floor(min_x) - max_r)
        top = max(0, floor(min_y) - max_r)
        right = min(draw_or_image.width, ceil(max_x) + max_r + 1)
        bottom = min(draw_or_image.height, ceil(max_y) + max_r + 1)
        if right <= left or bottom <= top:
            return

        overlay = Image.new("RGBA", (right - left, bottom - top), (0, 0, 0, 0))
        overlay_draw = ImageDraw.Draw(overlay)
        for x, y, color, is_acoustic in dots:
            self._draw_torpedo_dot(
                overlay_draw, x - left, y - top, color, is_acoustic
            )
        draw_or_image.alpha_composite(overlay, (left, top))
