from collections import OrderedDict
from typing import Optional
from PIL import Image, ImageDraw
from renderer.base import LayerBase
from renderer.render import Renderer
from renderer.const import COLORS_NORMAL, RELATION_NORMAL_STR
from renderer.utils import replace_color
from renderer.data import ReplayData

_PROGRESS_CACHE_MAX = 256


class LayerCaptureBase(LayerBase):
    """A class for handling/drawing capture points.

    Args:
        LayerBase (_type_): _description_
    """

    def __init__(
        self, renderer: Renderer, replay_data: Optional[ReplayData] = None
    ):
        """Initiates this class.

        Args:
            renderer (Renderer): The renderer.
        """
        self._renderer = renderer
        self._replay_data = (
            replay_data if replay_data else self._renderer.replay_data
        )
        self._owner = self._replay_data.player_info.get(
            self._replay_data.owner_id
        )
        self._generated_caps: dict[
            int, tuple[Image.Image, tuple[int, int], int]
        ] = {}
        self._progress_cache: OrderedDict[
            tuple[str, str, float], Optional[Image.Image]
        ] = OrderedDict()

    def draw(self, game_time: int, image: Image.Image):
        """Draws the capture area on the minimap image.

        Args:
            game_time (int): Game time. Used to sync. events.
            image (Image.Image): Image where the capture are will be pasted on.
        """
        events = self._replay_data.events
        cps = events[game_time].evt_control.values()

        for count, cp in enumerate(cps):
            if not cp.is_visible:
                continue

            if count in self._generated_caps:
                cap_image, cap_pos, cap_hash = self._generated_caps[count]
                if hash(cp) == cap_hash:
                    image.alpha_composite(cap_image, cap_pos)
                    continue

            x, y = self._renderer.get_scaled(cp.position)
            radius = self._renderer.get_scaled_r(cp.radius)
            w = h = max(2, round(radius * 2))
            cp_area = self._get_capture_area(cp.relation, (w, h))
            if cp_area is None:
                continue

            if cp.control_point_type == 5:
                icon_name = "flag.png"
            else:
                icon_name = f"lettered_{count}.png"

            relation_str = RELATION_NORMAL_STR.get(cp.relation, "self")
            icon = self.load_image_fallback(
                [icon_name, "flag.png"], path=f"cap_icons.{relation_str}"
            )
            cp_color = COLORS_NORMAL.get(cp.relation, COLORS_NORMAL[-1])

            if (
                cp.has_invaders
                and cp.invader_team != -1
                and self._owner is not None
            ):
                if cp.invader_team == self._owner.team_id:
                    from_color = cp_color
                    to_color = COLORS_NORMAL[0]
                else:
                    from_color = cp_color
                    to_color = COLORS_NORMAL[1]
                progress = self._get_progress(
                    from_color, to_color, cp.progress
                )
            else:
                normal = self.load_image_fallback(["cap_normal.png"])
                if normal is not None:
                    progress = replace_color(normal, "#000000", cp_color)
                else:
                    progress = None

            if progress is not None:
                px = (
                    round(cp_area.width / 2 - progress.width / 2)
                    + self._renderer.px(1)
                )
                py = (
                    round(cp_area.height / 2 - progress.height / 2)
                    + self._renderer.px(1)
                )
                cp_area.alpha_composite(progress, (px, py))

            if icon is not None:
                ix = (
                    round(cp_area.width / 2 - icon.width / 2)
                    + self._renderer.px(1)
                )
                iy = (
                    round(cp_area.height / 2 - icon.height / 2)
                    + self._renderer.px(1)
                )
                cp_area.alpha_composite(icon, (ix, iy))

            cx = round(x - cp_area.width / 2)
            cy = round(y - cp_area.height / 2)

            self._generated_caps[count] = (
                cp_area.copy(),
                (cx, cy),
                hash(cp)
            )

            image.alpha_composite(cp_area, (cx, cy))

    def _get_capture_area(
        self, relation: int, size: tuple
    ) -> Optional[Image.Image]:
        """Loads the proper capture area image from the resources.

        Args:
            relation (int): relation
            size (tuple): size of the image.

        Returns:
            Optional[Image.Image]: Image of the capture area, resized.
        """
        relation_to_str = {-1: "neutral", 0: "ally", 1: "enemy"}
        filename = f"cap_{relation_to_str.get(relation, 'neutral')}.png"
        return self.load_image_fallback(
            [filename, "cap_neutral.png"], size=size, readonly=False
        )

    def _get_progress(
        self, from_color: str, to_color: str, percent: float
    ) -> Optional[Image.Image]:
        """Gets the diamond progress indicator colored by team and quantized percent."""
        clamped = round(max(0.0, min(1.0, float(percent))), 2)
        cache_key = (from_color, to_color, clamped)
        if cache_key in self._progress_cache:
            self._progress_cache.move_to_end(cache_key)
            return self._progress_cache[cache_key]

        pd = self.load_image_fallback(["cap_invaded.png"])
        if pd is None:
            self._progress_cache[cache_key] = None
            if len(self._progress_cache) > _PROGRESS_CACHE_MAX:
                self._progress_cache.popitem(last=False)
            return None

        bg_diamond = replace_color(pd, "#000000", from_color)
        fg_diamond = replace_color(pd, "#000000", to_color)
        mask = Image.new("L", pd.size, 0)
        mask_draw = ImageDraw.Draw(mask)
        mask_draw.pieslice(
            (
                (0, 0),
                (pd.width - 1, pd.height - 1),
            ),
            start=-90,
            end=(-90 + 360 * clamped),
            fill=255,
        )
        bg_diamond.paste(fg_diamond, mask=mask)
        self._progress_cache[cache_key] = bg_diamond
        if len(self._progress_cache) > _PROGRESS_CACHE_MAX:
            self._progress_cache.popitem(last=False)
        return bg_diamond
