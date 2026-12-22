import logging
import numpy as np

from PIL import Image, ImageDraw, ImageColor
from .data import PlayerInfo
from .const import COLORS_NORMAL
from typing import Optional


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(name)s | %(levelname)s | %(message)s"
)
LOGGER = logging.getLogger("renderer")
LOGGER.setLevel(logging.INFO)


def draw_grid(size: int = 760, line_width: int = 1) -> Image.Image:
    """Draws a grid to the image and returns it.

    Returns:
        Image.Image: An image with grid on it.
    """
    base = Image.new("RGBA", (size, size))
    draw = ImageDraw.Draw(base)
    for i in range(1, 10):
        pos = round(size * i / 10)
        draw.line(
            [(pos, 0), (pos, base.height - 1)],
            fill="#ffffff40",
            width=line_width,
        )
        draw.line(
            [(0, pos), (base.width - 1, pos)],
            fill="#ffffff40",
            width=line_width,
        )
    draw.rectangle((0, 0, base.width - 1, base.height - 1),
                   outline="#ffffff40", width=line_width)
    return base.copy()


def generate_holder(
    player_info: dict[int, PlayerInfo],
    resman,
    color: Optional[str] = None,
) -> dict[int, Image.Image]:
    """Gets ship information and creates and image with the ship name on it.

    Args:
        player_info (dict[int, PlayerInfo]): Player's information.

    Returns:
        dict[int, tuple[str, str, int, Image.Image]]: Ship's information with
        an image with the ships name on it.
    """
    dict_player_holder: dict[int, Image.Image] = {}
    scale = resman.render_scale
    text_offset = round(16 * scale)
    base_hw = round(100 * scale)
    hh = round(100 * scale)
    stroke_w = max(1, round(1.5 * scale))
    ships = resman.load_json("ships.json")

    for player in player_info.values():
        if color:
            font_color = COLORS_NORMAL[0 if color == "green" else 1]
        else:
            font_color = COLORS_NORMAL[player.relation]

        info = ships[player.ship_params_id]
        ship_name = info["name"]
        font = (
            resman.load_font_with_text(ship_name, size=12)
            if hasattr(resman, "load_font_with_text")
            else resman.load_font(filename="warhelios_bold.ttf", size=12)
        )
        bbox = font.getbbox(ship_name)
        text_w = bbox[2] - bbox[0]
        text_h = bbox[3] - bbox[1]
        hw = max(base_hw, text_w + stroke_w * 4 + round(10 * scale))
        holder: Image.Image = Image.new("RGBA", (hw, hh))
        holder_draw: ImageDraw.ImageDraw = ImageDraw.Draw(holder)
        text_x = round((hw - text_w) / 2) - bbox[0]
        text_y = round(hh - round(12 * scale) - bbox[3])
        holder_draw.text(
            xy=(text_x, text_y),
            text=ship_name,
            fill=font_color,
            font=font,
            stroke_width=stroke_w,
            stroke_fill=(8, 12, 18, 220),
        )
        dict_player_holder[player.id] = holder
    return dict_player_holder


def paste_args_centered(
    image: Image.Image, x: int, y: int, masked=False
) -> dict:
    """Returns named arguments for Image.paste.

    Args:
        image (Image.Image): Image to paste.
        x (_type_): x position.
        y (_type_): y position.
        masked (bool, optional): If masked. Defaults to False.

    Returns:
        dict: Named arguments for Image.paste.
    """

    o = 0  # offset for the legends
    result = {
        "im": image,
        "box": (
            (x - round(image.width / 2)) + o,
            (y - round(image.height / 2)) + o,
        ),
    }
    if masked:
        result.update({"mask": image})
    return result


def draw_health_bar(
    image: Image.Image,
    width=None,
    height=None,
    y_pos=None,
    color="red",
    hp_per=1.0,
    regen_per: float = 0.0,
):
    """Draws a health bar to the image given.

    Args:
        image (Image.Image): The image where the health bar will be draw on.
        width (int, optional): Width of the health bar. Defaults to 50.
        height (int, optional): Height of the health bar. Defaults to 5.
        y_pos (int, optional): Y position of the health bar. Defaults to 65.
        color (str, optional): The color of the health bar. Defaults to "red".
        hp_per (float, optional): Hit points for the health bar.
        Defaults to 1.0.
        regen_per (float, optional): Total HP percentage including healable
        HP. Defaults to 0.0.
    """
    scale = image.height / 100
    width = round(50 * scale) if width is None else width
    height = max(1, round(5 * scale)) if height is None else height
    y_pos = round(65 * scale) if y_pos is None else y_pos
    draw = ImageDraw.Draw(image)
    assert width <= image.width
    assert y_pos < image.height - height
    hp_clamped = max(0.0, min(1.0, float(hp_per)))
    regen_clamped = max(hp_clamped, min(1.0, float(regen_per)))
    x1 = image.width / 2 - width / 2
    y1 = y_pos
    x_end = image.width / 2 + width / 2
    x2 = (x_end - x1) * hp_clamped + x1
    y2 = y_pos + height
    xy2 = (x1, y1, x_end, y2)
    # Dark translucent slot background for high contrast on bright maps/smoke
    draw.rectangle(xy=xy2, fill=(8, 12, 18, 175))
    if regen_clamped > hp_clamped:
        x_regen = (x_end - x1) * regen_clamped + x1
        draw.rectangle(
            xy=(x2, y1, x_regen, y2),
            fill=(208, 218, 228, 165),
        )
    if hp_clamped > 0:
        draw.rectangle(xy=(x1, y1, x2, y2), fill=color)
    draw.rectangle(xy=xy2, outline=color, width=max(1, round(scale)))


def replace_color(img: Image.Image, from_color: str, to_color: str):
    """
    Replaces the color from the image. The image should not be anti-aliased.
    :param img:
    :param from_color:
    :param to_color:
    :return:
    """

    f_color = ImageColor.getrgb(from_color)
    t_color = ImageColor.getrgb(to_color)

    data = np.array(img)
    red, green, blue = data[:, :, 0], data[:, :, 1], data[:, :, 2]
    mask = (red == f_color[0]) & (green == f_color[1]) & (blue == f_color[2])
    data[:, :, :3][mask] = t_color
    return Image.fromarray(data)


def flip_y(n: tuple):
    """Yes. Move along.

    Args:
        n (tuple): Yes.

    Returns:
        _type_: Yes.
    """
    return n[0], -n[1]


def getEquidistantPoints(
    p1: tuple[float, float], p2: tuple[float, float], parts: int
):
    """Generates equidistant points.

    Args:
        p1 (tuple[float, float]): Point 1
        p2 (tuple[float, float]): Point 2
        parts (int): Number of points between point 1 & 2.

    Returns:
        _type_: An iterator the iterates the points between 1 & 2.
    """
    xs = np.round(np.linspace(p1[0], p2[0], parts + 1)).astype(int).tolist()
    ys = np.round(np.linspace(p1[1], p2[1], parts + 1)).astype(int).tolist()
    return zip(xs, ys)
