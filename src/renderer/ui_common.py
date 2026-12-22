"""Shared UI drawing, coordinate, typography, and anonymization primitives.

Frozen Wave 0 foundation consumed by both the video HUD renderer and the 2.4K
battle report renderer.
"""

from __future__ import annotations

import inspect
import re
from collections.abc import Iterable, Mapping
from functools import lru_cache
from importlib.resources import files
from typing import Any

from PIL import Image, ImageColor, ImageDraw, ImageFont

ColorLike = str | tuple[int, int, int] | tuple[int, int, int, int] | None
FontLike = ImageFont.FreeTypeFont | ImageFont.ImageFont
RectXY = tuple[int, int, int, int] | tuple[tuple[int, int], tuple[int, int]]

_ROUNDED_RECT_SUPPORTS_CORNERS: bool = (
    "corners" in inspect.signature(ImageDraw.ImageDraw.rounded_rectangle).parameters
)
_GRID_COLS = "ABCDEFGHIJ"
_ASCII_WORD_RE = re.compile(r"^[A-Za-z0-9_.-]+$")


def _normalize_rgba(color: ColorLike) -> tuple[int, int, int, int] | None:
    if color is None:
        return None
    if isinstance(color, str):
        rgb = ImageColor.getrgb(color)
        if len(rgb) == 4:
            return (int(rgb[0]), int(rgb[1]), int(rgb[2]), int(rgb[3]))
        return (int(rgb[0]), int(rgb[1]), int(rgb[2]), 255)
    if len(color) == 4:
        return (int(color[0]), int(color[1]), int(color[2]), int(color[3]))
    if len(color) == 3:
        return (int(color[0]), int(color[1]), int(color[2]), 255)
    raise ValueError(f"Unsupported color format: {color!r}")


def _normalize_xy(xy: RectXY) -> tuple[int, int, int, int]:
    if len(xy) == 2 and isinstance(xy[0], list | tuple):
        (x0, y0), (x1, y1) = xy  # type: ignore[misc]
    else:
        x0, y0, x1, y1 = xy  # type: ignore[misc]
    return int(x0), int(y0), int(x1), int(y1)


