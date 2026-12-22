from typing import Optional
from PIL import Image, ImageDraw
from renderer import i18n
from renderer.base import LayerBase
from ..data import ReplayData
from renderer.render import Renderer

COUNTERS = [
    ("Enemy", "hud.damage", "caused_damage.png", 3, 9),
    ("Agro", "hud.potential", "blocked_damage.png", 38, 1),
    ("Spot", "hud.spotting", "assisted_damage.png", 70, 1),
]
COUNTER_COLOR = "#ffffff"

X_POS = 1100
Y_POS = 142


class LayerCounterBase(LayerBase):
    """Draws localized DAMAGE / POTENTIAL / SPOTTING counters with dynamic anti-overflow width."""

    def __init__(
        self, renderer: Renderer, replay_data: Optional[ReplayData] = None
    ):
        self._renderer = renderer
        self._replay_data = (
            replay_data if replay_data else self._renderer.replay_data
        )
        self._lang = i18n.normalize_lang(
            getattr(renderer, "lang", "en"), default="en"
        )
        layout = getattr(self._renderer, "layout", None)
        if layout is not None and layout.logs and layout.card_w > 0:
            self._origin_x = layout.counter_x
            self._origin_y = layout.counter_y
            self._right_x: Optional[int] = layout.counter_right_x
            self._avail_w: int = max(1, layout.counter_w)
        else:
            self._origin_x = self._renderer.px(X_POS)
            self._origin_y = self._renderer.px(Y_POS)
            self._right_x = None
            self._avail_w = max(1, self._renderer.px(236))

        self._font_main, self._font_com = self._select_counter_fonts()
        self._font_num_main = self._renderer.resman.load_default_font(size=25)
        self._font_num_com = self._renderer.resman.load_default_font(size=17)
        self._y_positions: list[int] = []
        self._counter_numbers: dict[str, list] = {}
        self._labels_img: Optional[Image.Image] = self._build_labels()

    def _select_counter_fonts(self):
        """Picks language-capable fonts and scales down slightly if labels risk colliding."""
        resman = self._renderer.resman
        # Reserve room on the right for up to 7-digit damage values ("9 999 999")
        sample_num_main = resman.load_default_font(size=25).getbbox("999 999")
        sample_num_com = resman.load_default_font(size=17).getbbox("9 999 999")
        gap_px = self._renderer.px(8)
        icon_est = self._renderer.px(32)
        main_budget = max(
            self._renderer.px(80),
            self._avail_w - (sample_num_main[2] - sample_num_main[0]) - gap_px,
        )
        com_budget = max(
            self._renderer.px(80),
            self._avail_w - (sample_num_com[2] - sample_num_com[0]) - gap_px,
        )

        dmg_label = i18n.t("hud.damage", self._lang)
        main_size = 25
        font_main = resman.load_font_for_lang(self._lang, size=main_size)
        while main_size > 14:
            bb = font_main.getbbox(dmg_label)
            if (bb[2] - bb[0]) + icon_est + self._renderer.px(6) <= main_budget:
                break
            main_size -= 2
            font_main = resman.load_font_for_lang(self._lang, size=main_size)

        other_labels = [
            i18n.t("hud.potential", self._lang),
            i18n.t("hud.spotting", self._lang),
        ]
        com_size = 17
        font_com = resman.load_font_for_lang(self._lang, size=com_size)
        while com_size > 11:
            widest = max(
                (font_com.getbbox(lbl)[2] - font_com.getbbox(lbl)[0])
                for lbl in other_labels
            )
            if widest + icon_est + self._renderer.px(4) <= com_budget:
                break
            com_size -= 1
            font_com = resman.load_font_for_lang(self._lang, size=com_size)

        return font_main, font_com

    def _build_labels(self) -> Image.Image:
        """Pre-renders localized static counter labels and icons without mutating minimap_bg."""
        space = self._renderer.px(12)
        rows = []
        y_pos = 0
        # Keep baseline width strictly > px(125) to prevent label/icon clipping
        max_w = self._renderer.px(126)
        max_h = self._renderer.px(95)

        self._y_positions = []
        for counter in COUNTERS:
            key_name, i18n_key, filename, icon_y, offset_x = counter
            label = i18n.t(i18n_key, self._lang)
            icon = self.load_image_fallback([filename], path="counter_icons")
            font = self._font_main if key_name == "Enemy" else self._font_com
            self._y_positions.append(y_pos + self._origin_y)
            bb = font.getbbox(label)
            tw = bb[2] - bb[0]
            th = max(
                bb[3] - bb[1],
                self._renderer.px(25 if key_name == "Enemy" else 17),
            )
            icon_x = tw + self._renderer.px(offset_x)
            icon_y_px = self._renderer.px(icon_y)
            if icon is not None:
                max_w = max(max_w, icon_x + icon.width)
                max_h = max(max_h, icon_y_px + icon.height)
            else:
                max_w = max(max_w, tw + 2)
            rows.append((label, font, y_pos, bb, icon, icon_x, icon_y_px))
            y_pos += th + space
            max_h = max(max_h, y_pos)

        base = Image.new("RGBA", (max(1, max_w), max(1, max_h)), (0, 0, 0, 0))
        draw = ImageDraw.Draw(base)
        for label, font, row_y, bb, icon, icon_x, icon_y_px in rows:
            draw.text((-min(0, bb[0]), row_y), label, COUNTER_COLOR, font)
            if icon is not None:
                base.alpha_composite(icon, (icon_x, icon_y_px))
        return base

    def draw(self, game_time: int, image: Image.Image):
        """Draws the counters on the minimap image."""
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
            font = self._font_num_main if name == "Enemy" else self._font_num_com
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
