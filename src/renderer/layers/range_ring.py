from __future__ import annotations

from functools import lru_cache
from typing import Optional

from PIL import Image, ImageDraw

from renderer.base import LayerBase
from renderer.data import ReplayData
from renderer.render import Renderer

MAIN_RANGE_COLOR = (235, 245, 255, 72)
CONCEALMENT_COLOR = (108, 226, 255, 118)
RPF_ARC_COLOR = (255, 214, 92, 185)
RPF_WEDGE_COLOR = (255, 214, 92, 34)


@lru_cache(maxsize=128)
def _draw_dashed_ring_aa(
    diameter: int,
    color_rgba: tuple[int, int, int, int],
    width: int = 1,
    dash_count: int = 44,
    duty: float = 0.52,
    aa_level: int = 2,
) -> Image.Image:
    """Renders an anti-aliased dashed reference circle cached cleanly at module scope."""
    d = max(4, int(diameter))
    w = d * aa_level
    scaled_w = max(1, width * aa_level)
    base = Image.new("RGBA", (w, w), (0, 0, 0, 0))
    draw = ImageDraw.Draw(base)

    n = max(8, int(dash_count))
    step = 360.0 / n
    arc_span = step * max(0.15, min(0.85, float(duty)))
    bbox = [(scaled_w, scaled_w), (w - 1 - scaled_w, w - 1 - scaled_w)]
    for i in range(n):
        start = i * step
        draw.arc(
            bbox,
            start=start,
            end=start + arc_span,
            fill=color_rgba,
            width=scaled_w,
        )
    return base.resize((d, d), resample=Image.Resampling.LANCZOS)


@lru_cache(maxsize=128)
def _draw_rpf_sector_aa(
    diameter: int,
    sector: int,
    width: int = 2,
    aa_level: int = 2,
) -> Image.Image:
    """Renders a lightweight 16-sector (22.5 deg) RPF directional arc around the owner."""
    d = max(16, int(diameter))
    w = d * aa_level
    scaled_w = max(2, width * aa_level)
    base = Image.new("RGBA", (w, w), (0, 0, 0, 0))
    draw = ImageDraw.Draw(base)

    # Verified against real replay 142: sector 0 = North (-90 deg in PIL), CW by 22.5 deg
    center_deg = -90.0 + (int(sector) % 16) * 22.5
    start_deg = center_deg - 11.25
    end_deg = center_deg + 11.25

    outer_box = [(scaled_w, scaled_w), (w - 1 - scaled_w, w - 1 - scaled_w)]
    draw.pieslice(
        outer_box,
        start=start_deg,
        end=end_deg,
        fill=RPF_WEDGE_COLOR,
    )
    # Punch out inner disc so only a clean tactical ring band + bright rim remain
    inner_margin = round(w * 0.24)
    if inner_margin * 2 + 4 < w:
        draw.ellipse(
            [
                (inner_margin, inner_margin),
                (w - 1 - inner_margin, w - 1 - inner_margin),
            ],
            fill=(0, 0, 0, 0),
        )
    draw.arc(
        outer_box,
        start=start_deg,
        end=end_deg,
        fill=RPF_ARC_COLOR,
        width=scaled_w,
    )
    return base.resize((d, d), resample=Image.Resampling.LANCZOS)


