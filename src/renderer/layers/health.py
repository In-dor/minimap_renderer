import numpy as np

from typing import Optional
from renderer.data import ReplayData
from renderer.render import Renderer
from renderer.base import LayerBase
from PIL import Image, ImageDraw, ImageColor
from math import floor

from .counter import X_POS as COUNTERS_POS

CENTER = (800 + COUNTERS_POS) // 2
SKILLS_ORDER = [
    "AirCarrier",
    "Battleship",
    "Cruiser",
    "Destroyer",
    "Auxiliary",
    "Submarine",
]
FIRE_PREVENTION_ID = 14
BURN_NODE_BITS = 4
BURN_NODE_POSITIONS = [
    [None, None, None, None],
    [(0.5, 0.52), None, None, None],  # subs
    [(0.125, 0.52), None, None, (0.875, 0.52)],  # only auxiliary ships?
    [(0.125, 0.52), (0.5, 0.52), None, (0.875, 0.52)],  # battleships w/ FP
    [
        (0.125, 0.52),
        (0.375, 0.52),
        (0.625, 0.52),
        (0.875, 0.52),
    ],  # everything else
]
FLOOD_NODE_BITS = 2
FLOOD_NODE_POSITIONS = [
    [None, None],
    [(0.5, 0.86), None],  # subs
    [(0.252, 0.86), (0.748, 0.86)],  # everything else
]


