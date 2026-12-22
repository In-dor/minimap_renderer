from typing import Optional
from renderer.data import ReplayData
from renderer.render import Renderer
from renderer.base import LayerBase
from renderer.const import COLORS_NORMAL
from PIL import Image, ImageDraw
from functools import lru_cache


class LayerMarkersBase(LayerBase):
    """A class that draws markers to the minimap.

    Args:
        LayerBase (_type_): _description_
    """

    def __init__(
        self,
        renderer: Renderer,
        replay_data: Optional[ReplayData] = None,
        color: Optional[str] = None,
    ):
        """Initializes this class.

        Args:
            renderer (Renderer): The renderer.
        """
        self._renderer = renderer
        self._replay_data = replay_data if replay_data else self._renderer.replay_data
        self._color = color
        self._abilities = renderer.resman.load_json("abilities.json")

    def draw(self, game_time: int, image: Image.Image):
        """Draws the markers to the minimap image.

        Args:
            game_time (int): The game time.
            image (Image.Image): The minimap image.
        """
        events = self._replay_data.events

        target_ids = set()

        for i in self._renderer.conman.active_consumables.values():
            target_ids.update(i)

        if not target_ids.intersection({10, 11, 12, 13}):
            return

        for vehicle in sorted(
            events[game_time].evt_vehicle.values(),
        ):
            if self._renderer.dual_mode and vehicle.relation == 1:
                continue

            ac = self._renderer.conman.active_consumables.get(
                vehicle.vehicle_id, None
            )
            if not ac or not vehicle.is_visible or not vehicle.is_alive:
                continue

            player = self._replay_data.player_info.get(vehicle.player_id)
            if player is None:
                continue
            abilities = self._abilities.get(player.ship_params_id)
            if not isinstance(abilities, dict):
                continue
            id_to_subtype = abilities.get("id_to_subtype") or {}
            id_to_index = abilities.get("id_to_index") or {}
            x, y = self._renderer.get_scaled((vehicle.x, vehicle.y))

            if self._color:
                color = (
                    COLORS_NORMAL[0] if self._color == "green" else COLORS_NORMAL[1]
                )
            else:
                color = COLORS_NORMAL.get(vehicle.relation, COLORS_NORMAL[1])

            for aid in {10, 11, 12, 13}.intersection(ac):
                idx_val = id_to_index.get(aid, id_to_index.get(str(aid)))
                sub_val = id_to_subtype.get(aid, id_to_subtype.get(str(aid)))
                if idx_val is None or sub_val is None:
                    continue
                name = f"{idx_val}.{sub_val}"
                ab_entry = abilities.get(name)
                if not isinstance(ab_entry, dict):
                    continue
                dist_ship_bw = ab_entry.get("distShip", 0)
                if not dist_ship_bw or dist_ship_bw <= 0:
                    continue
                w = h = max(2, round(self._renderer.get_scaled_r(dist_ship_bw) * 2))

                if "Sonar" in str(idx_val) or aid in (10, 11):
                    per = dist_ship_bw / 200
                    dash = max(8, round(30 * per))
                    shape = self._draw_arc_aa(
                        (w, h), color, dash=dash,
                        width=max(1, self._renderer.px(2)),
                    )
                else:
                    shape = self._draw_ellipse_aa(
                        (w, h), color,
                        width=max(1, self._renderer.px(2)),
                    )
                image.alpha_composite(
                    shape, (x - shape.width // 2, y - shape.height // 2)
                )

    @lru_cache
    def _draw_arc_aa(
        self,
        size: tuple[int, int],
        color: str = "red",
        aa_level=2,
        width=2,
        dash=60,
    ) -> Image.Image:
        w, h = map(lambda s: s * aa_level, size)
        width *= aa_level
        base = Image.new("RGBA", (w, h))
        draw = ImageDraw.Draw(base)

        d = 360 / dash / 2
        s, e = 0, d
        for _ in range(dash):
            draw.arc(
                [(0, 0), (w - 1, h - 1)],
                fill=color,
                start=s,
                end=e,
                width=width,
            )
            s += d * 2
            e = s + d
        shape_image = base.resize(size, resample=Image.Resampling.LANCZOS)
        return shape_image

    @lru_cache
    def _draw_ellipse_aa(
        self, size: tuple[int, int], color: str = "red", aa_level=2, width=2
    ):

        w, h = map(lambda s: s * aa_level, size)
        width *= aa_level
        base = Image.new("RGBA", (w, h))
        draw = ImageDraw.Draw(base)

        draw.ellipse([(0, 0), (w - 1, h - 1)], outline=color, width=width)

        shape_image = base.resize(size, resample=Image.Resampling.LANCZOS)
        return shape_image