class LayerRangeRingBase(LayerBase):
    """Draws recorder main-battery range ring, server-accurate concealment ring, and RPF arc.

    - Main battery ring reuses Ship artillery + fireControl + GMMaxDist + Spotter Plane buff.
    - Concealment ring directly consumes Wave 2C ``evt_owner_tactical.vis_ship`` (in BW units),
      automatically reflecting firing bloom, smoke cover, and cyclone shrinkage.
    - RPF directional arc activates only when ``evt_owner_tactical.rpf_sector >= 0``.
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
        self._ships = renderer.resman.load_json("ships.json")
        self._abilities = renderer.resman.load_json("abilities.json")
        self._owner = self._replay_data.player_info.get(
            self._replay_data.owner_id
        )
        self._base_max_dist_m: float = self._compute_owner_max_dist_m()

    @staticmethod
    def _mapping_get(mapping: dict, key: int):
        return mapping.get(key, mapping.get(str(key)))

    def _compute_owner_max_dist_m(self) -> float:
        if self._owner is None:
            return -1.0
        ship = self._ships.get(self._owner.ship_params_id)
        if not isinstance(ship, dict):
            return -1.0
        if ship.get("species") in ("AirCarrier", "Submarine"):
            return -1.0

        ship_components = self._owner.ship_components or {}
        artillery_comp = ship_components.get("artillery", "")
        fire_control_comp = ship_components.get("fireControl", "")
        ship_comp = ship.get("components", {})
        max_dist = ship_comp.get(artillery_comp, {}).get("maxDist", -1)
        if not max_dist or max_dist <= 0 or max_dist >= 900000:
            return -1.0
        max_dist_coef = ship_comp.get(fire_control_comp, {}).get(
            "maxDistCoef", 1.0
        )
        max_dist = float(max_dist) * float(max_dist_coef)

        try:
            modernizations = self._renderer.resman.load_json("modernizations.json")
        except Exception:
            modernizations = {}
        mb_mods = modernizations.get("mb_range_modifiers", ())
        all_mods = modernizations.get("modernizations", {})

        for mod_id in set(self._owner.modernization).intersection(mb_mods):
            mod_coef = (
                all_mods.get(mod_id, {})
                .get("modifiers", {})
                .get("GMMaxDist")
            )
            if mod_coef:
                max_dist *= float(mod_coef)
        return max_dist

    def _current_main_range_bw(self, owner_vehicle_id: int) -> float:
        if self._base_max_dist_m <= 0.0 or self._owner is None:
            return 0.0
        dist_m = self._base_max_dist_m
        acs = self._renderer.conman.active_consumables.get(owner_vehicle_id)
        if acs and 1 in acs:
            owner_abilities = self._abilities.get(
                self._owner.ship_params_id, {}
            )
            index = self._mapping_get(
                owner_abilities.get("id_to_index", {}), 1
            )
            subtype = self._mapping_get(
                owner_abilities.get("id_to_subtype", {}), 1
            )
            if index is not None and subtype is not None:
                coeff = owner_abilities.get(f"{index}.{subtype}", {}).get(
                    "artilleryDistCoeff"
                )
                if coeff:
                    dist_m *= float(coeff)
        return dist_m / 30.0

    @staticmethod
    def _composite_centered(
        target: Image.Image, sprite: Image.Image, cx: int, cy: int
    ) -> None:
        dx = cx - sprite.width // 2
        dy = cy - sprite.height // 2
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

    def draw(self, game_time: int, image: Image.Image) -> None:
        """Draws owner tactical reference rings onto ``image``."""
        if self._renderer.dual_mode or self._owner is None:
            return

        evt = self._replay_data.events.get(game_time)
        if evt is None:
            return

        owner_v = evt.evt_vehicle.get(self._owner.ship_id)
        if (
            owner_v is None
            or not owner_v.is_alive
            or not owner_v.is_visible
            or (owner_v.x == -2500 and owner_v.y == -2500)
        ):
            return

        cx, cy = self._renderer.get_scaled((owner_v.x, owner_v.y))
        ring_w = max(1, self._renderer.px(1))

        # 1. Main battery firing range ring (faint white dashed circle)
        main_bw = self._current_main_range_bw(owner_v.vehicle_id)
        if main_bw > 0.0:
            r_px = self._renderer.get_scaled_r(main_bw)
            diam = max(8, int(round(r_px)) * 2)
            # Only render if diameter is sane relative to minimap
            if 8 <= diam <= image.width * 4:
                dash_n = max(24, min(96, round(diam / max(8, self._renderer.px(14)))))
                ring_img = _draw_dashed_ring_aa(
                    diam,
                    MAIN_RANGE_COLOR,
                    width=ring_w,
                    dash_count=dash_n,
                    duty=0.45,
                )
                self._composite_centered(image, ring_img, cx, cy)

        # 2. Server-exact dynamic concealment ring (Wave 2C vis_ship in BW units)
        tactical = getattr(evt, "evt_owner_tactical", None)
        if tactical is not None:
            vis_bw = float(getattr(tactical, "vis_ship", 0.0) or 0.0)
            if vis_bw > 0.0:
                vis_r_px = self._renderer.get_scaled_r(vis_bw)
                vis_diam = max(8, int(round(vis_r_px)) * 2)
                if 8 <= vis_diam <= image.width * 4:
                    vis_dash = max(
                        20, min(80, round(vis_diam / max(6, self._renderer.px(10))))
                    )
                    vis_ring = _draw_dashed_ring_aa(
                        vis_diam,
                        CONCEALMENT_COLOR,
                        width=ring_w,
                        dash_count=vis_dash,
                        duty=0.58,
                    )
                    self._composite_centered(image, vis_ring, cx, cy)

            # 3. Optional RPF 16-sector directional arc (only when active in match)
            rpf_sec = int(getattr(tactical, "rpf_sector", -1))
            if 0 <= rpf_sec < 16:
                rpf_diam = max(28, self._renderer.px(68))
                rpf_img = _draw_rpf_sector_aa(
                    rpf_diam,
                    rpf_sec,
                    width=max(2, self._renderer.px(2.5)),
                )
                self._composite_centered(image, rpf_img, cx, cy)