class LayerHealthBase(LayerBase):
    """The class for handling player's ship health bar.

    Args:
        LayerBase (_type_): _description_
    """

    def __init__(self, renderer: Renderer, replay_data: Optional[ReplayData] = None):
        self._renderer = renderer
        self._replay_data = replay_data if replay_data else self._renderer.replay_data
        self._ships = renderer.resman.load_json("ships.json")
        self._player = self._replay_data.player_info.get(self._replay_data.owner_id)
        self._font = self._renderer.resman.load_font(
            filename="warhelios_bold.ttf", size=16
        )
        self._green = ImageColor.getrgb("#4ce8aaff")
        self._yellow = ImageColor.getrgb("#ffc400ff")
        self._red = ImageColor.getrgb("#fe4d2aff")
        self._color_gray = ImageColor.getrgb("#ffffffc3")
        self._abilities = renderer.resman.load_json("abilities.json")

        self._burn_icon = self.load_image_fallback(
            ["fire.png"], path="status_icons"
        )
        self._flood_icon = self.load_image_fallback(
            ["flooding.png"], path="status_icons"
        )

    def _add_padding(self, bar: Image.Image):
        padded = Image.new(
            "RGBA",
            (bar.width, bar.height + self._renderer.px(4)),
            (0, 0, 0, 0),
        )
        padded.alpha_composite(bar, (0, 0))
        return padded

    def _prepare_bars(self):
        if hasattr(self, "_prepared_bars") or self._player is None:
            return
        info = self._ships.get(self._player.ship_params_id, {})
        ship_index = info.get("index", "")
        target_w, target_h = self._renderer.xy((235, 62))
        target_size = (max(1, target_w), max(1, target_h))

        bg_alive = (
            self.load_image_fallback(
                [f"{ship_index}_h_bg.png"], nearest=False, path="ship_bars"
            )
            if ship_index
            else None
        )
        if bg_alive is not None:
            self._bg_alive = self._add_padding(bg_alive).resize(
                target_size, resample=Image.Resampling.LANCZOS
            )
        else:
            self._bg_alive = Image.new("RGBA", target_size, (32, 46, 64, 180))

        bg_dead = (
            self.load_image_fallback(
                [f"{ship_index}_h_bgdead.png", f"{ship_index}_h_bg.png"],
                nearest=False,
                path="ship_bars",
            )
            if ship_index
            else None
        )
        if bg_dead is not None:
            self._bg_dead = self._add_padding(bg_dead).resize(
                target_size, resample=Image.Resampling.LANCZOS
            )
        else:
            self._bg_dead = self._bg_alive

        fg_bar = (
            self.load_image_fallback(
                [f"{ship_index}_h.png"], nearest=False, path="ship_bars"
            )
            if ship_index
            else None
        )
        if fg_bar is not None:
            fg_bar = self._add_padding(fg_bar).resize(
                target_size, resample=Image.Resampling.LANCZOS
            )
        else:
            fg_bar = Image.new("RGBA", target_size, (255, 255, 255, 255))
        self._fg_bar = fg_bar

        alpha = 75
        fg_arr = np.array(fg_bar)
        mask = fg_arr[:, :, 3] > alpha

        arr_green = fg_arr.copy()
        arr_green[mask] = self._green
        self._hp_bar_green = Image.fromarray(arr_green)

        arr_yellow = fg_arr.copy()
        arr_yellow[mask] = self._yellow
        self._hp_bar_yellow = Image.fromarray(arr_yellow)

        arr_red = fg_arr.copy()
        arr_red[mask] = self._red
        self._hp_bar_red = Image.fromarray(arr_red)

        arr_gray = fg_arr.copy()
        arr_gray[mask] = self._color_gray
        self._regen_bar_gray = Image.fromarray(arr_gray)

        self._prepared_bars = True

    @staticmethod
    def _find_regen_ability(ability: dict, consumables_state: dict):
        """Finds an active Repair Party (RegenCrew) consumable regardless of aid (8 vs 9)."""
        id_to_index = ability.get("id_to_index") or {}
        id_to_subtype = ability.get("id_to_subtype") or {}
        for raw_aid, idx_name in id_to_index.items():
            if "RegenCrew" not in str(idx_name):
                continue
            try:
                aid_int = int(raw_aid)
            except (TypeError, ValueError):
                continue
            regen = consumables_state.get(aid_int)
            if regen is None:
                continue
            subtype = id_to_subtype.get(aid_int, id_to_subtype.get(str(aid_int)))
            return regen, str(idx_name), subtype
        return None

    def draw(self, game_time: int, image: Image.Image):
        """Draws the health bar into the image.

        Args:
            game_time (int): The game time.
            image (Image.Image): The minimap image.
        """
        if self._player is None:
            return
        ships = self._replay_data.events[game_time].evt_vehicle
        ship = ships.get(self._player.ship_id)
        if ship is None:
            return
        ability = self._abilities.get(self._player.ship_params_id, {})
        max_health = max(1, self._player.max_health)
        per = max(0.0, min(1.0, ship.health / max_health))
        info = self._ships.get(self._player.ship_params_id, {})

        self._prepare_bars()
        bg_bar = (self._bg_alive if ship.is_alive else self._bg_dead).copy()
        fg_bar = self._fg_bar

        if per > 0.8:
            bar_color = self._green
            hp_bar_img = self._hp_bar_green
        elif 0.8 >= per > 0.3:
            bar_color = self._yellow
            hp_bar_img = self._hp_bar_yellow
        else:
            bar_color = self._red
            hp_bar_img = self._hp_bar_red

        if ship.is_alive:
            mask_hp_img = Image.new("L", fg_bar.size, 0)
            mask_hp_img_w = mask_hp_img.width * per
            if mask_hp_img_w > 0:
                mask_hp_draw = ImageDraw.Draw(mask_hp_img)
                mask_hp_draw.rectangle(
                    ((0, 0), (mask_hp_img_w, mask_hp_img.height)), fill=255
                )

            regen_match = self._find_regen_ability(
                ability, ship.consumables_state or {}
            )
            if regen_match is not None:
                regen, index, subtype = regen_match
                try:
                    if isinstance(regen, dict):
                        count = regen.get("count", regen.get("quantity", 0))
                    elif isinstance(regen, (tuple, list)):
                        count = regen[1] if len(regen) > 1 else 0
                    else:
                        count = int(regen) if regen else 0
                except Exception:
                    count = 0
                if count and subtype and index:
                    name = f"{index}.{subtype}"
                    ab_cfg = ability.get(name)
                    if isinstance(ab_cfg, dict):
                        wt = ab_cfg.get("workTime", 0)
                        rhs = ab_cfg.get("regenerationHPSpeed", 0)
                        maxHeal = floor(wt) * rhs * self._player.max_health
                        canHeal = (
                            ship.regeneration_health
                            if ship.regeneration_health < maxHeal
                            else maxHeal
                        )

                        per_limit = max(
                            0.0,
                            min(1.0, (canHeal + ship.health) / max_health),
                        )

                        regen_bar_img = self._regen_bar_gray
                        mask_regen_img = Image.new("L", fg_bar.size, 0)
                        mask_regen_img_w = mask_regen_img.width * per_limit
                        if mask_regen_img_w > 0:
                            mask_regen_draw = ImageDraw.Draw(mask_regen_img)
                            mask_regen_draw.rectangle(
                                ((0, 0), (mask_regen_img_w, mask_regen_img.height)),
                                fill=255,
                            )

                        bg_bar.paste(regen_bar_img, mask=mask_regen_img)
            bg_bar.paste(hp_bar_img, mask=mask_hp_img)

        hp_current = "{:,}".format(round(ship.health)).replace(",", " ")
        hp_max = "{:,}".format(round(self._player.max_health)).replace(",", " ")
        hp_max_text = f"/{hp_max}"

        ship_label = info.get("name", "")
        hp_c_w, hp_c_h = self._font.getbbox(hp_current)[2:]
        hp_w, hp_h = self._font.getbbox(hp_max_text)[2:]
        n_w, n_h = self._font.getbbox(ship_label)[2:] if ship_label else (0, 0)

        layout = getattr(self._renderer, "layout", None)
        center_x = (
            layout.health_center_x
            if layout is not None and layout.logs and layout.health_center_x > 0
            else self._renderer.px(CENTER)
        )
        px = center_x - round(bg_bar.width / 2)

        th = Image.new("RGBA", (bg_bar.width, max(1, hp_h, n_h, hp_c_h)))
        th_draw = ImageDraw.Draw(th)

        max_name_w = max(1, th.width - (hp_w + hp_c_w) - self._renderer.px(6))
        if n_w > max_name_w:
            low, high, best = 0, len(ship_label), 0
            while low <= high:
                mid = (low + high) // 2
                cand = f"{ship_label[:mid]}..."
                cw = self._font.getbbox(cand)[2]
                if cw <= max_name_w:
                    best = mid
                    low = mid + 1
                else:
                    high = mid - 1
            ship_label = f"{ship_label[:best]}..."

        if ship_label:
            th_draw.text((0, 0), ship_label, fill="white", font=self._font)
        th_draw.text(
            (th.width - (hp_w + hp_c_w), 0),
            hp_current,
            fill=bar_color,
            font=self._font,
        )
        th_draw.text(
            (th.width - hp_w, 0),
            hp_max_text,
            fill="#cdcdcd",
            font=self._font,
        )

        if (flags := bin(ship.burn_flags)[2:][::-1]) != "0":
            hulls = info.get("hulls") or {}
            burn_nodes, flood_nodes = hulls.get(self._player.hull, (4, 2))
            species = info.get("species", "")
            try:
                active_skills = (
                    self._player.skills.by_species(species) if species else ()
                )
            except AttributeError:
                active_skills = ()
            if FIRE_PREVENTION_ID in active_skills:
                burn_nodes -= 1

            burn_nodes = max(0, min(len(BURN_NODE_POSITIONS) - 1, burn_nodes))
            flood_nodes = max(0, min(len(FLOOD_NODE_POSITIONS) - 1, flood_nodes))

            if self._burn_icon is not None:
                self._draw_nodes(
                    bg_bar,
                    self._burn_icon,
                    flags[0:BURN_NODE_BITS],
                    BURN_NODE_POSITIONS[burn_nodes],
                )
            total_bits = BURN_NODE_BITS + FLOOD_NODE_BITS
            if self._flood_icon is not None:
                self._draw_nodes(
                    bg_bar,
                    self._flood_icon,
                    flags[BURN_NODE_BITS:total_bits],
                    FLOOD_NODE_POSITIONS[flood_nodes],
                )

        image.alpha_composite(th, (px, self._renderer.px(205)))
        image.alpha_composite(bg_bar, (px, self._renderer.px(145)))

    def _draw_nodes(
        self,
        image: Image.Image,
        icon: Image.Image,
        flags: str,
        positions: list,
    ):
        """Draws the status nodes into the health bar.

        Args:
            image (Image.Image): Base image.
            icon (Image.Image): Status icon.
            flags (str): ?
            positions (list): The position of the node.
        """
        for index, bit in enumerate(flags):
            if (
                bit == "1"
                and index < len(positions)
                and positions[index] is not None
            ):
                x_per, y_per = positions[index]
                image.alpha_composite(
                    icon,
                    (
                        round(image.width * x_per - icon.width / 2),
                        round(image.height * y_per - icon.height / 2),
                    ),
                )
