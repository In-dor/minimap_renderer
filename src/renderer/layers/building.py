from typing import Optional
from ..data import ReplayData
from renderer.render import Renderer
from renderer.base import LayerBase
from renderer.const import COLORS_NORMAL

from PIL import Image, ImageDraw


class LayerBuildingBase(LayerBase):
    """Class that draws building icons on the minimap.

    Args:
        LayerBase (_type_): Layer base.
    """

    def __init__(
        self,
        renderer: Renderer,
        replay_data: Optional[ReplayData] = None,
    ):
        """Initializes this class.

        Args:
            renderer (Renderer): The renderer.
        """
        self._renderer = renderer
        self._replay_data = (
            replay_data if replay_data else self._renderer.replay_data
        )
        self._buildings: dict = self._renderer.resman.load_json(
            "buildings.json"
        )

    def draw(self, game_time: int, image: Image.Image):
        evt_building = self._replay_data.events[game_time].evt_building
        if not evt_building:
            return

        for b_id, building in evt_building.items():
            bi = self._replay_data.building_info.get(b_id)
            if bi is None or bi.is_hidden or not building.is_visible:
                continue

            species = self._buildings.get(bi.params_id, "Complex")

            if species == "Military":
                icon = self._make_dot_icon(building.is_alive, bi.relation)
            else:
                icon = self._get_icon(
                    building.is_alive,
                    building.is_suppressed,
                    bi.relation,
                    species,
                )
                if icon is None:
                    icon = self._make_dot_icon(building.is_alive, bi.relation)

            pos = self._renderer.get_scaled((building.x, building.y))
            image.alpha_composite(
                icon,
                (
                    pos[0] - round(icon.width / 2),
                    pos[1] - round(icon.height / 2),
                ),
            )

    def _make_dot_icon(self, is_alive: bool, relation: int) -> Image.Image:
        color = (
            COLORS_NORMAL.get(relation, COLORS_NORMAL[1])
            if is_alive
            else "#000000"
        )
        icon_size = max(2, self._renderer.px(5))
        icon = Image.new("RGBA", (icon_size, icon_size))
        icon_draw = ImageDraw.Draw(icon)
        icon_draw.ellipse([(0, 0), (icon_size - 1, icon_size - 1)], fill=color)
        return icon

    def _get_icon(
        self, is_alive: bool, is_suppressed: bool, relation: int, species: str
    ) -> Optional[Image.Image]:
        relation_dict = {-1: "neutral", 0: "ally", 1: "enemy"}
        rel = relation_dict.get(relation, "neutral")

        candidates: list[str] = []
        if is_alive:
            if is_suppressed:
                candidates.append(f"{rel}_{species}_suppressed.png")
            candidates.append(f"{rel}_{species}.png")
            if is_suppressed:
                candidates.append(f"{rel}_Complex_suppressed.png")
            candidates.append(f"{rel}_Complex.png")
        else:
            candidates.append(f"dead_{species}.png")
            candidates.append("dead_Complex.png")
        return self.load_image_fallback(candidates, path="building_icons")
