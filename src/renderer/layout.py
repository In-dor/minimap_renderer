from __future__ import annotations

from dataclasses import dataclass

LOGICAL_HEIGHT = 850
LOGICAL_MAP_SIZE = 760
LOGICAL_LEFT_PANE_W = 800
LOGICAL_HUD_WIDTH = 1360
LOGICAL_TIMELINE_H = 22

MIN_HUD_ASPECT = 1.55
MAX_HUD_ASPECT = 2.40

ASPECT_MODES = ("auto", "16:9", "8:5")
DEFAULT_RESOLUTION_16_9 = (1920, 1080)
DEFAULT_RESOLUTION_8_5 = (1920, 1200)
BASE_RESOLUTION_HUD = (LOGICAL_HUD_WIDTH, LOGICAL_HEIGHT)
BASE_RESOLUTION_NO_HUD = (LOGICAL_LEFT_PANE_W, LOGICAL_HEIGHT)


def minimap_only_size_for_height(height: int) -> tuple[int, int]:
    """Computes the nearest positive even minimap-only (800:850) size for ``height``."""
    if height <= 0 or height % 2 != 0:
        raise ValueError("height must be a positive even integer")
    width = max(2, 2 * round((height * LOGICAL_LEFT_PANE_W / LOGICAL_HEIGHT) / 2))
    return (width, height)


def timeline_bar_height(height: int) -> int:
    """Computes scaled bottom timeline bar height (~px(22)) for a target canvas height."""
    if height <= 0:
        return 0
    return max(
        16,
        round(
            height * LOGICAL_TIMELINE_H / float(LOGICAL_HEIGHT + LOGICAL_TIMELINE_H)
        ),
    )


def validate_resolution(
    width: int,
    height: int,
    *,
    logs: bool = True,
    bottom_bar_h: int = 0,
) -> None:
    """Validates output canvas dimensions and aspect ratio bounds."""
    if width <= 0 or height <= 0:
        raise ValueError("resolution dimensions must be greater than 0")
    if width % 2 != 0 or height % 2 != 0:
        raise ValueError("resolution width and height must be even numbers")
    if bottom_bar_h < 0:
        raise ValueError("bottom_bar_h must be non-negative")
    usable_h = height - bottom_bar_h
    if usable_h <= 0:
        raise ValueError("usable height after bottom_bar_h must be greater than 0")

    if logs:
        ratio = width / usable_h
        if not (MIN_HUD_ASPECT <= ratio <= MAX_HUD_ASPECT):
            raise ValueError(
                f"resolution aspect ratio {ratio:.3f} ({width}x{usable_h}) "
                f"must be within [{MIN_HUD_ASPECT:.2f}, {MAX_HUD_ASPECT:.2f}] for HUD mode"
            )
    else:
        expected_w = usable_h * LOGICAL_LEFT_PANE_W / LOGICAL_HEIGHT
        expected_full_w = height * LOGICAL_LEFT_PANE_W / LOGICAL_HEIGHT
        valid_usable = abs(width - expected_w) <= 2.0
        valid_full = bottom_bar_h > 0 and abs(width - expected_full_w) <= 2.0
        if not (valid_usable or valid_full):
            raise ValueError(
                "resolution must preserve the 800:850 minimap-only aspect ratio "
                f"(got {width}x{usable_h})"
            )


