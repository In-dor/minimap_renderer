from functools import lru_cache
from typing import Optional

from PIL import Image, ImageDraw
from renderer.base import LayerBase
from renderer.const import COLORS_NORMAL
from renderer.data import ReplayData
from renderer.render import Renderer

SUBMARINE_LOCATOR_COLOR = "#7cd8ff"


@lru_cache(maxsize=256)
def _draw_arc_aa(
    size: tuple[int, int],
    color: str = "red",
    aa_level: int = 2,
    width: int = 2,
    dash: int = 60,
) -> Image.Image:
    w, h = size[0] * aa_level, size[1] * aa_level
    scaled_w = max(1, width * aa_level)
    base = Image.new("RGBA", (w, h))
    draw = ImageDraw.Draw(base)

    d = 360.0 / max(1, dash) / 2.0
    s = 0.0
    for _ in range(max(1, dash)):
        draw.arc(
            [(0, 0), (w - 1, h - 1)],
            fill=color,
            start=s,
            end=s + d,
            width=scaled_w,
        )
        s += d * 2.0
    return base.resize(size, resample=Image.Resampling.LANCZOS)


@lru_cache(maxsize=256)
def _draw_ellipse_aa(
    size: tuple[int, int],
    color: str = "red",
    aa_level: int = 2,
    width: int = 2,
) -> Image.Image:
    w, h = size[0] * aa_level, size[1] * aa_level
    scaled_w = max(1, width * aa_level)
    base = Image.new("RGBA", (w, h))
    draw = ImageDraw.Draw(base)
    draw.ellipse([(0, 0), (w - 1, h - 1)], outline=color, width=scaled_w)
    return base.resize(size, resample=Image.Resampling.LANCZOS)


@lru_cache(maxsize=256)
def _draw_sub_locator_aa(
    size: tuple[int, int],
    color: str = SUBMARINE_LOCATOR_COLOR,
    aa_level: int = 2,
    width: int = 1,
    dash: int = 28,
    gap: int = 4,
) -> Image.Image:
    """Draws concentric double thin dashed rings for Submarine Surveillance."""
    w, h = size[0] * aa_level, size[1] * aa_level
    scaled_w = max(1, width * aa_level)
    scaled_gap = max(2, gap * aa_level)
    base = Image.new("RGBA", (w, h))
    draw = ImageDraw.Draw(base)

    dash_count = max(8, dash)
    d = 360.0 / dash_count / 2.0
    s = 0.0
    for _ in range(dash_count):
        draw.arc(
            [(0, 0), (w - 1, h - 1)],
            fill=color,
            start=s,
            end=s + d,
            width=scaled_w,
        )
        s += d * 2.0

    if w > scaled_gap * 2 + scaled_w * 2 + 2 and h > scaled_gap * 2 + scaled_w * 2 + 2:
        inner_box = [
            (scaled_gap, scaled_gap),
            (w - 1 - scaled_gap, h - 1 - scaled_gap),
        ]
        s_in = d * 0.5
        for _ in range(dash_count):
            draw.arc(
                inner_box,
                fill=color,
                start=s_in,
                end=s_in + d,
                width=scaled_w,
            )
            s_in += d * 2.0

    return base.resize(size, resample=Image.Resampling.LANCZOS)


