from collections import OrderedDict
from functools import lru_cache
from math import hypot
from typing import Optional

import numpy as np
from PIL import Image, ImageDraw

from ..data import ReplayData
from renderer.base import LayerBase
from renderer.const import COLORS_NORMAL, RELATION_NORMAL_STR
from renderer.render import Renderer
from renderer.utils import (
    LOGGER,
    draw_health_bar,
    generate_holder,
)

_HOLDER_CACHE_MAX = 512
_CONSUMABLE_CACHE_MAX = 512
_ROTATED_ICON_CACHE_MAX = 2048
_DIMMED_ICON_CACHE_MAX = 512


@lru_cache(maxsize=64)
def _build_depth_ladder(level: int, bar_w: int, bar_h: int) -> Image.Image:
    """Renders a crisp 3-pip vertical submarine depth ladder (no text line)."""
    w = max(3, int(bar_w))
    h = max(9, int(bar_h))
    img = Image.new("RGBA", (w + 2, h + 2), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    # Dark slim housing for high contrast over ocean/grid
    draw.rectangle([(0, 0), (w + 1, h + 1)], fill=(6, 12, 20, 210))
    seg_h = max(2, (h - 2) // 3)
    lit_colors = {
        1: (124, 232, 255, 240),  # periscope
        2: (72, 184, 255, 240),   # operating
        3: (48, 132, 245, 245),   # max depth
    }
    lit_c = lit_colors.get(level, lit_colors[2])
    off_c = (44, 62, 82, 150)
    for idx in range(3):
        y0 = 1 + idx * (seg_h + 1)
        y1 = min(h, y0 + seg_h - 1)
        if y1 < y0:
            continue
        fill_c = lit_c if idx < level else off_c
        draw.rectangle([(1, y0), (w, y1)], fill=fill_c)
    return img


@lru_cache(maxsize=64)
def _build_rage_halo(diameter: int, pulse_idx: int, width: int) -> Image.Image:
    """Renders a subtle pulsing golden outline ring for active Combat Instructions."""
    d = max(10, int(diameter))
    aa = 2
    w = d * aa
    sw = max(2, int(width) * aa)
    alphas = (125, 165, 210, 165)
    alpha = alphas[pulse_idx % len(alphas)]
    base = Image.new("RGBA", (w, w), (0, 0, 0, 0))
    draw = ImageDraw.Draw(base)
    draw.ellipse(
        [(sw, sw), (w - 1 - sw, w - 1 - sw)],
        outline=(255, 212, 76, alpha),
        width=sw,
    )
    outer_a = max(25, alpha // 3)
    draw.ellipse(
        [(1, 1), (w - 2, w - 2)],
        outline=(255, 228, 120, outer_a),
        width=max(1, sw // 2),
    )
    return base.resize((d, d), resample=Image.Resampling.LANCZOS)


MIN_VIEW_DISTANCES = {
    1: 15000,
    2: 15000,
    3: 17000,
    4: 20000,
    5: 23000,
    6: 26000,
    7: 27000,
    8: 30000,
    9: 33000,
    10: 35000,
    11: 35000,
}


UNKNOWN_CONSUMABLE_INDEX_BY_ID: dict[int, str] = {
    # 15.0..15.10 的 abilities.json 使用了偏移前的旧 ConsumableIDsMap,
    # 实际回放事件中 ID>=30 整体 +1, 以及支援战列舰专属消耗品 60/61/62.
    # 当旧版 abilities.json 查不到对应 id_to_index 时按全局 typeId 回退.
    31: "PCY080_AirstrikeCountermeasures",
    36: "PCY045_Hydrophone",
    37: "PCY046_FastDeepRudders",
    38: "PCY047_SubmarineEnergyFreeze",
    42: "PCY048_SubmarineLocator",
    60: "PCY084_SupportHealConsumableReload",
    61: "PCY082_SupportMG",
    62: "PCY083_SupportAux",
}

# 已知类型但游戏未提供图标的 typeId:
# 渲染时跳过且不告警 (避免对行动模式临时消耗品刷警告).
KNOWN_NO_ICON_CONSUMABLE_IDS: set[int] = set()


class LayerShipBase(LayerBase):
    """A class that handles/draws ships to the minimap.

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
        self._holders = generate_holder(
            self._replay_data.player_info, renderer.resman, color
        )
        self._abilities = renderer.resman.load_json("abilities.json")
        self._ships = renderer.resman.load_json("ships.json")
        self._consumable_cache: OrderedDict[tuple, Optional[Image.Image]] = OrderedDict()
        self._unknown_consumables: set[tuple[int, int]] = set()
        self._missing_consumable_icons: set[str] = set()
        self._holder_cache: OrderedDict[
            tuple, tuple[Optional[Image.Image], int, int]
        ] = OrderedDict()
        self._owner = self._replay_data.player_info.get(
            self._replay_data.owner_id
        )
        self._owner_view_range = self._get_max_dist()
        self._deads: set[int] = set()
        self._pending_dead: dict[int, tuple] = {}
        self._rotated_icon_cache: OrderedDict[
            tuple[str, float], Optional[Image.Image]
        ] = OrderedDict()
        self._dimmed_icon_cache: OrderedDict[
            tuple[str, float, int], Optional[Image.Image]
        ] = OrderedDict()
        self._image_dead = Image.new(
            renderer.minimap_fg.mode, renderer.minimap_fg.size
        )
        # Bounding box of the dead-ship overlay. Compositing the full overlay
        # on every frame after the first death is a major render cost, so the
        # cached box lets us composite only the region that actually contains
        # sprites while keeping the exact same pixels.
        self._dead_bbox: Optional[tuple[int, int, int, int]] = None
        self._rage_tick: int = 0

    @staticmethod
    def _mapping_get(mapping: dict, aid: int):
        return mapping.get(aid, mapping.get(str(aid)))

    def _get_consumable_index(self, params_id: int, aid: int):
        abilities = self._abilities.get(params_id, {})
        id_to_index = abilities.get("id_to_index", {})
        clan = self._abilities.get("clan", {})

        index = self._mapping_get(id_to_index, aid)
        if index is not None:
            return index

        if known_unknown := UNKNOWN_CONSUMABLE_INDEX_BY_ID.get(aid):
            return known_unknown

        # Some replays report transient / internal consumable ids not present in
        # abilities.json (e.g. submarine aid=42). In that case, try to map to a
        # known consumable icon from the same ship by adjacent id.
        if aid == 42:
            for fallback_aid in (41, 37, 36, 35):
                fallback = self._mapping_get(id_to_index, fallback_aid)
                if fallback is not None:
                    return fallback

        return self._mapping_get(clan, aid)

    def _get_max_dist(self):
        if self._owner is None:
            return -1
        ship = self._ships.get(self._owner.ship_params_id)
        if not ship or ship.get("species") in ("AirCarrier", "Submarine"):
            return -1

        ship_components = self._owner.ship_components or {}
        artillery_comp = ship_components.get("artillery", "")
        fire_control_comp = ship_components.get("fireControl", "")
        ship_comp = ship.get("components", {})
        max_dist = ship_comp.get(artillery_comp, {}).get("maxDist", 999999)
        max_dist_coef = ship_comp.get(fire_control_comp, {}).get(
            "maxDistCoef", 1
        )

        max_dist = max_dist * max_dist_coef
        modernizations = self._renderer.resman.load_json("modernizations.json")
        mb_mods = modernizations.get("mb_range_modifiers", ())
        all_mods = modernizations.get("modernizations", {})

        if mods := set(self._owner.modernization).intersection(mb_mods):
            for mod_id in mods:
                mod_coef = (
                    all_mods.get(mod_id, {})
                    .get("modifiers", {})
                    .get("GMMaxDist")
                )
                if mod_coef:
                    max_dist *= mod_coef
        return max_dist

    @staticmethod
    def _composite_clipped(
        target: Image.Image, sprite: Image.Image, dx: int, dy: int
    ) -> None:
        src_x = max(0, -dx)
        src_y = max(0, -dy)
        dst_x = max(0, dx)
        dst_y = max(0, dy)
        vis_w = min(sprite.width - src_x, target.width - dst_x)
        vis_h = min(sprite.height - src_y, target.height - dst_y)
        if vis_w <= 0 or vis_h <= 0:
            return
        target.alpha_composite(
            sprite,
            dest=(dst_x, dst_y),
            source=(src_x, src_y, src_x + vis_w, src_y + vis_h),
        )

    def _stamp_dead_vehicle(self, vehicle, player, ship) -> None:
        if self._color:
            relation = 0 if self._color == "green" else 1
        else:
            relation = player.relation

        icon_name = self._ship_icon_name(
            False,
            vehicle.is_visible,
            ship.get("species", "Cruiser"),
            relation,
            False,
            vehicle.visibility_flag,
            self._renderer.dual_mode,
        )
        angle = round(-vehicle.yaw * 2) / 2
        icon = self._get_rotated_ship_icon(icon_name, angle)
        if icon is None:
            return
        x, y = self._renderer.get_scaled((vehicle.x, vehicle.y))
        dest_x = x - round(icon.width / 2)
        dest_y = y - round(icon.height / 2)
        self._composite_clipped(self._image_dead, icon, dest_x, dest_y)
        self._expand_dead_bbox(dest_x, dest_y, icon.size)

    def advance_state(self, game_time: int, dt: float = 1.0) -> None:
        """Pure-state fast-forward recording dead ships without PIL image work."""
        evt = self._replay_data.events.get(game_time)
        if evt is None or not evt.evt_vehicle:
            return
        player_info = self._replay_data.player_info
        for vehicle in evt.evt_vehicle.values():
            if vehicle.is_alive or vehicle.vehicle_id in self._deads:
                continue
            if self._renderer.dual_mode and vehicle.relation == 1:
                continue
            player = player_info.get(vehicle.player_id)
            if player is None:
                continue
            ship = self._ships.get(player.ship_params_id)
            if ship is None:
                continue
            self._deads.add(vehicle.vehicle_id)
            self._pending_dead[vehicle.vehicle_id] = (vehicle, player, ship)

    def flush_dead_overlay(self) -> None:
        """Draws all dead ships queued during fast-forward onto ``_image_dead`` once."""
        if not self._pending_dead:
            return
        for vehicle, player, ship in self._pending_dead.values():
            self._stamp_dead_vehicle(vehicle, player, ship)
        self._pending_dead.clear()

    def draw_dead(self, game_time: int, image: Image.Image) -> None:
        """Records newly sunk ships and composites the cached dead-ship overlay.

        Called at 1 Hz in ``draw_interval_base`` during native 60 FPS rendering, or
        inline from ``draw(..., draw_dead=True)`` in non-native / dual modes.
        """
        if self._pending_dead:
            self.flush_dead_overlay()

        player_info = self._replay_data.player_info
        evt_vehicles = self._replay_data.events[game_time].evt_vehicle

        for vehicle in evt_vehicles.values():
            if vehicle.is_alive or vehicle.vehicle_id in self._deads:
                continue
            if self._renderer.dual_mode and vehicle.relation == 1:
                continue

            player = player_info.get(vehicle.player_id)
            if player is None:
                continue
            ship = self._ships.get(player.ship_params_id)
            if ship is None:
                continue

            self._deads.add(vehicle.vehicle_id)
            self._stamp_dead_vehicle(vehicle, player, ship)

        if self._dead_bbox is not None:
            image.alpha_composite(
                self._image_dead,
                dest=self._dead_bbox[:2],
                source=self._dead_bbox,
            )

    def _get_dimmed_ship_icon(
        self, icon_name: str, angle: float, depth_tier: int
    ) -> Optional[Image.Image]:
        key = (icon_name, angle, depth_tier)
        if key in self._dimmed_icon_cache:
            self._dimmed_icon_cache.move_to_end(key)
            return self._dimmed_icon_cache[key]
        base = self._get_rotated_ship_icon(icon_name, angle)
        if base is None:
            self._dimmed_icon_cache[key] = None
            return None
        scale = 0.70 if depth_tier <= 1 else 0.54
        arr = np.array(base, copy=True)
        arr[:, :, 3] = (arr[:, :, 3].astype(np.float32) * scale).astype(np.uint8)
        dimmed = Image.fromarray(arr)
        self._dimmed_icon_cache[key] = dimmed
        if len(self._dimmed_icon_cache) > _DIMMED_ICON_CACHE_MAX:
            self._dimmed_icon_cache.popitem(last=False)
        return dimmed

    def draw(
        self,
        game_time: int,
        image: Image.Image,
        *,
        draw_dead: bool = True,
    ):
        """Draws the ship icons to the minimap image.

        Args:
            game_time (int): The game time.
            image (Image.Image): The minimap image.
            draw_dead (bool): When False, assumes ``draw_dead()`` was already
                composited into the interval base layer.
        """
        if draw_dead:
            self.draw_dead(game_time, image)

        player_info = self._replay_data.player_info
        events = self._replay_data.events
        evt_vehicles = events[game_time].evt_vehicle
        owner_vehicle = (
            evt_vehicles.get(self._owner.ship_id)
            if self._owner is not None
            else None
        )

        base_owner_view_range = self._owner_view_range
        if owner_vehicle is not None and self._owner is not None:
            if acs := self._renderer.conman.active_consumables.get(
                owner_vehicle.vehicle_id, None
            ):
                if 1 in acs:
                    owner_abilities = self._abilities.get(
                        self._owner.ship_params_id, {}
                    )
                    index = self._mapping_get(
                        owner_abilities.get("id_to_index", {}), 1
                    )
                    subtype = self._mapping_get(
                        owner_abilities.get("id_to_subtype", {}), 1
                    )
                    if index is not None and subtype is not None:
                        coeff = owner_abilities.get(
                            f"{index}.{subtype}", {}
                        ).get("artilleryDistCoeff")
                        if coeff:
                            base_owner_view_range *= coeff

        owner_ship = (
            self._ships.get(self._owner.ship_params_id, {})
            if self._owner is not None
            else {}
        )
        owner_min_view = MIN_VIEW_DISTANCES.get(
            owner_ship.get("level", 10), 35000
        )
        owner_view_range = max(
            base_owner_view_range * 1.25, owner_min_view
        )

        placed_rects: list[tuple[int, int, int, int]] = []
        overlap_step = max(6, self._renderer.px(12))
        hide_labels = bool(getattr(self._renderer, "hide_labels", False))
        self._rage_tick = (self._rage_tick + 1) % 24
        pulse_idx = (self._rage_tick // 6) % 4

        for vehicle in sorted(evt_vehicles.values()):
            if self._renderer.dual_mode and vehicle.relation == 1:
                continue

            if not vehicle.is_alive or vehicle.vehicle_id in self._deads:
                continue

            player = player_info.get(vehicle.player_id)
            if player is None:
                continue
            ship = self._ships.get(player.ship_params_id)
            if ship is None:
                continue

            is_in_view_range = False

            if (
                vehicle.is_visible
                and owner_vehicle is not None
                and vehicle != owner_vehicle
            ):
                distance_bw = hypot(
                    vehicle.x - owner_vehicle.x, vehicle.y - owner_vehicle.y
                )
                distance_m = distance_bw * 30
                is_in_view_range = owner_view_range >= distance_m
            elif vehicle.is_visible and (
                owner_vehicle is None or vehicle == owner_vehicle
            ):
                is_in_view_range = True

            if self._color:
                relation = 0 if self._color == "green" else 1
                color = COLORS_NORMAL[0 if self._color == "green" else 1]
            else:
                relation = player.relation
                color = (
                    COLORS_NORMAL[0]
                    if vehicle.relation == -1
                    else COLORS_NORMAL.get(vehicle.relation, COLORS_NORMAL[1])
                )

            icon_name = self._ship_icon_name(
                vehicle.is_alive,
                vehicle.is_visible,
                ship.get("species", "Cruiser"),
                relation,
                is_in_view_range,
                vehicle.visibility_flag,
                self._renderer.dual_mode,
            )
            angle = round(-vehicle.yaw * 2) / 2
            buoyancy = int(getattr(vehicle, "buoyancy_state", 0) or 0)
            depth_tier = 0
            if buoyancy > 0:
                depth_tier = 1 if buoyancy == 1 else (2 if buoyancy <= 3 else 3)
            if depth_tier > 0 and vehicle.is_visible:
                icon = self._get_dimmed_ship_icon(icon_name, angle, depth_tier)
            else:
                icon = self._get_rotated_ship_icon(icon_name, angle)
            if icon is None:
                continue
            x, y = self._renderer.get_scaled((vehicle.x, vehicle.y))

            if not self._renderer.dual_mode:
                if (
                    not vehicle.is_visible
                    or relation == 1
                    and not vehicle.visibility_flag
                    and is_in_view_range
                ):
                    self._composite_clipped(
                        image,
                        icon,
                        x - round(icon.width / 2),
                        y - round(icon.height / 2),
                    )
                    continue

            if vehicle.is_visible and not hide_labels:
                edge_distance = self._renderer.px(34)
                near_top = y <= edge_distance
                c_y_pos = (
                    self._renderer.px(94)
                    if near_top
                    else self._renderer.px(20)
                )

                cropped_holder, ox, oy = self._get_ship_holder(
                    vehicle,
                    player,
                    color,
                    is_in_view_range,
                    0,
                    c_y_pos,
                )
                if cropped_holder is not None:
                    cw, ch = cropped_holder.size
                    margin = max(2, self._renderer.px(2))
                    raw_dx = max(
                        margin,
                        min(max(margin, image.width - cw - margin), x + ox),
                    )
                    raw_dy = y + oy
                    if raw_dy + ch > image.height - margin:
                        raw_dy = (
                            y
                            - round(icon.height / 2)
                            - ch
                            - max(2, self._renderer.px(3))
                        )
                    dest_x, dest_y = self._resolve_label_position(
                        raw_dx,
                        raw_dy,
                        cw,
                        ch,
                        image.width,
                        image.height,
                        placed_rects,
                        overlap_step,
                    )
                    placed_rects.append(
                        (dest_x, dest_y, dest_x + cw, dest_y + ch)
                    )
                    image.alpha_composite(
                        cropped_holder,
                        dest=(dest_x, dest_y),
                    )

            # Golden pulsing outline for active Combat Instructions (rage mode)
            if vehicle.is_visible and getattr(vehicle, "is_rage_mode", False):
                halo_d = max(icon.width, icon.height) + max(6, self._renderer.px(8))
                halo = _build_rage_halo(
                    halo_d,
                    pulse_idx,
                    max(1, self._renderer.px(1.5)),
                )
                self._composite_clipped(
                    image,
                    halo,
                    x - halo.width // 2,
                    y - halo.height // 2,
                )

            self._composite_clipped(
                image,
                icon,
                x - round(icon.width / 2),
                y - round(icon.height / 2),
            )

            # 3px side depth ladder bar for submerged submarines (no extra text line)
            if depth_tier > 0 and vehicle.is_visible:
                bar_w = max(3, self._renderer.px(3))
                bar_h = max(9, self._renderer.px(11))
                ladder = _build_depth_ladder(depth_tier, bar_w, bar_h)
                lx = x + round(icon.width / 2) + max(1, self._renderer.px(2))
                ly = y - ladder.height // 2
                self._composite_clipped(image, ladder, lx, ly)

    def _expand_dead_bbox(self, x: int, y: int, size: tuple[int, int]) -> None:
        """Expands the cached dead-overlay bounding box with a sprite rect."""
        left = max(0, x)
        top = max(0, y)
        right = min(self._image_dead.width, x + size[0])
        bottom = min(self._image_dead.height, y + size[1])
        if right <= left or bottom <= top:
            return
        if self._dead_bbox is None:
            self._dead_bbox = (left, top, right, bottom)
            return
        bl, bt, br, bb = self._dead_bbox
        self._dead_bbox = (
            min(bl, left),
            min(bt, top),
            max(br, right),
            max(bb, bottom),
        )

    @staticmethod
    def _resolve_label_position(
        dest_x: int,
        dest_y: int,
        cw: int,
        ch: int,
        canvas_w: int,
        canvas_h: int,
        placed_rects: list[tuple[int, int, int, int]],
        step: int,
    ) -> tuple[int, int]:
        """Nudges overlapping ship holders vertically inside canvas bounds."""
        cx = max(0, min(max(0, canvas_w - cw), dest_x))
        base_cy = max(0, min(max(0, canvas_h - ch), dest_y))
        if not placed_rects or step <= 0:
            return cx, base_cy

        shifts = (0, -step, step, -2 * step, 2 * step)
        min_threshold = 0.12 * cw * ch
        best_pos = (cx, base_cy)
        best_area = float("inf")

        for dy in shifts:
            cy = max(0, min(max(0, canvas_h - ch), dest_y + dy))
            area = 0
            for px0, py0, px1, py1 in placed_rects:
                ix0 = max(cx, px0)
                iy0 = max(cy, py0)
                ix1 = min(cx + cw, px1)
                iy1 = min(cy + ch, py1)
                if ix1 > ix0 and iy1 > iy0:
                    area += (ix1 - ix0) * (iy1 - iy0)
            if area <= min_threshold:
                return cx, cy
            if area < best_area:
                best_area = area
                best_pos = (cx, cy)

        return best_pos

    def _get_ship_holder(
        self,
        vehicle,
        player,
        color,
        is_in_view_range: bool,
        angle: int,
        c_y_pos: int,
    ) -> tuple[Optional[Image.Image], int, int]:
        acs = self._renderer.conman.active_consumables.get(vehicle.vehicle_id)
        ac_key = tuple(sorted(acs.keys())) if acs else ()
        hp_key = (
            round(vehicle.health / player.max_health, 2)
            if is_in_view_range and player.max_health > 0
            else None
        )
        regen_raw = getattr(vehicle, "regeneration_health", 0.0)
        regen_key = (
            round((vehicle.health + regen_raw) / player.max_health, 2)
            if is_in_view_range and regen_raw > 0 and player.max_health > 0
            else 0.0
        )
        vis_key = (
            vehicle.visibility_flag > 0
            and vehicle.relation in [-1, 0]
        )
        cache_key = (
            vehicle.player_id,
            hp_key,
            regen_key,
            ac_key,
            angle,
            c_y_pos,
            vis_key,
            color,
        )

        cached = self._holder_cache.get(cache_key)
        if cached is not None:
            self._holder_cache.move_to_end(cache_key)
            return cached

        base_holder = self._holders.get(vehicle.player_id)
        if base_holder is None:
            return (None, 0, 0)
        holder = base_holder.copy()

        if vis_key:
            vx = max(0, round(holder.width / 2 - self._renderer.px(35)))
            vy = self._renderer.px(65)
            marker_size = max(1, self._renderer.px(5))
            draw = ImageDraw.Draw(holder)
            draw.rectangle(
                ((vx, vy), (vx + marker_size, vy + marker_size)),
                fill="orange",
            )

        if is_in_view_range and hp_key is not None:
            draw_health_bar(
                holder,
                color=color,
                hp_per=hp_key,
                regen_per=regen_key,
            )

        orig_w, orig_h = holder.size
        icon_size = max(1, self._renderer.px(20))
        need_w = (
            max(holder.width, len(ac_key) * icon_size + max(2, self._renderer.px(2)))
            if ac_key
            else holder.width
        )
        need_h = (
            max(holder.height, c_y_pos + icon_size + max(2, self._renderer.px(2)))
            if ac_key
            else holder.height
        )
        pad_x = (need_w - holder.width) // 2
        if need_w > holder.width or need_h > holder.height:
            expanded = Image.new("RGBA", (need_w, need_h))
            expanded.paste(holder, (pad_x, 0))
            holder = expanded

        self._ship_consumable(
            holder,
            vehicle.vehicle_id,
            player.ship_params_id,
            c_y_pos,
        )

        if holder and angle:
            holder = holder.rotate(
                angle, Image.Resampling.BICUBIC, expand=True
            )
            center_x = round(holder.width / 2)
            center_y = round(holder.height / 2)
        else:
            center_x = round(orig_w / 2) + pad_x
            center_y = round(orig_h / 2)

        bbox = holder.getbbox()
        if bbox is None:
            res = (None, 0, 0)
        else:
            cropped = holder.crop(bbox)
            res = (
                cropped,
                bbox[0] - center_x,
                bbox[1] - center_y,
            )

        self._holder_cache[cache_key] = res
        if len(self._holder_cache) > _HOLDER_CACHE_MAX:
            self._holder_cache.popitem(last=False)
        return res

    def _ship_consumable(
        self, image: Image.Image, vehicle_id: int, params_id: int, y=None
    ):
        """Draws the currently in used consumable(s) to the ship's icon holder.

        Args:
            image (Image.Image): The icon holder.
            vehicle_id (int): The vehicle id.
            params_id (int): The vehicle's game params id.
        """
        y = self._renderer.px(20) if y is None else y
        if ac := self._renderer.conman.active_consumables.get(vehicle_id, None):
            cache_key = (params_id, tuple(sorted(ac.keys())))

            if cache_key in self._consumable_cache:
                c_image = self._consumable_cache[cache_key]
                self._consumable_cache.move_to_end(cache_key)
                if c_image is not None:
                    self._composite_centered_row(image, c_image, y)
            else:
                icon_size = max(1, self._renderer.px(20))
                c_icons_holder = Image.new(
                    "RGBA", (icon_size * len(ac), icon_size)
                )
                x_pos = 0

                for aid in sorted(ac.keys()):
                    index = self._get_consumable_index(params_id, aid)
                    if index is None:
                        # 已知类型但游戏未提供图标 (如行动模式临时消耗品),
                        # 静默跳过, 不视为未知能力.
                        if aid in KNOWN_NO_ICON_CONSUMABLE_IDS:
                            continue
                        unknown = (params_id, aid)
                        if unknown not in self._unknown_consumables:
                            LOGGER.warning(
                                "Unknown consumable ability id=%s for params_id=%s. Skipping icon.",
                                aid,
                                params_id,
                            )
                            self._unknown_consumables.add(unknown)
                        continue

                    filename = f"consumable_{index}.png"
                    try:
                        c_image = self._renderer.resman.load_image(
                            filename,
                            path="consumables",
                            size=(icon_size, icon_size),
                        )
                    except (FileNotFoundError, ModuleNotFoundError):
                        if filename not in self._missing_consumable_icons:
                            LOGGER.warning(
                                "Missing consumable icon '%s' for aid=%s (params_id=%s).",
                                filename,
                                aid,
                                params_id,
                            )
                            self._missing_consumable_icons.add(filename)
                        continue

                    c_icons_holder.alpha_composite(c_image, (x_pos, 0))
                    x_pos += icon_size

                if x_pos > 0:
                    c_icons_holder = c_icons_holder.crop(
                        (0, 0, x_pos, icon_size)
                    )
                    self._consumable_cache[cache_key] = c_icons_holder
                    self._composite_centered_row(image, c_icons_holder, y)
                else:
                    self._consumable_cache[cache_key] = None
                if len(self._consumable_cache) > _CONSUMABLE_CACHE_MAX:
                    self._consumable_cache.popitem(last=False)

    @staticmethod
    def _composite_centered_row(
        target: Image.Image, row: Image.Image, y: int
    ) -> None:
        if y >= target.height or y + row.height <= 0:
            return
        x = int(target.width / 2 - row.width / 2)
        src_x = max(0, -x)
        src_y = max(0, -y)
        dst_x = max(0, x)
        dst_y = max(0, y)
        if dst_x >= target.width or src_x >= row.width:
            return
        target.alpha_composite(row, dest=(dst_x, dst_y), source=(src_x, src_y))

    @staticmethod
    @lru_cache(maxsize=256)
    def _ship_icon_name(
        is_alive: bool,
        is_visible: bool,
        species: str,
        relation: int,
        is_in_view_range: bool,
        visibility_flag: int,
        dual_mode: bool = False,
    ) -> str:
        relation_str = RELATION_NORMAL_STR.get(relation, "enemy")
        filename_parts: list[str] = []
        state = (is_alive, is_visible, is_in_view_range)

        if relation == -1:
            if is_alive:
                filename_parts.append("alive")
            else:
                filename_parts.append("dead")
        else:
            filename_parts.append(species)

            if not state[0]:
                filename_parts.append("dead")
            elif dual_mode:
                filename_parts.append(relation_str)
            elif state == (True, True, False):
                filename_parts.append(relation_str)
                filename_parts.append("outside")
            elif (state[0], state[1]) == (True, False) or (
                relation == 1 and is_alive and not visibility_flag
            ):
                filename_parts.append("hidden")
            else:
                filename_parts.append(relation_str)

        filename = "_".join(filename_parts)
        return f"{filename}.png"

    def _get_rotated_ship_icon(
        self, icon_name: str, angle: float
    ) -> Optional[Image.Image]:
        key = (icon_name, angle)
        if key in self._rotated_icon_cache:
            self._rotated_icon_cache.move_to_end(key)
            return self._rotated_icon_cache[key]

        icon = self.load_image_fallback(
            [icon_name, "Cruiser_enemy.png", "Cruiser_ally.png"],
            path="ship_icons",
        )
        rotated = (
            icon.rotate(angle, Image.Resampling.BICUBIC, expand=True)
            if icon is not None
            else None
        )
        self._rotated_icon_cache[key] = rotated
        if len(self._rotated_icon_cache) > _ROTATED_ICON_CACHE_MAX:
            self._rotated_icon_cache.popitem(last=False)
        return rotated

    def _ship_icon(
        self,
        is_alive: bool,
        is_visible: bool,
        species: str,
        relation: int,
        is_in_view_range: bool,
        visibility_flag: int,
    ) -> Optional[Image.Image]:
        """Returns an image associated with ship's state."""
        filename = self._ship_icon_name(
            is_alive,
            is_visible,
            species,
            relation,
            is_in_view_range,
            visibility_flag,
            self._renderer.dual_mode,
        )
        return self.load_image_fallback(
            [filename, "Cruiser_enemy.png", "Cruiser_ally.png"],
            path="ship_icons",
        )