def _draw_rounded_rectangle_compat(
    draw: ImageDraw.ImageDraw,
    xy: tuple[int, int, int, int],
    radius: int = 0,
    fill: tuple[int, int, int, int] | None = None,
    outline: tuple[int, int, int, int] | None = None,
    width: int = 1,
    corners: tuple[bool, bool, bool, bool] | None = None,
) -> None:
    """Draws a rounded rectangle compatible with both Pillow 9.2+ and Pillow 10+."""
    x0, y0, x1, y1 = xy
    if x1 < x0:
        x0, x1 = x1, x0
    if y1 < y0:
        y0, y1 = y1, y0

    if corners is None or all(corners):
        draw.rounded_rectangle(
            (x0, y0, x1, y1), radius=radius, fill=fill, outline=outline, width=width
        )
        return

    # Pillow 10-12 native rounded_rectangle(..., corners=partial) skips full_x/full_y
    # clamping when radius * 2 >= min(w, h) - 1, raising ValueError on inverted bounds.
    if _ROUNDED_RECT_SUPPORTS_CORNERS and radius * 2 < min(x1 - x0, y1 - y0) - 1:
        draw.rounded_rectangle(
            (x0, y0, x1, y1),
            radius=radius,
            fill=fill,
            outline=outline,
            width=width,
            corners=corners,
        )
        return

    tl, tr, br, bl = corners
    d = min(int(round(radius * 2)), x1 - x0, y1 - y0)
    if d <= 0 or not any(corners):
        draw.rectangle((x0, y0, x1, y1), fill=fill, outline=outline, width=width)
        return

    r = d // 2
    if fill is not None:
        if tl:
            draw.pieslice((x0, y0, x0 + d, y0 + d), 180, 270, fill=fill)
        else:
            draw.rectangle((x0, y0, x0 + r, y0 + r), fill=fill)
        if tr:
            draw.pieslice((x1 - d, y0, x1, y0 + d), 270, 360, fill=fill)
        else:
            draw.rectangle((x1 - r, y0, x1, y0 + r), fill=fill)
        if br:
            draw.pieslice((x1 - d, y1 - d, x1, y1), 0, 90, fill=fill)
        else:
            draw.rectangle((x1 - r, y1 - r, x1, y1), fill=fill)
        if bl:
            draw.pieslice((x0, y1 - d, x0 + d, y1), 90, 180, fill=fill)
        else:
            draw.rectangle((x0, y1 - r, x0 + r, y1), fill=fill)

        if x0 + r + 1 <= x1 - r - 1:
            draw.rectangle((x0 + r + 1, y0, x1 - r - 1, y0 + r), fill=fill)
            draw.rectangle((x0 + r + 1, y1 - r, x1 - r - 1, y1), fill=fill)
        if y0 + r + 1 <= y1 - r - 1:
            draw.rectangle((x0, y0 + r + 1, x1, y1 - r - 1), fill=fill)

    if outline is not None and width > 0:
        if tl:
            draw.arc((x0, y0, x0 + d, y0 + d), 180, 270, fill=outline, width=width)
        if tr:
            draw.arc((x1 - d, y0, x1, y0 + d), 270, 360, fill=outline, width=width)
        if br:
            draw.arc((x1 - d, y1 - d, x1, y1), 0, 90, fill=outline, width=width)
        if bl:
            draw.arc((x0, y1 - d, x0 + d, y1), 90, 180, fill=outline, width=width)

        tx0 = (x0 + r + 1) if tl else x0
        tx1 = (x1 - r - 1) if tr else x1
        if tx0 <= tx1:
            draw.rectangle((tx0, y0, tx1, min(y1, y0 + width - 1)), fill=outline)

        bx0 = (x0 + r + 1) if bl else x0
        bx1 = (x1 - r - 1) if br else x1
        if bx0 <= bx1:
            draw.rectangle((bx0, max(y0, y1 - width + 1), bx1, y1), fill=outline)

        ly0 = (y0 + r + 1) if tl else y0
        ly1 = (y1 - r - 1) if bl else y1
        if ly0 <= ly1:
            draw.rectangle((x0, ly0, min(x1, x0 + width - 1), ly1), fill=outline)

        ry0 = (y0 + r + 1) if tr else y0
        ry1 = (y1 - r - 1) if br else y1
        if ry0 <= ry1:
            draw.rectangle((max(x0, x1 - width + 1), ry0, x1, ry1), fill=outline)


@lru_cache(maxsize=256)
def _build_9slice_tiles(
    radius: int,
    fill_rgba: tuple[int, int, int, int] | None,
    outline_rgba: tuple[int, int, int, int] | None,
    width: int,
    corners: tuple[bool, bool, bool, bool],
) -> tuple[
    int,
    Image.Image,
    Image.Image,
    Image.Image,
    Image.Image,
    Image.Image,
    Image.Image,
    Image.Image,
    Image.Image,
]:
    """Builds 4x supersampled 9-slice corner and edge tiles for fast AA cards."""
    scale = 4
    # Leave >=3px margin beyond curve/border so LANCZOS downsampling never bleeds into edge strips.
    slice_sz = max(radius, width) + 3
    mid = slice_sz + 1
    tw = 2 * slice_sz + 3
    th = 2 * slice_sz + 3

    hi = Image.new("RGBA", (tw * scale, th * scale), (0, 0, 0, 0))
    draw = ImageDraw.Draw(hi)
    _draw_rounded_rectangle_compat(
        draw,
        (0, 0, tw * scale - 1, th * scale - 1),
        radius=max(0, radius * scale),
        fill=fill_rgba,
        outline=outline_rgba,
        width=max(1, width * scale) if outline_rgba and width > 0 else 0,
        corners=corners,
    )
    lo = hi.resize((tw, th), Image.Resampling.LANCZOS)

    tl_tile = lo.crop((0, 0, slice_sz, slice_sz))
    tr_tile = lo.crop((tw - slice_sz, 0, tw, slice_sz))
    bl_tile = lo.crop((0, th - slice_sz, slice_sz, th))
    br_tile = lo.crop((tw - slice_sz, th - slice_sz, tw, th))

    top_strip = lo.crop((mid, 0, mid + 1, slice_sz))
    bot_strip = lo.crop((mid, th - slice_sz, mid + 1, th))
    left_strip = lo.crop((0, mid, slice_sz, mid + 1))
    right_strip = lo.crop((tw - slice_sz, mid, tw, mid + 1))

    return (
        slice_sz,
        tl_tile,
        tr_tile,
        bl_tile,
        br_tile,
        top_strip,
        bot_strip,
        left_strip,
        right_strip,
    )


