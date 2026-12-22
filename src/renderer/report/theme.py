"""Visual design tokens, typography helpers, and ResourceManager-backed asset access."""

from __future__ import annotations

from PIL import Image, ImageFont

from renderer import i18n, ui_common
from renderer.resman import ResourceManager

# Canvas & layout geometry constants (2.4K UHD report card)
CANVAS_W = 2400
MARGIN_X = 35
COLUMN_GAP = 25
HEADER_Y = 28
HEADER_H = 136
HERO_Y = 180
HERO_H = 320
PANEL_Y = 518
LEFT_COL_W = 760
RIGHT_COL_W = 1545  # 760 + 25 + 1545 = 2330 (x: 35 .. 2365)
LEFT_CARD_H = 846
HP_CARD_H = 330
CHAT_MIN_H = LEFT_CARD_H - HP_CARD_H - 18  # 498px aligns cleanly with left minimap bottom
HALF_W = (CANVAS_W - 2 * MARGIN_X - COLUMN_GAP) // 2  # 1152px

# Dark naval palette tokens
BG_CANVAS = (12, 17, 24, 255)
BG_GRID_LINE = (16, 23, 33, 255)
CARD_BG = (18, 26, 38, 240)
CARD_BORDER = (32, 48, 68, 255)
CARD_HEADER_BG = (24, 36, 52, 255)
ACCENT_CYAN = (0, 206, 201)
ACCENT_CYAN_BRIGHT = (0, 235, 255)
ALLY_GREEN = (46, 213, 115)
ENEMY_RED = (255, 71, 87)
GOLD = (255, 215, 60)
TEXT_PRIMARY = (255, 255, 255)
TEXT_SECONDARY = (145, 165, 185)
TEXT_MUTED = (110, 128, 148)

_DEFAULT_RESMAN: ResourceManager | None = None


def get_default_resman() -> ResourceManager:
    """Returns a lazily cached default ResourceManager for helper functions."""
    global _DEFAULT_RESMAN
    if _DEFAULT_RESMAN is None:
        _DEFAULT_RESMAN = ResourceManager("15_11_0")
    return _DEFAULT_RESMAN


def select_font_path_for_text(text: str) -> str:
    """Backward-compatible wrapper returning font path for Unicode scripts in ``text``."""
    return get_default_resman().select_font_path_for_text(text)


def select_font_for_text(
    text: str,
    size: int,
    resman: ResourceManager | None = None,
) -> ImageFont.FreeTypeFont:
    """Selects and loads a font matching ``text`` via ``ResourceManager``."""
    rm = resman if resman is not None else get_default_resman()
    return rm.load_font_with_text(text, size=size)


def format_datetime_zh(dt_str: str, lang: str = i18n.DEFAULT_LANG) -> str:
    """Formats 'DD.MM.YYYY HH:MM:SS' into localized date-time text."""
    norm = i18n.normalize_lang(lang)
    try:
        parts = dt_str.strip().split(" ", 1)
        d_parts = parts[0].split(".")
        time_part = parts[1] if len(parts) == 2 else ""
        if len(d_parts) == 3:
            p0, p1, p2 = d_parts
            if len(p2) == 4:
                year, month, day = p2, int(p1), int(p0)
            elif len(p0) == 4:
                year, month, day = p0, int(p1), int(p2)
            else:
                return dt_str
            if norm in ("zh", "ja"):
                date_str = f"{year}年{month:02d}月{day:02d}日"
            elif norm == "ko":
                date_str = f"{year}년 {month:02d}월 {day:02d}일"
            else:
                date_str = f"{year}-{month:02d}-{day:02d}"
            return f"{date_str} {time_part}".strip()
        return dt_str
    except Exception:
        return dt_str


class ReportAssets:
    """Single ResourceManager facade shared by all cards during a report render pass."""

    def __init__(self, resman: ResourceManager, lang: str = i18n.DEFAULT_LANG) -> None:
        self.resman = resman
        self.lang = i18n.normalize_lang(lang)

    def font(self, size: int, text: str = "") -> ImageFont.FreeTypeFont:
        """Returns script-matched font when ``text`` is provided, else language UI font."""
        if text:
            return self.resman.load_font_with_text(text, size=size)
        return self.resman.load_font_for_lang(self.lang, size=size)

    def load_icon(
        self,
        candidates: list[str] | tuple[str, ...],
        path: str,
        size: tuple[int, int],
    ) -> Image.Image | None:
        return self.resman.load_image_fallback(candidates, path=path, size=size)

    def load_counter_or_frag_icon(
        self, icon_name: str, size: tuple[int, int]
    ) -> Image.Image | None:
        ic = self.resman.load_image_fallback([icon_name], path="counter_icons", size=size)
        if ic is not None:
            return ic
        return self.resman.load_image_fallback([icon_name], path="frag_icons", size=size)

    def load_achievement_icon(
        self, ach_code: str, size: tuple[int, int]
    ) -> Image.Image | None:
        return self.resman.load_image_fallback(
            [f"icon_achievement_{ach_code}.png", "default.png"],
            path="achievement_icons",
            size=size,
        )

    def load_ribbon_icon(
        self, ribbon_key: str, size: tuple[int, int]
    ) -> Image.Image | None:
        return self.resman.load_image_fallback(
            [f"ribbon_{ribbon_key}.png", "ribbon_unknown.png"],
            path="ribbon_icons",
            size=size,
        )

    def load_tinted_ship_icon(
        self,
        species: str,
        color: tuple[int, int, int],
        width: int = 24,
        height: int = 13,
    ) -> Image.Image | None:
        return ui_common.load_tinted_ship_icon(species, color, width=width, height=height)
