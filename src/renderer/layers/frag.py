from typing import Optional, Union

from PIL import Image, ImageDraw
from renderer import i18n
from renderer.base import LayerBase
from renderer.const import (
    COLORS_NORMAL,
    DEATH_TYPES,
    TIER_ROMAN,
)
from renderer.data import Frag, ReplayData
from renderer.render import Renderer

_MAX_STORED_FRAGS = 64


class LayerFragBase(LayerBase):
    """Handles kill feed logs with unified Anonymizer, 4-lang localization, and fast-forward."""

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
        self._font = self._renderer.resman.load_font_for_lang(
            self._lang, size=12
        )
        self._fort_label = i18n.t("common.fort", self._lang)
        self._frags: list[Frag] = []
        self._ships = self._renderer.resman.load_json("ships.json")
        self._players = self._replay_data.player_info
        self._buildings = self._replay_data.building_info
        self._vehicle_id_to_player = {
            v.ship_id: v for k, v in self._players.items()
        }
        self._vehicle_id_to_building = {
            v.id: v for k, v in self._buildings.items()
        }
        self._allies: set[int] = {
            p.ship_id for p in self._players.values() if p.relation in (-1, 0)
        }
        self._allies.update(
            p.id for p in self._buildings.values() if p.relation in (-1, 0)
        )
        self._generated_lines: dict[tuple, Image.Image] = {}
        self._last_frag_count: int = -1
        self._panel_cache: Optional[Image.Image] = None
        self._panel_pos: Optional[tuple[int, int]] = None
        self._panel_meta: Optional[tuple[tuple[int, int], bool, int]] = None

    def _layout_bounds(
        self, canvas_width: int
    ) -> tuple[int, int, int, int, int]:
        layout = getattr(self._renderer, "layout", None)
        if layout is not None and layout.logs and layout.card_w > 0:
            return (
                layout.frag_min_y,
                layout.frag_bottom_y_with_chat,
                layout.frag_bottom_y_no_chat,
                layout.frag_right_x,
                layout.frag_max_w,
            )
        return (
            self._renderer.px(540),
            self._renderer.px(744),
            self._renderer.px(838),
            canvas_width - self._renderer.px(24),
            max(1, self._renderer.px(516)),
        )

    def advance_state(self, game_time: int, dt: float = 1.0) -> None:
        """Pure-state fast-forward appending frag records with zero PIL allocation."""
        evt = self._replay_data.events.get(game_time)
        if evt is not None and evt.evt_frag:
            self._frags.extend(evt.evt_frag)
            if len(self._frags) > _MAX_STORED_FRAGS:
                self._frags = self._frags[-_MAX_STORED_FRAGS:]

    def _display_player(self, info, is_building: bool) -> tuple[str, str]:
        if is_building:
            return self._fort_label, ""
        anonymizer = getattr(self._renderer, "anonymizer", None)
        if anonymizer is not None:
            return (
                anonymizer.name_for_player(info),
                anonymizer.clan_tag_for_player(info),
            )
        if getattr(self._renderer, "anon", False):
            usernames = getattr(self._renderer, "usernames", {})
            name = usernames.get(info.id, info.name)
            ctag = "#" * len(info.clan_tag) if info.clan_tag else ""
            return name, ctag
        return info.name, info.clan_tag

    def draw(self, game_time: int, image: Image.Image):
        """Draws the frags on the image."""
        evt_flag = self._replay_data.events[game_time].evt_frag
        if evt_flag:
            self._frags.extend(evt_flag)
            if len(self._frags) > _MAX_STORED_FRAGS:
                self._frags = self._frags[-_MAX_STORED_FRAGS:]

        if not self._frags:
            return

        enable_chat = getattr(self._renderer, "enable_chat", True)
        min_y, bottom_chat, bottom_no_chat, right_x, max_w = self._layout_bounds(
            image.width
        )
        cur_count = len(self._frags)
        meta = (image.size, enable_chat, max_w)
        if cur_count == self._last_frag_count and meta == self._panel_meta:
            if self._panel_cache is not None and self._panel_pos is not None:
                image.alpha_composite(self._panel_cache, self._panel_pos)
            return

        panel = Image.new("RGBA", image.size, (0, 0, 0, 0))
        y_pos = bottom_chat if enable_chat else bottom_no_chat

        for frag in reversed(self._frags[-5:]):
            is_fragger_building = False
            is_killed_building = False

            fragger_info = self._vehicle_id_to_player.get(frag.fragger_id)
            if fragger_info is None:
                fragger_info = self._vehicle_id_to_building.get(frag.fragger_id)
                is_fragger_building = fragger_info is not None

            killed_info = self._vehicle_id_to_player.get(frag.killed_id)
            if killed_info is None:
                killed_info = self._vehicle_id_to_building.get(frag.killed_id)
                is_killed_building = killed_info is not None

            if fragger_info is None or killed_info is None:
                continue

            frag_entry = DEATH_TYPES.get(frag.death_type, DEATH_TYPES[0])
            frag_fname = f"{frag_entry['icon']}.png"
            death_icon = self.load_image_fallback(
                [frag_fname, "frags.png"], path="frag_icons"
            )

            fr_name, fr_ctag = self._display_player(
                fragger_info, is_fragger_building
            )
            kd_name, kd_ctag = self._display_player(
                killed_info, is_killed_building
            )

            f_ship = self._ships.get(fragger_info.ship_params_id)
            if f_ship is not None:
                f_name = f_ship.get("name", "")
                f_species = f_ship.get("species", "")
                f_level = f_ship.get("level", 0)
            else:
                f_name, f_species, f_level = "", "", 0

            k_ship = self._ships.get(killed_info.ship_params_id)
            if k_ship is not None:
                k_name = k_ship.get("name", "")
                k_species = k_ship.get("species", "")
                k_level = k_ship.get("level", 0)
            else:
                k_name, k_species, k_level = "", "", 0

            f_tier = (
                TIER_ROMAN[f_level - 1]
                if 1 <= f_level <= len(TIER_ROMAN)
                else ""
            )
            k_tier = (
                TIER_ROMAN[k_level - 1]
                if 1 <= k_level <= len(TIER_ROMAN)
                else ""
            )

            # Evaluate fragger and killed team sides independently so self-sinks
            # and team kills retain accurate faction coloring and icons.
            fr_is_ally = frag.fragger_id in self._allies
            kd_is_ally = frag.killed_id in self._allies
            fr_color = COLORS_NORMAL[0] if fr_is_ally else COLORS_NORMAL[1]
            kd_color = COLORS_NORMAL[0] if kd_is_ally else COLORS_NORMAL[1]
            fr_side, fr_rot = ("ally", -90) if fr_is_ally else ("enemy", 90)
            kd_side, kd_rot = ("ally", -90) if kd_is_ally else ("enemy", 90)

            line: list = []
            line.append(
                (f"[{fr_ctag}]{fr_name}" if fr_ctag else fr_name, fr_color)
            )
            line.append(5)

            if not is_fragger_building:
                f_icon = self.load_image_fallback(
                    [f"{f_species}_{fr_side}.png", f"Cruiser_{fr_side}.png"],
                    rot=fr_rot,
                    path="ship_icons",
                )
                if f_icon is not None:
                    line.append(
                        (f_icon, 4, 1, f"ship:{f_species}:{fr_side}")
                    )
                    line.append(5)
                if f_tier:
                    line.append((f_tier, fr_color))
                    line.append(5)
                if f_name:
                    line.append((f_name, fr_color))
                    line.append(5)

            if death_icon is not None:
                line.append(
                    (
                        death_icon,
                        -3,
                        1,
                        f"death:{frag.death_type}:{frag_fname}",
                    )
                )
            line.append("after")
            line.append(5)

            line.append(
                (f"[{kd_ctag}]{kd_name}" if kd_ctag else kd_name, kd_color)
            )
            line.append(5)

            if not is_killed_building:
                k_icon = self.load_image_fallback(
                    [f"{k_species}_{kd_side}.png", f"Cruiser_{kd_side}.png"],
                    rot=kd_rot,
                    path="ship_icons",
                )
                if k_icon is not None:
                    line.append(
                        (k_icon, 4, 1, f"ship:{k_species}:{kd_side}")
                    )
                    line.append(5)
                if k_tier:
                    line.append((k_tier, kd_color))
                    line.append(5)
                if k_name:
                    line.append((k_name, kd_color))

            built_imgs = list(self.build(line, max_w=max_w))
            needed_h = sum(im.height for im in built_imgs)
            if y_pos - needed_h < min_y:
                break
            for img in built_imgs:
                y_pos -= img.height
                x_pos = right_x - img.width
                panel.alpha_composite(img, (x_pos, y_pos))

        bbox = panel.getbbox()
        self._last_frag_count = cur_count
        self._panel_meta = meta
        if bbox is not None:
            self._panel_cache = panel.crop(bbox)
            self._panel_pos = (bbox[0], bbox[1])
            image.alpha_composite(self._panel_cache, self._panel_pos)
        else:
            self._panel_cache = None
            self._panel_pos = None

    def _hash(self, line):
        """Returns an immutable cache key for the line."""
        hashables = []
        for el in line:
            if isinstance(el, (tuple, list)):
                for sel in el:
                    if isinstance(sel, (str, int)):
                        hashables.append(sel)
            elif isinstance(el, int):
                hashables.append(el)
        return tuple(hashables)

    def _fit_icon(self, icon: Image.Image, scale_factor: int) -> Image.Image:
        line_h = self._renderer.px(19)
        nw = max(1, round(icon.width * scale_factor))
        nh = max(1, round(icon.height * scale_factor))
        max_h = max(1, line_h - self._renderer.px(1))
        if nh > max_h:
            nw = max(1, round(nw * max_h / nh))
            nh = max_h
        if (nw, nh) != icon.size:
            return icon.resize((nw, nh), Image.Resampling.LANCZOS)
        return icon

    def _font_for_text(self, text: str):
        # Use script detection for mixed nicknames/ship names, falling back to UI lang font
        spec = self._renderer.resman.select_font_filename_for_text(text)
        if spec == "warhelios_bold.ttf" and self._lang != "en":
            return self._renderer.resman.load_font_for_lang(
                self._lang, size=12
            )
        return self._renderer.resman.load_font_with_text(text, size=12)

    def build(
        self,
        line: list[Union[int, str, Image.Image]],
        max_w: Optional[int] = None,
    ):
        """Builds the line or loads it from the cache."""
        if max_w is None:
            layout = getattr(self._renderer, "layout", None)
            max_w = (
                layout.frag_max_w
                if layout is not None and layout.logs and layout.frag_max_w > 0
                else max(1, self._renderer.px(516))
            )

        parts: dict[int, list] = {}
        total_width = 0
        idx = 0

        for el in line:
            part = parts.setdefault(idx, [])
            match el:
                case (a, b) if isinstance(a, str) and isinstance(b, str):
                    font = self._font_for_text(a)
                    bbox = font.getbbox(a)
                    str_w = bbox[2] - bbox[0]
                    total_width += str_w
                    part.append(el)
                case (a, b, c, *_) if isinstance(a, Image.Image) and isinstance(
                    b, int
                ) and isinstance(c, int):
                    a_fit = self._fit_icon(a, c)
                    total_width += a_fit.width
                    part.append(el)
                case a if isinstance(a, int):
                    total_width += self._renderer.px(a)
                    part.append(el)
                case "after":
                    idx += 1

        is_long = total_width > max_w

        part_a = parts.get(0, [])
        part_b = parts.get(1, [])

        if not is_long:
            part_a.extend(part_b)
            yield self._part_to_image(part_a, max_w)
        else:
            for part in [part_b, part_a]:
                yield self._part_to_image(part, max_w)
        return

    def _part_to_image(self, part, max_w: int):
        line_key = (max_w, self._hash(part))

        if line_key in self._generated_lines:
            return self._generated_lines[line_key]

        line_h = self._renderer.px(19)
        base = Image.new("RGBA", (max(1, max_w), line_h))
        base_draw = ImageDraw.Draw(base)
        pos_x = 0

        for el in part:
            match el:
                case (a, b) if isinstance(a, str) and isinstance(b, str):
                    font = self._font_for_text(a)
                    bbox = font.getbbox(a)
                    str_w = bbox[2] - bbox[0]
                    str_h = bbox[3] - bbox[1]
                    ty = (line_h - str_h) // 2 - bbox[1]
                    base_draw.text((pos_x - bbox[0], ty), a, b, font)
                    pos_x += str_w
                case (a, b, c, *_) if isinstance(a, Image.Image) and isinstance(
                    b, int
                ) and isinstance(c, int):
                    a_fit = self._fit_icon(a, c)
                    iy = max(0, (line_h - a_fit.height) // 2)
                    if pos_x < base.width:
                        base.alpha_composite(a_fit, (pos_x, iy))
                    pos_x += a_fit.width
                case a if isinstance(a, int):
                    pos_x += self._renderer.px(a)
        crop_w = max(1, min(base.width, pos_x))
        base = base.crop((0, 0, crop_w, line_h))
        self._generated_lines[line_key] = base
        return base