class LayerMarkersBase(LayerBase):
    """Draws active detection consumable rings (Radar, Hydro, Submarine Surveillance)."""

    _draw_arc_aa = staticmethod(_draw_arc_aa)
    _draw_ellipse_aa = staticmethod(_draw_ellipse_aa)
    _draw_sub_locator_aa = staticmethod(_draw_sub_locator_aa)

    def __init__(
        self,
        renderer: Renderer,
        replay_data: Optional[ReplayData] = None,
        color: Optional[str] = None,
    ):
        self._renderer = renderer
        self._replay_data = replay_data if replay_data else self._renderer.replay_data
        self._color = color
        self._abilities = renderer.resman.load_json("abilities.json")

    @staticmethod
    def _resolve_ability_entry(
        abilities: dict, aid: int
    ) -> tuple[Optional[str], Optional[dict]]:
        id_to_index = abilities.get("id_to_index") or {}
        id_to_subtype = abilities.get("id_to_subtype") or {}
        idx_val = id_to_index.get(aid, id_to_index.get(str(aid)))
        sub_val = id_to_subtype.get(aid, id_to_subtype.get(str(aid)))

        # 15.0..15.10 replays shift consumable IDs >= 30 by +1 relative to older abilities.json
        if (idx_val is None or sub_val is None) and isinstance(aid, int) and aid >= 30:
            prev_aid = aid - 1
            cand_idx = id_to_index.get(prev_aid, id_to_index.get(str(prev_aid)))
            cand_sub = id_to_subtype.get(prev_aid, id_to_subtype.get(str(prev_aid)))
            if cand_idx is not None and "SubmarineLocator" in str(cand_idx):
                idx_val, sub_val = cand_idx, cand_sub

        if idx_val is None or sub_val is None:
            return None, None
        idx_str = str(idx_val)
        ab_entry = abilities.get(f"{idx_str}.{sub_val}")
        if not isinstance(ab_entry, dict):
            return idx_str, None
        return idx_str, ab_entry

    @staticmethod
    def _classify_marker(idx_name: str) -> Optional[str]:
        if "SubmarineLocator" in idx_name:
            return "sub_locator"
        if "Sonar" in idx_name:
            return "sonar"
        if "RLSSearch" in idx_name or "Radar" in idx_name:
            return "radar"
        return None

    def draw(self, game_time: int, image: Image.Image):
        """Draws active detection rings by iterating only ships with active consumables."""
        active_consumables = self._renderer.conman.active_consumables
        if not active_consumables:
            return

        evt_vehicles = self._replay_data.events[game_time].evt_vehicle
        active_pairs = []
        for vehicle_id, ac in active_consumables.items():
            if not ac:
                continue
            vehicle = evt_vehicles.get(vehicle_id)
            if vehicle is None or not vehicle.is_visible or not vehicle.is_alive:
                continue
            if self._renderer.dual_mode and vehicle.relation == 1:
                continue
            active_pairs.append((vehicle, ac))

        if not active_pairs:
            return

        active_pairs.sort(key=lambda pair: pair[0])

        for vehicle, ac in active_pairs:
            player = self._replay_data.player_info.get(vehicle.player_id)
            if player is None:
                continue
            abilities = self._abilities.get(player.ship_params_id)
            if not isinstance(abilities, dict):
                continue

            x, y = self._renderer.get_scaled((vehicle.x, vehicle.y))
            if self._color:
                color = (
                    COLORS_NORMAL[0] if self._color == "green" else COLORS_NORMAL[1]
                )
            else:
                color = COLORS_NORMAL.get(vehicle.relation, COLORS_NORMAL[1])

            for aid in ac:
                idx_name, ab_entry = self._resolve_ability_entry(abilities, aid)
                if idx_name is None or ab_entry is None:
                    continue
                marker_kind = self._classify_marker(idx_name)
                if marker_kind is None:
                    continue
                dist_ship_bw = ab_entry.get("distShip", 0)
                if not dist_ship_bw or dist_ship_bw <= 0:
                    continue

                w = h = max(2, round(self._renderer.get_scaled_r(dist_ship_bw) * 2))
                if marker_kind == "sub_locator":
                    per = dist_ship_bw / 200.0
                    dash = max(10, round(28 * per))
                    shape = _draw_sub_locator_aa(
                        (w, h),
                        color=SUBMARINE_LOCATOR_COLOR,
                        width=max(1, self._renderer.px(1.5)),
                        dash=dash,
                        gap=max(3, self._renderer.px(4)),
                    )
                elif marker_kind == "sonar":
                    per = dist_ship_bw / 200.0
                    dash = max(8, round(30 * per))
                    shape = _draw_arc_aa(
                        (w, h),
                        color,
                        dash=dash,
                        width=max(1, self._renderer.px(2)),
                    )
                else:
                    shape = _draw_ellipse_aa(
                        (w, h),
                        color,
                        width=max(1, self._renderer.px(2)),
                    )
                image.alpha_composite(
                    shape, (x - shape.width // 2, y - shape.height // 2)
                )
