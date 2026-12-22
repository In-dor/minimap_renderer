from collections import OrderedDict
from typing import Optional
import numpy as np

from renderer.data import ReplayData
from renderer.render import Renderer
from renderer.base import LayerBase
from renderer.const import RELATION_NORMAL_STR

from PIL import Image

_PLANE_ICON_CACHE_MAX = 256


class LayerPlaneBase(LayerBase):
    """A class that handles/draws planes.

    Args:
        LayerBase (_type_): _description_
    """

    def __init__(
        self,
        renderer: Renderer,
        replay_data: Optional[ReplayData] = None,
        color: Optional[str] = None,
    ):
        """Initiates this class.

        Args:
            renderer (Renderer): The renderer.
        """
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

    def draw(self, game_time: int, image: Image.Image):
        """Draws the planes to the minimap image.

        Args:
            game_time (int): Game time.
            image (Image.Image): The minimap image.
        """
        planes = self._replay_data.events[game_time].evt_plane

        if not planes:
            return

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
            image.alpha_composite(icon, (x - m1, y - m2))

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