@lru_cache(maxsize=256)
def _build_small_rounded_rect(
    w: int,
    h: int,
    radius: int,
    fill_rgba: tuple[int, int, int, int] | None,
    outline_rgba: tuple[int, int, int, int] | None,
    width: int,
    corners: tuple[bool, bool, bool, bool],
) -> Image.Image:
    """Renders exact-size 4x supersampled patch for narrow bars and compact pills."""
    scale = 4
    hi = Image.new("RGBA", (w * scale, h * scale), (0, 0, 0, 0))
    draw = ImageDraw.Draw(hi)
    _draw_rounded_rectangle_compat(
        draw,
        (0, 0, w * scale - 1, h * scale - 1),
        radius=max(0, radius * scale),
        fill=fill_rgba,
        outline=outline_rgba,
        width=max(1, width * scale) if outline_rgba and width > 0 else 0,
        corners=corners,
    )
    return hi.resize((w, h), Image.Resampling.LANCZOS)


def _composite_patch(base_img: Image.Image, patch: Image.Image, dest: tuple[int, int]) -> None:
    if base_img.mode == "RGBA":
        base_img.alpha_composite(patch, dest)
    else:
        base_img.paste(patch, dest, patch)


def draw_rounded_rect_aa(
    base_img: Image.Image,
    xy: RectXY,
    radius: int = 10,
    fill: ColorLike = None,
    outline: ColorLike = None,
    width: int = 1,
    corners: tuple[bool, bool, bool, bool] | None = None,
) -> None:
    """Draws a crisp 4x supersampled anti-aliased rounded rectangle via 9-slice caching."""
    x0, y0, x1, y1 = _normalize_xy(xy)
    w = x1 - x0
    h = y1 - y0
    if w <= 0 or h <= 0:
        return

    fill_rgba = _normalize_rgba(fill)
    outline_rgba = _normalize_rgba(outline)
    if fill_rgba is None and outline_rgba is None:
        return

    bw = max(0, int(width)) if outline_rgba is not None else 0
    corners_norm = (
        (True, True, True, True)
        if corners is None
        else (bool(corners[0]), bool(corners[1]), bool(corners[2]), bool(corners[3]))
    )
    r = max(0, int(radius)) if any(corners_norm) else 0
    slice_sz = max(r, bw) + 3

    # Compact pills or narrow accent stripes fall back to exact cached 4x patch
    if w < 2 * slice_sz or h < 2 * slice_sz:
        patch = _build_small_rounded_rect(w, h, r, fill_rgba, outline_rgba, bw, corners_norm)
        _composite_patch(base_img, patch, (x0, y0))
        return

    (
        s,
        tl_tile,
        tr_tile,
        bl_tile,
        br_tile,
        top_strip,
        bot_strip,
        left_strip,
        right_strip,
    ) = _build_9slice_tiles(r, fill_rgba, outline_rgba, bw, corners_norm)

    mid_w = w - 2 * s
    mid_h = h - 2 * s

    # 4 non-overlapping corners
    _composite_patch(base_img, tl_tile, (x0, y0))
    _composite_patch(base_img, tr_tile, (x1 - s, y0))
    _composite_patch(base_img, bl_tile, (x0, y1 - s))
    _composite_patch(base_img, br_tile, (x1 - s, y1 - s))

    # 4 straight edge strips
    if mid_w > 0:
        top_edge = top_strip.resize((mid_w, s), Image.Resampling.NEAREST)
        bot_edge = bot_strip.resize((mid_w, s), Image.Resampling.NEAREST)
        _composite_patch(base_img, top_edge, (x0 + s, y0))
        _composite_patch(base_img, bot_edge, (x0 + s, y1 - s))

    if mid_h > 0:
        left_edge = left_strip.resize((s, mid_h), Image.Resampling.NEAREST)
        right_edge = right_strip.resize((s, mid_h), Image.Resampling.NEAREST)
        _composite_patch(base_img, left_edge, (x0, y0 + s))
        _composite_patch(base_img, right_edge, (x1 - s, y0 + s))

    # Center interior
    if mid_w > 0 and mid_h > 0 and fill_rgba is not None and fill_rgba[3] > 0:
        if fill_rgba[3] == 255:
            box_color = fill_rgba if base_img.mode == "RGBA" else fill_rgba[:3]
            base_img.paste(box_color, (x0 + s, y0 + s, x1 - s, y1 - s))
        else:
            center_patch = Image.new("RGBA", (mid_w, mid_h), fill_rgba)
            _composite_patch(base_img, center_patch, (x0 + s, y0 + s))


