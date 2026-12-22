from dataclasses import dataclass
from functools import lru_cache
from typing import Optional

from PIL import Image, ImageColor, ImageDraw
from renderer.base import LayerBase
from renderer.const import COLORS_NORMAL
from renderer.data import ReplayData
from renderer.render import Renderer

SUBMARINE_LOCATOR_COLOR = "#7cd8ff"
HYDROPHONE_COLOR = "#6ae8ff"
HYDROPHONE_PULSE_DURATION_SEC = 2.5

_HYDROPHONE_TIER_RADIUS_BW: dict[int, float] = {
    6: 200.0,   # 6.0 km
    7: 233.33,  # 7.0 km
    8: 233.33,  # 7.0 km
    9: 266.67,  # 8.0 km
    10: 300.0,  # 9.0 km
    11: 300.0,  # 9.0 km
}


@dataclass(slots=True)
class _HydroPulse:
    ship_id: int
    x_bw: float
    y_bw: float
    max_radius_bw: float
    rgb: tuple[int, int, int]
    elapsed: float = 0.0
    duration: float = HYDROPHONE_PULSE_DURATION_SEC


@lru_cache(maxsize=256)
def _draw_arc_aa(
    size: tuple[int, int],
    color: str = "red",
    aa_level: int = 2,
    width: int = 2,
    dash: int = 60,
) -> Image.Image:
    w, h = size[0] * aa_level, size[1] * aa_level
    scaled_w = max(1, width * aa_level)
    base = Image.new("RGBA", (w, h))
    draw = ImageDraw.Draw(base)

    d = 360.0 / max(1, dash) / 2.0
    s = 0.0
    for _ in range(max(1, dash)):
        draw.arc(
            [(0, 0), (w - 1, h - 1)],
            fill=color,
            start=s,
            end=s + d,
            width=scaled_w,
        )
        s += d * 2.0
    return base.resize(size, resample=Image.Resampling.LANCZOS)


@lru_cache(maxsize=256)
def _draw_ellipse_aa(
    size: tuple[int, int],
    color: str = "red",
    aa_level: int = 2,
    width: int = 2,
) -> Image.Image:
    w, h = size[0] * aa_level, size[1] * aa_level
    scaled_w = max(1, width * aa_level)
    base = Image.new("RGBA", (w, h))
    draw = ImageDraw.Draw(base)
    draw.ellipse([(0, 0), (w - 1, h - 1)], outline=color, width=scaled_w)
    return base.resize(size, resample=Image.Resampling.LANCZOS)