@dataclass(frozen=True)
class LayoutMetrics:
    """Immutable height-anchored layout geometry shared across Renderer and HUD layers.

    Vertical logical height is anchored to 850 (60 header + 30 top legend + 760 square
    minimap), optionally reserving ``bottom_bar_h`` pixels at the bottom for a timeline bar.
    All scale-dependent sizes use a single uniform ``render_scale = usable_h / 850.0``.
    """

    width: int
    height: int
    logs: bool
    bottom_bar_h: int
    usable_h: int
    render_scale: float

    # Left pane: top bar + grid legends + square minimap
    header_h: int
    map_x: int
    map_y: int
    minimap_size: int
    left_pane_w: int
    legend_y: int
    score_x: int
    score_w: int
    ttw_x: int
    ttw_w: int

    # Right HUD cards (zeroed when logs=False)
    card_x0: int
    card_x1: int
    card_w: int
    card_logical_w: float
    card_pad_x: int
    card_inner_x0: int
    card_inner_x1: int
    card_inner_w: int

    # Card vertical bounds
    card1_y0: int
    card1_y1: int
    card2_y0: int
    card2_y1: int
    card3_y0: int
    card3_y1: int

    # Card 2: health bar | counters (top) and ribbons/achievements (bottom)
    c2_div_x: int
    c2_div_y0: int
    c2_div_y1: int
    c2_hdiv_y: int
    health_pane_w: int
    health_center_x: int
    counter_x: int
    counter_y: int
    counter_w: int
    counter_right_x: int
    ribbon_start_x: int
    ribbon_inner_w: int
    ribbon_y0: int
    ribbon_max_y: int

    # Card 3: kill feed & battle chat
    frag_label_y: int
    frag_min_y: int
    frag_bottom_y_with_chat: int
    frag_bottom_y_no_chat: int
    frag_right_x: int
    frag_max_w: int
    chat_div_y: int
    chat_x: int
    chat_min_y: int
    chat_bottom_y: int
    chat_max_w: int

    # Reserved bottom bar (e.g. timeline progress bar)
    bottom_bar_y0: int
    bottom_bar_y1: int

    @property
    def map_origin(self) -> tuple[int, int]:
        return (self.map_x, self.map_y)

    @property
    def counter_pane_w(self) -> int:
        return max(0, self.card_x1 - self.c2_div_x) if self.logs else 0

    @property
    def ribbon_cols(self) -> int:
        if not self.logs:
            return 0
        rib_w = max(1, round(133 * self.render_scale))
        return max(1, self.ribbon_inner_w // rib_w)

    @property
    def achievement_cols(self) -> int:
        if not self.logs:
            return 0
        ach_w = max(1, round(80 * self.render_scale))
        return max(1, self.ribbon_inner_w // ach_w)

    def px(self, value: int | float) -> int:
        return round(value * self.render_scale)

    @classmethod
    def from_size(
        cls,
        width: int,
        height: int,
        *,
        logs: bool = True,
        bottom_bar_h: int = 0,
    ) -> LayoutMetrics:
        validate_resolution(width, height, logs=logs, bottom_bar_h=bottom_bar_h)
        usable_h = height - bottom_bar_h
        render_scale = usable_h / float(LOGICAL_HEIGHT)

        def px(val: int | float) -> int:
            return round(val * render_scale)

        header_h = px(60)
        map_y = px(90)
        map_x = px(40)
        desired_map = max(1, usable_h - map_y)
        if logs:
            minimap_size = desired_map
        else:
            # Handle 1px even-width rounding (e.g. 1016x1080 where px(40)+966=1017)
            # without shrinking the square minimap below usable_h - map_y.
            if map_x + desired_map > width and width - desired_map >= max(1, map_x - 2):
                map_x = width - desired_map
            minimap_size = max(1, min(desired_map, width - map_x))

        left_pane_w = map_x + minimap_size
        legend_y = max(0, map_y - map_x)

        score_x = map_x
        ttw_w = max(1, px(40))
        ttw_x = max(score_x + 1, left_pane_w - ttw_w - px(3))
        score_w = max(1, ttw_x - px(3) - score_x)

        if logs:
            gap_l = px(6)
            gap_r = px(10)
            card_x0 = left_pane_w + gap_l
            card_x1 = width - gap_r
            card_w = max(0, card_x1 - card_x0)
            card_logical_w = card_w / render_scale if render_scale > 0 else 0.0
            card_pad_x = px(14)
            card_inner_x0 = card_x0 + card_pad_x
            card_inner_x1 = card_x1 - card_pad_x
            card_inner_w = max(0, card_inner_x1 - card_inner_x0)

            card1_y0, card1_y1 = px(10), px(122)
            card2_y0, card2_y1 = px(132), px(508)
            card3_y0, card3_y1 = px(518), px(844)

            c2_div_x = card_x0 + (
                px(284) if card_logical_w <= 560.0 else round(card_w * 0.48)
            )
            c2_div_y0, c2_div_y1 = px(144), px(236)
            c2_hdiv_y = px(247)

            health_pane_w = max(0, c2_div_x - card_x0)
            health_center_x = card_x0 + health_pane_w // 2

            counter_x = c2_div_x + px(10)
            counter_y = px(142)
            counter_right_x = card_inner_x1
            counter_w = max(0, counter_right_x - counter_x)

            ribbon_pad = px(6)
            ribbon_start_x = card_x0 + ribbon_pad
            ribbon_inner_w = max(1, card_w - 2 * ribbon_pad)
            ribbon_y0 = px(258)
            ribbon_max_y = card2_y1 - px(4)

            frag_label_y = px(523)
            frag_min_y = px(540)
            frag_bottom_y_with_chat = px(744)
            frag_bottom_y_no_chat = px(838)
            frag_right_x = card_inner_x1
            frag_max_w = max(1, card_inner_w)

            chat_div_y = px(746)
            chat_x = card_x0 + px(12)
            chat_min_y = chat_div_y + px(3)
            chat_bottom_y = card3_y1 - px(3)
            chat_max_w = max(1, card_inner_x1 - chat_x)
        else:
            card_x0 = card_x1 = card_w = 0
            card_logical_w = 0.0
            card_pad_x = card_inner_x0 = card_inner_x1 = card_inner_w = 0
            card1_y0 = card1_y1 = card2_y0 = card2_y1 = card3_y0 = card3_y1 = 0
            c2_div_x = c2_div_y0 = c2_div_y1 = c2_hdiv_y = 0
            health_pane_w = health_center_x = 0
            counter_x = counter_y = counter_w = counter_right_x = 0
            ribbon_start_x = ribbon_inner_w = ribbon_y0 = ribbon_max_y = 0
            frag_label_y = frag_min_y = frag_bottom_y_with_chat = frag_bottom_y_no_chat = 0
            frag_right_x = frag_max_w = 0
            chat_div_y = chat_x = chat_min_y = chat_bottom_y = chat_max_w = 0

        return cls(
            width=width,
            height=height,
            logs=logs,
            bottom_bar_h=bottom_bar_h,
            usable_h=usable_h,
            render_scale=render_scale,
            header_h=header_h,
            map_x=map_x,
            map_y=map_y,
            minimap_size=minimap_size,
            left_pane_w=left_pane_w,
            legend_y=legend_y,
            score_x=score_x,
            score_w=score_w,
            ttw_x=ttw_x,
            ttw_w=ttw_w,
            card_x0=card_x0,
            card_x1=card_x1,
            card_w=card_w,
            card_logical_w=card_logical_w,
            card_pad_x=card_pad_x,
            card_inner_x0=card_inner_x0,
            card_inner_x1=card_inner_x1,
            card_inner_w=card_inner_w,
            card1_y0=card1_y0,
            card1_y1=card1_y1,
            card2_y0=card2_y0,
            card2_y1=card2_y1,
            card3_y0=card3_y0,
            card3_y1=card3_y1,
            c2_div_x=c2_div_x,
            c2_div_y0=c2_div_y0,
            c2_div_y1=c2_div_y1,
            c2_hdiv_y=c2_hdiv_y,
            health_pane_w=health_pane_w,
            health_center_x=health_center_x,
            counter_x=counter_x,
            counter_y=counter_y,
            counter_w=counter_w,
            counter_right_x=counter_right_x,
            ribbon_start_x=ribbon_start_x,
            ribbon_inner_w=ribbon_inner_w,
            ribbon_y0=ribbon_y0,
            ribbon_max_y=ribbon_max_y,
            frag_label_y=frag_label_y,
            frag_min_y=frag_min_y,
            frag_bottom_y_with_chat=frag_bottom_y_with_chat,
            frag_bottom_y_no_chat=frag_bottom_y_no_chat,
            frag_right_x=frag_right_x,
            frag_max_w=frag_max_w,
            chat_div_y=chat_div_y,
            chat_x=chat_x,
            chat_min_y=chat_min_y,
            chat_bottom_y=chat_bottom_y,
            chat_max_w=chat_max_w,
            bottom_bar_y0=usable_h,
            bottom_bar_y1=height,
        )