def text_width(text: str, font: FontLike) -> int:
    """Returns rendered pixel width of text for the given PIL font."""
    if not text:
        return 0
    bbox = font.getbbox(text)
    return max(0, int(bbox[2] - bbox[0]))


def fit_text_ellipsis(
    text: str,
    font: FontLike,
    max_width: int,
    ellipsis: str = "...",
) -> str:
    """Sanitizes and truncates text with ellipsis so it fits within max_width pixels."""
    cleaned = text.replace("\r\n", " ").replace("\n", " ").strip()
    if max_width <= 0:
        return ""
    if text_width(cleaned, font) <= max_width:
        return cleaned

    ell_w = text_width(ellipsis, font)
    avail = max_width - ell_w
    if avail <= 0:
        return ellipsis

    low, high = 0, len(cleaned)
    best = 0
    while low <= high:
        mid = (low + high) // 2
        if text_width(cleaned[:mid], font) <= avail:
            best = mid
            low = mid + 1
        else:
            high = mid - 1
    return cleaned[:best].rstrip() + ellipsis


def wrap_text_two_lines(
    text: str,
    font: FontLike,
    first_w: int,
    second_w: int | None = None,
) -> list[str]:
    """Wraps text across up to 2 lines (word-aware for Latin, char-aware for CJK)."""
    if second_w is None:
        second_w = first_w
    cleaned = text.replace("\r\n", " ").replace("\n", " ").strip()
    if not cleaned:
        return [""]
    if first_w <= 0:
        return [""]
    if text_width(cleaned, font) <= first_w:
        return [cleaned]

    low, high = 1, len(cleaned)
    split_idx = 1
    while low <= high:
        mid = (low + high) // 2
        if text_width(cleaned[:mid], font) <= first_w:
            split_idx = mid
            low = mid + 1
        else:
            high = mid - 1

    # Prefer breaking at whitespace if nearby for Latin text
    if split_idx < len(cleaned) and not cleaned[split_idx].isspace():
        space_pos = cleaned.rfind(" ", max(1, split_idx - 16), split_idx)
        if space_pos > 0:
            split_idx = space_pos + 1

    line1 = cleaned[:split_idx].rstrip()
    rest = cleaned[split_idx:].lstrip()
    if not rest:
        return [line1]
    line2 = fit_text_ellipsis(rest, font, second_w)
    return [line1, line2]


def unpack_color(
    color_int: int | None,
    default: tuple[int, int, int] = (235, 240, 245),
) -> tuple[int, int, int]:
    """Unpacks ARGB/RGB integer color into an (R, G, B) tuple."""
    if not color_int:
        return default
    r = (color_int >> 16) & 0xFF
    g = (color_int >> 8) & 0xFF
    b = color_int & 0xFF
    return (r, g, b)


