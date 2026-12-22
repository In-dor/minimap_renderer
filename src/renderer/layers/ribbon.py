from typing import Optional
from PIL import Image, ImageDraw
from renderer.base import LayerBase
from ..data import ReplayData
from renderer.render import Renderer


# ModsShell.API_v_1_0.constantsGate.Constants
SOLO_MAP = {
    1: "torpedo",
    3: "plane",
    4: "crit",
    5: "frag",
    6: "burn",
    7: "flood",
    8: "citadel",
    9: "base_defense",
    10: "base_capture",
    11: "base_capture_assist",
    12: "suppressed",
    13: "secondary_caliber",
    18: "building_kill",
    19: "detected",
    27: "splane",
    31: "dbomb",
    33: "drop",
    46: "demining_mine",
    47: "demining_minefield",
    54: "assist",
    55: "missile",
}


class LayerRibbonBase(LayerBase):
    """The class for handling ribbons & achievements.

    Args:
        LayerBase (_type_): _description_
    """

    def __init__(self, renderer: Renderer, replay_data: Optional[ReplayData] = None):
        self._renderer = renderer
        self._replay_data = replay_data if replay_data else self._renderer.replay_data
        self._font = self._renderer.resman.load_font(
            filename="warhelios_bold.ttf", size=25
        )
        self._images: dict[tuple, tuple[int, Image.Image]] = {}
        self._achievements = renderer.resman.load_json("achievements.json")

    def draw(self, game_time: int, image: Image.Image):
        """Draws the ribbons/achievements into the image.

        Args:
            game_time (int): The game time.
            image (Image.Image): The image.
        """
        evt_ribbons = self._replay_data.events[game_time].evt_ribbon
        evt_achievement = self._replay_data.events[game_time].evt_achievement

        layout = getattr(self._renderer, "layout", None)
        if layout is not None and layout.logs and layout.card_w > 0:
            base_start_x = layout.ribbon_start_x
            inner_w = layout.ribbon_inner_w
            y_pos = layout.ribbon_y0
            max_y = layout.ribbon_max_y
        else:
            base_start_x = self._renderer.px(812)
            inner_w = max(1, self._renderer.px(532))
            y_pos = self._renderer.px(258)
            max_y = self._renderer.px(504)

        rib_cols = 4
        rib_start_x = base_start_x
        x_pos = rib_start_x
        rib_layout_ready = False
        last_y_height = 0
        drawn_ribbons = 0

        # Some versions use avatar_id, others use vehicle_id.
        # Check both.
        if not (ribbons := evt_ribbons.get(self._replay_data.owner_vehicle_id)):
            ribbons = evt_ribbons.get(self._replay_data.owner_avatar_id)

        if evt_ribbons := ribbons:
            totals: dict[str, int] = {}

            for r_id, count in evt_ribbons.items():
                name = None
                match r_id:
                    case 0 | 14 | 15 | 16 | 17 | 28:
                        name = "main_caliber"
                    case 24 | 25 | 26 | 30 | 34 | 35:
                        name = "rocket"
                    case 2 | 20 | 21 | 22 | 23 | 29:
                        name = "bomb"
                    case 39 | 40 | 41:
                        name = "acoustic_hit"
                    case 43 | 44:
                        name = "dbomb"
                    case 45:
                        name = "dbomb_mine"
                    case 48 | 49:
                        name = "torpedo_photon"
                    case 50:
                        name = "aim_pulse_torpedo_photon"
                    case 51:
                        name = "phaser_laser"
                    case 52 | 53:
                        name = "shield"
                    case _ as solo:
                        name = SOLO_MAP.get(solo, f"unknown_{solo}")
                if name:
                    totals.setdefault(name, 0)
                    totals[name] += count

            for r_name, r_count in totals.items():
                r_res = "ribbon_icons"
                if "unknown" in r_name:
                    f_name = "ribbon_unknown.png"
                else:
                    f_name = f"ribbon_{r_name}.png"

                cache_key = ("ribbon", r_name)
                cached = self._images.get(cache_key)
                if cached is not None and cached[0] == r_count:
                    r_img = cached[1]
                else:
                    r_img = self.load_image_fallback(
                        [f_name, "ribbon_unknown.png"],
                        path=r_res,
                        readonly=False,
                    )
                    if r_img is None:
                        continue
                    r_draw = ImageDraw.Draw(r_img)
                    text = f"x{r_count}"
                    t_bbox = self._font.getbbox(text)
                    t_w = t_bbox[2] - t_bbox[0]
                    t_h = t_bbox[3] - t_bbox[1]
                    r_draw.text(
                        (
                            (r_img.width - t_w) - self._renderer.px(4) - t_bbox[0],
                            (r_img.height - t_h) - self._renderer.px(4) - t_bbox[1],
                        ),
                        text,
                        "white",
                        self._font,
                        stroke_fill="black",
                        stroke_width=max(1, self._renderer.px(1)),
                    )
                    self._images[cache_key] = (r_count, r_img.copy())

                if not rib_layout_ready:
                    rib_cols = max(1, inner_w // max(1, r_img.width))
                    leftover = max(0, inner_w - rib_cols * r_img.width)
                    rib_start_x = base_start_x + leftover // 2
                    x_pos = rib_start_x
                    rib_layout_ready = True

                if y_pos + r_img.height > max_y:
                    break

                image.alpha_composite(r_img, (x_pos, y_pos))
                drawn_ribbons += 1
                x_pos += r_img.width
                last_y_height = r_img.height

                if drawn_ribbons % rib_cols == 0:
                    y_pos += r_img.height
                    x_pos = rib_start_x

        if drawn_ribbons > 0 and drawn_ribbons % rib_cols != 0:
            y_pos += last_y_height

        if achievements := evt_achievement.get(self._replay_data.owner_id, None):
            ach_cols = 6
            ach_start_x = base_start_x
            a_x_pos = ach_start_x
            ach_layout_ready = False
            drawn_ach = 0
            for a_id, a_count in achievements.items():
                cache_key = ("ach", a_id)
                cached = self._images.get(cache_key)
                if cached is not None and cached[0] == a_count:
                    a_image = cached[1]
                else:
                    ui_name = self._achievements.get(a_id)
                    a_candidates = (
                        [f"icon_achievement_{ui_name}.png", "default.png"]
                        if ui_name
                        else ["default.png"]
                    )
                    a_image = self.load_image_fallback(
                        a_candidates, path="achievement_icons", readonly=False
                    )
                    if a_image is None:
                        continue

                    if a_count > 1:
                        a_image_draw = ImageDraw.Draw(a_image)
                        a_bbox = self._font.getbbox(f"x{a_count}")
                        a_tw = a_bbox[2] - a_bbox[0]
                        a_th = a_bbox[3] - a_bbox[1]
                        a_image_draw.text(
                            (
                                (a_image.width - a_tw - self._renderer.px(4) - a_bbox[0]),
                                (a_image.height - a_th - self._renderer.px(4) - a_bbox[1]),
                            ),
                            f"x{a_count}",
                            "white",
                            self._font,
                            stroke_width=max(1, self._renderer.px(1)),
                            stroke_fill="black",
                        )
                    self._images[cache_key] = (a_count, a_image.copy())

                if not ach_layout_ready:
                    ach_cols = max(1, inner_w // max(1, a_image.width))
                    leftover = max(0, inner_w - ach_cols * a_image.width)
                    ach_start_x = base_start_x + leftover // 2
                    a_x_pos = ach_start_x
                    ach_layout_ready = True

                if y_pos + a_image.height > max_y:
                    break

                image.alpha_composite(a_image, (a_x_pos, y_pos))
                drawn_ach += 1
                a_x_pos += a_image.width

                if drawn_ach % ach_cols == 0:
                    y_pos += a_image.height
                    a_x_pos = ach_start_x
