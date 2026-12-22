from typing import Optional
from PIL import Image, ImageDraw
from renderer.base import LayerBase
from ..data import ReplayData
from renderer.render import Renderer

COUNTERS = [
    ("Enemy", "DAMAGE", "caused_damage.png", 3, 9),
    ("Agro", "POTENTIAL", "blocked_damage.png", 38, 1),
    ("Spot", "SPOTTING", "assisted_damage.png", 70, 1),
]
COUNTER_COLOR = "#ffffff"

X_POS = 1100
Y_POS = 142


class LayerCounterBase(LayerBase):
    """A class for handling/drawing counters.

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
        self._font_main = self._renderer.resman.load_font(
            filename="warhelios_bold.ttf", size=25
        )
        self._font_com = self._renderer.resman.load_font(
            filename="warhelios_bold.ttf", size=17
        )
        layout = getattr(self._renderer, "layout", None)
        if layout is not None and layout.logs and layout.card_w > 0:
            self._origin_x = layout.counter_x
            self._origin_y = layout.counter_y
            self._right_x: Optional[int] = layout.counter_right_x
        else:
            self._origin_x = self._renderer.px(X_POS)
            self._origin_y = self._renderer.px(Y_POS)
            self._right_x = None
        self._y_positions: list[int] = []
        self._counter_numbers: dict[str, list] = {}
        self._labels_img: Optional[Image.Image] = self._build_labels()

    def _build_labels(self) -> Image.Image:
        """Pre-renders the static counter labels and icons without mutating minimap_bg."""
        space = self._renderer.px(12)
        rows = []
        y_pos = 0
        max_w = self._renderer.px(125)
        max_h = self._renderer.px(95)

        self._y_positions = []
        for counter in COUNTERS:
            _, name, filename, icon_y, offset_x = counter
            icon = self.load_image_fallback([filename], path="counter_icons")
            font = self._font_main if name == "DAMAGE" else self._font_com
            self._y_positions.append(y_pos + self._origin_y)
            tw, th = font.getbbox(name)[2:]
            icon_x = tw + self._renderer.px(offset_x)
            icon_y_px = self._renderer.px(icon_y)
            if icon is not None:
                max_w = max(max_w, icon_x + icon.width)
                max_h = max(max_h, icon_y_px + icon.height)
            else:
                max_w = max(max_w, tw)
            rows.append((name, font, y_pos, icon, icon_x, icon_y_px))
            y_pos += th + space
            max_h = max(max_h, y_pos)

        base = Image.new("RGBA", (max(1, max_w), max(1, max_h)), (0, 0, 0, 0))
        draw = ImageDraw.Draw(base)
        for name, font, row_y, icon, icon_x, icon_y_px in rows:
            draw.text((0, row_y), name, COUNTER_COLOR, font)
            if icon is not None:
                base.alpha_composite(icon, (icon_x, icon_y_px))
        return base

    def draw(self, game_time: int, image: Image.Image):
        """Draws the counters on the minimap image.

        Args:
            game_time (int): Game time. Used to sync. events.
            image (Image.Image): Image where the counters will be pasted on.
        """
        if self._labels_img is not None:
            image.alpha_composite(
                self._labels_img, (self._origin_x, self._origin_y)
            )

        events = self._replay_data.events
        damage_maps = events[game_time].evt_damage_maps or {}
        y_positions = list(reversed(self._y_positions))
        right_x = (
            self._right_x
            if self._right_x is not None
            else (image.width - self._renderer.px(24))
        )

        for counter in COUNTERS:
            (
                name,
                *_,
            ) = counter
            font = self._font_main if name == "Enemy" else self._font_com
            entries = damage_maps.get(name) or {}
            dmg = int(sum(val[1] for val in entries.values()))
            y_pos = y_positions.pop()

            if val := self._counter_numbers.get(name, None):
                l_damage, l_image = val
                if l_damage == dmg:
                    x_pos = right_x - l_image.width
                    image.alpha_composite(l_image, (x_pos, y_pos))
                    continue

            value = f"{dmg:,}".replace(",", " ")
            fw, fh = font.getbbox(value)[2:]
            base = Image.new("RGBA", (max(1, fw), max(1, fh)))
            draw = ImageDraw.Draw(base)
            x_pos = right_x - base.width
            draw.text((0, 0), value, COUNTER_COLOR, font)
            self._counter_numbers[name] = [dmg, base.copy()]
            image.alpha_composite(base, (x_pos, y_pos))