@lru_cache(maxsize=256)
def _draw_pulse_ring_aa(
    diameter: int,
    rgba: tuple[int, int, int, int],
    width: int = 2,
    aa_level: int = 2,
) -> Image.Image:
    d = max(4, int(diameter))
    w = d * aa_level
    scaled_w = max(1, width * aa_level)
    base = Image.new("RGBA", (w, w), (0, 0, 0, 0))
    draw = ImageDraw.Draw(base)
    # Soft outer pulse rim + subtle inner echo ring
    draw.ellipse([(0, 0), (w - 1, w - 1)], outline=rgba, width=scaled_w)
    inner_alpha = max(0, rgba[3] // 3)
    gap = max(3, scaled_w * 2)
    if inner_alpha > 4 and w > gap * 2 + 4:
        draw.ellipse(
            [(gap, gap), (w - 1 - gap, w - 1 - gap)],
            outline=(rgba[0], rgba[1], rgba[2], inner_alpha),
            width=max(1, scaled_w // 2),
        )
    return base.resize((d, d), resample=Image.Resampling.LANCZOS)


@lru_cache(maxsize=256)
def _draw_sub_locator_aa(
    size: tuple[int, int],
    color: str = SUBMARINE_LOCATOR_COLOR,
    aa_level: int = 2,
    width: int = 1,
    dash: int = 28,
    gap: int = 4,
) -> Image.Image:
    """Draws concentric double thin dashed rings for Submarine Surveillance."""
    w, h = size[0] * aa_level, size[1] * aa_level
    scaled_w = max(1, width * aa_level)
    scaled_gap = max(2, gap * aa_level)
    base = Image.new("RGBA", (w, h))
    draw = ImageDraw.Draw(base)

    dash_count = max(8, dash)
    d = 360.0 / dash_count / 2.0
    s = 0.0
    for _ in range(dash_count):
        draw.arc(
            [(0, 0), (w - 1, h - 1)],
            fill=color,
            start=s,
            end=s + d,
            width=scaled_w,
        )
        s += d * 2.0

    if w > scaled_gap * 2 + scaled_w * 2 + 2 and h > scaled_gap * 2 + scaled_w * 2 + 2:
        inner_box = [
            (scaled_gap, scaled_gap),
            (w - 1 - scaled_gap, h - 1 - scaled_gap),
        ]
        s_in = d * 0.5
        for _ in range(dash_count):
            draw.arc(
                inner_box,
                fill=color,
                start=s_in,
                end=s_in + d,
                width=scaled_w,
            )
            s_in += d * 2.0

    return base.resize(size, resample=Image.Resampling.LANCZOS)


class LayerMarkersBase(LayerBase):
    """Draws active detection consumable rings (Radar, Hydro, Sub Surveillance, Hydrophone)."""

    _draw_arc_aa = staticmethod(_draw_arc_aa)
    _draw_ellipse_aa = staticmethod(_draw_ellipse_aa)
    _draw_sub_locator_aa = staticmethod(_draw_sub_locator_aa)

    def __init__(
        self,
        renderer: Renderer,
        replay_data: Optional[ReplayData] = None,
        color: Optional[str] = None,
    ):
        self._renderer = renderer
        self._replay_data = replay_data if replay_data else self._renderer.replay_data
        self._color = color
        self._abilities = renderer.resman.load_json("abilities.json")
        self._ships = renderer.resman.load_json("ships.json")
        self._hydro_pulses: list[_HydroPulse] = []
        self._seen_hydro_active: set[tuple[int, int]] = set()
        self._hydro_rgb = ImageColor.getrgb(HYDROPHONE_COLOR)[:3]

    @staticmethod
    def _resolve_ability_entry(
        abilities: dict, aid: int
    ) -> tuple[Optional[str], Optional[dict]]:
        id_to_index = abilities.get("id_to_index") or {}
        id_to_subtype = abilities.get("id_to_subtype") or {}
        idx_val = id_to_index.get(aid, id_to_index.get(str(aid)))
        sub_val = id_to_subtype.get(aid, id_to_subtype.get(str(aid)))

        # 15.0..15.10 replays shift consumable IDs >= 30 by +1 relative to older abilities.json
        if (idx_val is None or sub_val is None) and isinstance(aid, int) and aid >= 30:
            prev_aid = aid - 1
            cand_idx = id_to_index.get(prev_aid, id_to_index.get(str(prev_aid)))
            cand_sub = id_to_subtype.get(prev_aid, id_to_subtype.get(str(prev_aid)))
            if cand_idx is not None and (
                "SubmarineLocator" in str(cand_idx) or "Hydrophone" in str(cand_idx)
            ):
                idx_val, sub_val = cand_idx, cand_sub

        if idx_val is None or sub_val is None:
            return None, None
        idx_str = str(idx_val)
        ab_entry = abilities.get(f"{idx_str}.{sub_val}")
        if not isinstance(ab_entry, dict):
            return idx_str, None
        return idx_str, ab_entry

    @staticmethod
    def _classify_marker(idx_name: str) -> Optional[str]:
        if "SubmarineLocator" in idx_name:
            return "sub_locator"
        if "Hydrophone" in idx_name:
            return "hydrophone"
        if "Sonar" in idx_name:
            return "sonar"
        if "RLSSearch" in idx_name or "Radar" in idx_name:
            return "radar"
        return None

    def _hydrophone_radius_bw(
        self, ab_entry: Optional[dict], ship_params_id: int
    ) -> float:
        if isinstance(ab_entry, dict):
            raw = ab_entry.get("hydrophoneWaveRadius")
            if isinstance(raw, (int, float)) and raw > 0:
                val = float(raw)
                if val > 1000.0:
                    return val / 30.0  # meters -> BW
                if val > 20.0:
                    return val  # already BW
                return val * 1000.0 / 30.0  # km -> BW
        ship = self._ships.get(ship_params_id, {})
        level = int(ship.get("level", 8) or 8) if isinstance(ship, dict) else 8
        if level <= 6:
            return _HYDROPHONE_TIER_RADIUS_BW[6]
        if level >= 10:
            return _HYDROPHONE_TIER_RADIUS_BW[10]
        return _HYDROPHONE_TIER_RADIUS_BW.get(level, 250.0)

    def _spawn_hydro_pulse(self, ship_id: int, aid: int, evt_vehicles: dict) -> None:
        vehicle = evt_vehicles.get(ship_id)
        if vehicle is None or not vehicle.is_alive:
            return
        if self._renderer.dual_mode and vehicle.relation == 1:
            return
        if vehicle.x == -2500 and vehicle.y == -2500:
            return
        player = self._replay_data.player_info.get(vehicle.player_id)
        if player is None:
            return
        abilities = self._abilities.get(player.ship_params_id)
        idx_name, ab_entry = (
            self._resolve_ability_entry(abilities, aid)
            if isinstance(abilities, dict)
            else (None, None)
        )
        is_hydro = idx_name is not None and self._classify_marker(idx_name) == "hydrophone"
        if not is_hydro:
            ship = self._ships.get(player.ship_params_id, {})
            if not (
                isinstance(ship, dict)
                and ship.get("species") == "Submarine"
                and aid in (35, 36)
            ):
                return

        radius_bw = self._hydrophone_radius_bw(ab_entry, player.ship_params_id)
        if self._color:
            hex_c = COLORS_NORMAL[0] if self._color == "green" else COLORS_NORMAL[1]
            rgb = ImageColor.getrgb(hex_c)[:3]
        elif vehicle.relation == 1:
            rgb = (255, 132, 98)
        else:
            rgb = self._hydro_rgb

        self._hydro_pulses.append(
            _HydroPulse(
                ship_id=ship_id,
                x_bw=float(vehicle.x),
                y_bw=float(vehicle.y),
                max_radius_bw=radius_bw,
                rgb=rgb,
            )
        )

    def _collect_hydro_triggers(self, evt) -> None:
        evt_vehicles = evt.evt_vehicle or {}
        triggered_now: set[tuple[int, int]] = set()

        # 1. Explicit transient consumable activations on this battle second
        for sid, items in (evt.evt_consumable or {}).items():
            for c in items:
                key = (c.ship_id, c.consumable_id)
                if key not in triggered_now:
                    triggered_now.add(key)
                    self._spawn_hydro_pulse(c.ship_id, c.consumable_id, evt_vehicles)

        # 2. Detect newly active hydrophone entries in ConsumableManager (e.g. unit tests)
        cur_active_keys: set[tuple[int, int]] = set()
        for sid, ac in self._renderer.conman.active_consumables.items():
            for aid in ac:
                key = (sid, aid)
                cur_active_keys.add(key)
                if key not in self._seen_hydro_active and key not in triggered_now:
                    self._spawn_hydro_pulse(sid, aid, evt_vehicles)
        self._seen_hydro_active = cur_active_keys

    def _advance_hydro_pulses(self, dt: float) -> None:
        if not self._hydro_pulses:
            return
        step = max(0.0, float(dt))
        alive: list[_HydroPulse] = []
        for pulse in self._hydro_pulses:
            pulse.elapsed += step
            if pulse.elapsed < pulse.duration:
                alive.append(pulse)
        self._hydro_pulses = alive

    def advance_state(self, game_time: int, dt: float = 1.0) -> None:
        """Pure-state fast-forward tracking Hydrophone pulses with zero PIL allocation."""
        evt = self._replay_data.events.get(game_time)
        if evt is not None:
            self._collect_hydro_triggers(evt)
        self._advance_hydro_pulses(dt)

    @staticmethod
    def _composite_centered(
        target: Image.Image, sprite: Image.Image, cx: int, cy: int
    ) -> None:
        dx = cx - sprite.width // 2
        dy = cy - sprite.height // 2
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

    def draw(self, game_time: int, image: Image.Image):
        """Draws active detection rings and expanding Hydrophone pulse rings."""
        evt = self._replay_data.events[game_time]
        self._collect_hydro_triggers(evt)

        active_consumables = self._renderer.conman.active_consumables
        evt_vehicles = evt.evt_vehicle

        # 1. Expanding 2.5s Hydrophone pulse rings (0.3R -> 1.0R, alpha 180 -> 0)
        if self._hydro_pulses:
            pulse_w = max(1, self._renderer.px(2))
            for pulse in self._hydro_pulses:
                frac = max(0.0, min(1.0, pulse.elapsed / max(0.1, pulse.duration)))
                alpha = max(0, min(180, round(180 * (1.0 - frac))))
                if alpha <= 4:
                    continue
                cur_r_bw = pulse.max_radius_bw * (0.3 + 0.7 * frac)
                diam = max(6, int(round(self._renderer.get_scaled_r(cur_r_bw))) * 2)
                # Quantize diameter & alpha lightly for high LRU hit rate
                q_diam = max(6, (diam // 2) * 2)
                q_alpha = max(4, (alpha // 6) * 6)
                ring = _draw_pulse_ring_aa(
                    q_diam,
                    (pulse.rgb[0], pulse.rgb[1], pulse.rgb[2], q_alpha),
                    width=pulse_w,
                )
                v_live = evt_vehicles.get(pulse.ship_id)
                if (
                    v_live is not None
                    and v_live.is_alive
                    and (v_live.x != -2500 or v_live.y != -2500)
                ):
                    cx, cy = self._renderer.get_scaled((v_live.x, v_live.y))
                else:
                    cx, cy = self._renderer.get_scaled((pulse.x_bw, pulse.y_bw))
                self._composite_centered(image, ring, cx, cy)
            self._advance_hydro_pulses(float(getattr(self._renderer, "frame_delta", 1.0)))

        if not active_consumables:
            return

        active_pairs = []
        for vehicle_id, ac in active_consumables.items():
            if not ac:
                continue
            vehicle = evt_vehicles.get(vehicle_id)
            if vehicle is None or not vehicle.is_visible or not vehicle.is_alive:
                continue
            if self._renderer.dual_mode and vehicle.relation == 1:
                continue
            active_pairs.append((vehicle, ac))

        if not active_pairs:
            return

        active_pairs.sort(key=lambda pair: pair[0])

        for vehicle, ac in active_pairs:
            player = self._replay_data.player_info.get(vehicle.player_id)
            if player is None:
                continue
            abilities = self._abilities.get(player.ship_params_id)
            if not isinstance(abilities, dict):
                continue

            x, y = self._renderer.get_scaled((vehicle.x, vehicle.y))
            if self._color:
                color = (
                    COLORS_NORMAL[0] if self._color == "green" else COLORS_NORMAL[1]
                )
            else:
                color = COLORS_NORMAL.get(vehicle.relation, COLORS_NORMAL[1])

            for aid in ac:
                idx_name, ab_entry = self._resolve_ability_entry(abilities, aid)
                if idx_name is None or ab_entry is None:
                    continue
                marker_kind = self._classify_marker(idx_name)
                if marker_kind is None or marker_kind == "hydrophone":
                    continue
                dist_ship_bw = ab_entry.get("distShip", 0)
                if not dist_ship_bw or dist_ship_bw <= 0:
                    continue

                w = h = max(2, round(self._renderer.get_scaled_r(dist_ship_bw) * 2))
                if marker_kind == "sub_locator":
                    per = dist_ship_bw / 200.0
                    dash = max(10, round(28 * per))
                    shape = _draw_sub_locator_aa(
                        (w, h),
                        color=SUBMARINE_LOCATOR_COLOR,
                        width=max(1, self._renderer.px(1.5)),
                        dash=dash,
                        gap=max(3, self._renderer.px(4)),
                    )
                elif marker_kind == "sonar":
                    per = dist_ship_bw / 200.0
                    dash = max(8, round(30 * per))
                    shape = _draw_arc_aa(
                        (w, h),
                        color,
                        dash=dash,
                        width=max(1, self._renderer.px(2)),
                    )
                else:
                    shape = _draw_ellipse_aa(
                        (w, h),
                        color,
                        width=max(1, self._renderer.px(2)),
                    )
                self._composite_centered(image, shape, x, y)