def world_to_map_xy(
    wx: float,
    wy: float,
    map_manifest: tuple[float, float, float] | None = None,
    map_size: float = 760.0,
) -> tuple[float, float]:
    """Converts BigWorld world coordinates (wx, wy) to minimap pixel coordinates."""
    if map_manifest and len(map_manifest) >= 3:
        m_size, _, m_scaling = map_manifest
    else:
        m_size, m_scaling = 760.0, 0.475
    scale_factor = float(map_size) / float(m_size)
    px = (wx * m_scaling + m_size / 2.0) * scale_factor
    py = (-wy * m_scaling + m_size / 2.0) * scale_factor
    return (px, py)


def world_to_grid(
    x: float,
    z: float,
    map_manifest: tuple[float, float, float] | None = None,
) -> str:
    """Converts BigWorld world coordinates (x, z) into a WoWS A1-J10 grid label."""
    if not map_manifest or len(map_manifest) < 3:
        return f"{x:.0f}, {z:.0f}"
    size, _, scaling = map_manifest
    px = x * scaling + size / 2.0
    py = -z * scaling + size / 2.0
    col = max(0, min(9, int(px // (size / 10.0))))
    row = max(1, min(10, int(py // (size / 10.0)) + 1))
    return f"{_GRID_COLS[col]}{row}"


@lru_cache(maxsize=128)
def _load_tinted_ship_icon_cached(
    species: str,
    color: tuple[int, int, int],
    width: int,
    height: int,
) -> Image.Image | None:
    icons_root = files("renderer.resources.ship_icons")
    icon_res = icons_root.joinpath(f"{species}_ally.png")
    if not icon_res.is_file():
        icon_res = icons_root.joinpath("Battleship_ally.png")
    if not icon_res.is_file():
        return None
    try:
        with icon_res.open("rb") as fp, Image.open(fp) as im:
            rot = im.convert("RGBA").rotate(
                -90, Image.Resampling.BICUBIC, expand=True
            )
            resized = rot.resize((width, height), Image.Resampling.LANCZOS)
            alpha = resized.getchannel("A")
            tinted = Image.new(
                "RGBA", (width, height), (color[0], color[1], color[2], 255)
            )
            tinted.putalpha(alpha)
            return tinted
    except Exception:
        return None


def load_tinted_ship_icon(
    species: str,
    color: tuple[int, int, int],
    width: int = 24,
    height: int = 13,
) -> Image.Image | None:
    """Loads, rotates (-90 deg), resizes, and tints a ship-class silhouette icon."""
    rgb = (int(color[0]), int(color[1]), int(color[2]))
    icon = _load_tinted_ship_icon_cached(species, rgb, int(width), int(height))
    return icon.copy() if icon is not None else None


class Anonymizer:
    """Deterministic player privacy anonymizer shared by video HUD and battle report."""

    def __init__(
        self,
        player_info: Mapping[int, Any] | Iterable[Any],
        *,
        enabled: bool = True,
        owner_id: int | None = None,
        keep_self: bool = False,
        label_template: str = "Player {index}",
    ) -> None:
        self.enabled = bool(enabled)
        self.keep_self = bool(keep_self)
        self.label_template = label_template

        if isinstance(player_info, Mapping):
            players = list(player_info.values())
        else:
            players = list(player_info)

        if owner_id is None:
            for p in players:
                if getattr(p, "relation", None) == -1:
                    owner_id = getattr(p, "id", None)
                    break
        self.owner_id: int | None = owner_id

        self._real_by_pid: dict[int, str] = {}
        self._anon_by_pid: dict[int, str] = {}
        self._ship_to_pid: dict[int, int] = {}
        self._bot_pids: set[int] = set()
        self._replace_patterns: list[tuple[re.Pattern[str], str]] = []

        ordered = sorted(players, key=lambda p: getattr(p, "id", 0))
        counter = 0
        for p in ordered:
            pid = getattr(p, "id", None)
            if pid is None:
                continue
            real_name = str(getattr(p, "name", "") or "")
            self._real_by_pid[pid] = real_name
            ship_id = getattr(p, "ship_id", None)
            if ship_id is not None:
                self._ship_to_pid[ship_id] = pid

            if getattr(p, "is_bot", False):
                self._bot_pids.add(pid)
                self._anon_by_pid[pid] = real_name
                continue

            counter += 1
            self._anon_by_pid[pid] = label_template.format(index=counter)

        if self.enabled:
            replacements: list[tuple[str, str]] = []
            for pid, real_name in self._real_by_pid.items():
                if pid in self._bot_pids:
                    continue
                if self.keep_self and self.owner_id is not None and pid == self.owner_id:
                    continue
                if len(real_name) < 3:
                    continue
                replacements.append((real_name, self._anon_by_pid[pid]))
            replacements.sort(key=lambda item: len(item[0]), reverse=True)
            for real_name, anon_name in replacements:
                escaped = re.escape(real_name)
                if _ASCII_WORD_RE.match(real_name):
                    pat = re.compile(
                        rf"(?<![A-Za-z0-9_]){escaped}(?![A-Za-z0-9_])",
                        re.IGNORECASE,
                    )
                else:
                    pat = re.compile(escaped, re.IGNORECASE)
                self._replace_patterns.append((pat, anon_name))

    def _is_kept_owner(self, player_id: int | None) -> bool:
        return (
            self.keep_self
            and self.owner_id is not None
            and player_id is not None
            and player_id == self.owner_id
        )

    def player_name(self, player_id: int, fallback: str = "") -> str:
        real = self._real_by_pid.get(player_id, fallback)
        if not self.enabled or player_id in self._bot_pids or self._is_kept_owner(player_id):
            return real
        return self._anon_by_pid.get(player_id, fallback)

    def name_by_ship_id(self, ship_id: int, fallback: str = "") -> str:
        pid = self._ship_to_pid.get(ship_id)
        if pid is None:
            return fallback
        return self.player_name(pid, fallback=fallback)

    def name_for_player(self, player: Any) -> str:
        pid = getattr(player, "id", None)
        real = str(getattr(player, "name", "") or "")
        if pid is None:
            return real
        return self.player_name(pid, fallback=real)

    def clan_tag(
        self,
        clan_tag: str | None,
        *,
        player_id: int | None = None,
    ) -> str:
        tag = str(clan_tag or "")
        if not tag:
            return ""
        if not self.enabled or (player_id is not None and player_id in self._bot_pids):
            return tag
        if self._is_kept_owner(player_id):
            return tag
        return "#" * len(tag)

    def clan_tag_for_player(self, player: Any) -> str:
        return self.clan_tag(
            getattr(player, "clan_tag", ""),
            player_id=getattr(player, "id", None),
        )

    def sanitize_chat_text(self, text: str) -> str:
        if not self.enabled or not text or not self._replace_patterns:
            return text
        out = text
        for pat, anon_name in self._replace_patterns:
            out = pat.sub(anon_name, out)
        return out

    def sanitize_account_id(
        self,
        account_db_id: int,
        *,
        player_id: int | None = None,
    ) -> int:
        if not self.enabled or self._is_kept_owner(player_id):
            return account_db_id
        return 0

    def sanitize_clan_id(
        self,
        clan_id: int,
        *,
        player_id: int | None = None,
    ) -> int:
        if not self.enabled or self._is_kept_owner(player_id):
            return clan_id
        return 0

    def usernames_map(self) -> dict[int, str]:
        return {pid: self.player_name(pid) for pid in self._real_by_pid}


def clear_ui_caches() -> None:
    """Clears internal LRU caches (primarily for tests or memory pressure)."""
    _build_9slice_tiles.cache_clear()
    _build_small_rounded_rect.cache_clear()
    _load_tinted_ship_icon_cached.cache_clear()


__all__ = [
    "Anonymizer",
    "clear_ui_caches",
    "draw_rounded_rect_aa",
    "fit_text_ellipsis",
    "load_tinted_ship_icon",
    "text_width",
    "unpack_color",
    "world_to_grid",
    "world_to_map_xy",
    "wrap_text_two_lines",
]
