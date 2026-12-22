from bisect import bisect_right
from collections.abc import Mapping, Sequence
from math import ceil, cos, hypot, pi
from typing import Iterator

from renderer.data import Events, Plane, Vehicle


TRANSIENT_FIELDS = {
    "evt_shot": [],
    "evt_torpedo": {},
    "evt_hits": [],
    "evt_consumable": {},
    "evt_frag": [],
    "evt_chat": [],
    "evt_acoustic_torpedo": {},
    "evt_sonar_pings": (),
    "evt_oil_leaks": (),
    "evt_air_drops": (),
    "evt_missiles": (),
    "evt_unique_triggers": (),
    "evt_consumable_ends": (),
}

VEHICLE_MAX_SPEED_BW_PER_SEC = 40.0
PLANE_MAX_SPEED_BW_PER_SEC = 120.0
DEFAULT_SLOWMO_PRE_SEC = 2.0
DEFAULT_SLOWMO_POST_SEC = 2.0
DEFAULT_SLOWMO_EASE_SEC = 0.5


def _interval_cumulative_times(event_keys: list[int]) -> list[int]:
    cum = [0]
    for i in range(len(event_keys) - 1):
        dt = max(1, int(event_keys[i + 1] - event_keys[i]))
        cum.append(cum[-1] + dt)
    return cum


def merge_time_windows(
    windows: Sequence[tuple[float, float]],
) -> list[tuple[float, float]]:
    """Sorts and merges overlapping or touching ``(start, end)`` time windows."""
    valid = sorted(
        (float(s), float(e)) for s, e in windows if float(e) > float(s)
    )
    if not valid:
        return []
    merged: list[tuple[float, float]] = [valid[0]]
    for start, end in valid[1:]:
        prev_start, prev_end = merged[-1]
        if start <= prev_end:
            merged[-1] = (prev_start, max(prev_end, end))
        else:
            merged.append((start, end))
    return merged


def compute_slowmo_windows(
    events: Mapping[int, Events],
    event_keys: Sequence[int],
    *,
    pre_sec: float = DEFAULT_SLOWMO_PRE_SEC,
    post_sec: float = DEFAULT_SLOWMO_POST_SEC,
) -> list[tuple[float, float]]:
    """Extracts merged ``[t - pre_sec, t + post_sec]`` slow-motion windows around frags."""
    if not event_keys:
        return []
    t_min = float(event_keys[0])
    t_max = float(event_keys[-1])
    if t_max <= t_min:
        return []

    raw: list[tuple[float, float]] = []
    for k in event_keys:
        evt = events.get(k)
        if evt is not None and evt.evt_frag:
            w_start = max(t_min, float(k) - float(pre_sec))
            w_end = min(t_max, float(k) + float(post_sec))
            if w_end > w_start:
                raw.append((w_start, w_end))
    return merge_time_windows(raw)


def _battle_time_to_cum(
    t: float, event_keys: list[int], cum: list[int]
) -> float:
    if not event_keys:
        return 0.0
    if t <= event_keys[0]:
        return 0.0
    if t >= event_keys[-1]:
        return float(cum[-1])
    idx = bisect_right(event_keys, t) - 1
    idx = max(0, min(len(event_keys) - 2, idx))
    k0, k1 = event_keys[idx], event_keys[idx + 1]
    span = max(1.0, float(k1 - k0))
    frac = max(0.0, min(1.0, (t - k0) / span))
    return float(cum[idx]) + frac * float(cum[idx + 1] - cum[idx])


def _map_windows_to_cum(
    slowmo_windows: Sequence[tuple[float, float]],
    event_keys: list[int],
    cum: list[int],
) -> list[tuple[float, float]]:
    mapped = [
        (
            _battle_time_to_cum(float(ws), event_keys, cum),
            _battle_time_to_cum(float(we), event_keys, cum),
        )
        for ws, we in slowmo_windows
    ]
    return merge_time_windows(mapped)


def _instantaneous_speed(
    cum_t: float,
    base_speed: float,
    cum_windows: list[tuple[float, float]],
    slowmo_factor: float,
    ease_sec: float,
) -> float:
    """Computes smooth instantaneous playback speed using Cosine Ease-In/Out ramps."""
    max_w = 0.0
    for w0, w1 in cum_windows:
        if w0 <= cum_t <= w1:
            max_w = 1.0
            break
        if ease_sec > 0.0:
            dist = (w0 - cum_t) if cum_t < w0 else (cum_t - w1)
            if dist < ease_sec:
                u = dist / ease_sec
                w = 0.5 * (1.0 + cos(pi * u))
                if w > max_w:
                    max_w = w
    eff_factor = 1.0 - (1.0 - slowmo_factor) * max_w
    return max(1e-4, base_speed * eff_factor)


def _build_variable_timeline_steps(
    total_dt: int,
    fps: int,
    base_speed: float,
    cum_windows: list[tuple[float, float]],
    slowmo_factor: float,
    ease_sec: float,
) -> list[tuple[float, float]]:
    """Integrates variable-speed frame timestamps ``(source_time, frame_delta)``."""
    steps: list[tuple[float, float]] = []
    source_time = 0.0
    total_f = float(total_dt)
    eps = 1e-9

    while source_time < total_f - eps:
        s0 = _instantaneous_speed(
            source_time, base_speed, cum_windows, slowmo_factor, ease_sec
        )
        mid_t = min(total_f, source_time + 0.5 * s0 / fps)
        s_mid = _instantaneous_speed(
            mid_t, base_speed, cum_windows, slowmo_factor, ease_sec
        )
        raw_step = s_mid / fps
        frame_delta = min(total_f - source_time, raw_step)
        if frame_delta <= 0.0:
            break
        steps.append((source_time, frame_delta))
        source_time += raw_step

    return steps


def native_timeline_frame_count(
    event_keys: list[int],
    fps: int,
    speed: float,
    *,
    slowmo_windows: Sequence[tuple[float, float]] | None = None,
    slowmo_factor: float = 0.33,
    slowmo_ease: float = DEFAULT_SLOWMO_EASE_SEC,
) -> int:
    """Returns exact output frame count for ``native_timeline`` (uniform or slowmo)."""
    if len(event_keys) < 2:
        return 0
    cum = _interval_cumulative_times(event_keys)
    total_dt = cum[-1]
    if slowmo_windows and 0.0 < slowmo_factor < 1.0:
        cum_windows = _map_windows_to_cum(slowmo_windows, event_keys, cum)
        if cum_windows:
            return len(
                _build_variable_timeline_steps(
                    total_dt,
                    fps,
                    float(speed),
                    cum_windows,
                    float(slowmo_factor),
                    max(0.0, float(slowmo_ease)),
                )
            )
    return ceil(total_dt * fps / speed)


def native_timeline(
    event_keys: list[int],
    fps: int,
    speed: float,
    *,
    include_delta: bool = False,
    slowmo_windows: Sequence[tuple[float, float]] | None = None,
    slowmo_factor: float = 0.33,
    slowmo_ease: float = DEFAULT_SLOWMO_EASE_SEC,
) -> Iterator[tuple]:
    """Yields output-rate timeline samples respecting real interval ``dt`` gaps.

    By default yields 5-tuples ``(frame_index, current_key, next_key, alpha, first)``.
    When ``include_delta=True``, yields 6-tuples appending the frame's ``frame_delta``
    in game seconds so projectile/torpedo physics stay exact across non-uniform gaps
    and variable-speed slow-motion kill highlights.
    """
    interval_count = max(0, len(event_keys) - 1)
    if interval_count == 0:
        return

    cum = _interval_cumulative_times(event_keys)
    total_dt = cum[-1]

    cum_windows = (
        _map_windows_to_cum(slowmo_windows, event_keys, cum)
        if slowmo_windows and 0.0 < slowmo_factor < 1.0
        else []
    )

    if cum_windows:
        steps = _build_variable_timeline_steps(
            total_dt,
            fps,
            float(speed),
            cum_windows,
            float(slowmo_factor),
            max(0.0, float(slowmo_ease)),
        )
        previous_interval = -1
        interval = 0
        for frame_index, (source_time, frame_delta) in enumerate(steps):
            while interval + 1 < interval_count and source_time >= cum[interval + 1]:
                interval += 1

            dt = cum[interval + 1] - cum[interval]
            alpha = max(0.0, min(1.0, (source_time - cum[interval]) / dt))
            first_in_interval = interval != previous_interval
            previous_interval = interval

            if include_delta:
                yield (
                    frame_index,
                    event_keys[interval],
                    event_keys[interval + 1],
                    alpha,
                    first_in_interval,
                    frame_delta,
                )
            else:
                yield (
                    frame_index,
                    event_keys[interval],
                    event_keys[interval + 1],
                    alpha,
                    first_in_interval,
                )
        return

    frame_count = ceil(total_dt * fps / speed)
    previous_interval = -1
    interval = 0

    for frame_index in range(frame_count):
        source_time = (frame_index * speed) / fps
        while interval + 1 < interval_count and source_time >= cum[interval + 1]:
            interval += 1

        dt = cum[interval + 1] - cum[interval]
        alpha = max(0.0, min(1.0, (source_time - cum[interval]) / dt))
        first_in_interval = interval != previous_interval
        previous_interval = interval

        if include_delta:
            next_time = min(float(total_dt), ((frame_index + 1) * speed) / fps)
            frame_delta = max(0.0, next_time - source_time)
            yield (
                frame_index,
                event_keys[interval],
                event_keys[interval + 1],
                alpha,
                first_in_interval,
                frame_delta,
            )
        else:
            yield (
                frame_index,
                event_keys[interval],
                event_keys[interval + 1],
                alpha,
                first_in_interval,
            )


def _lerp(a: float, b: float, alpha: float) -> float:
    return a + (b - a) * alpha


def _interpolate_vehicle(
    a: Vehicle, b: Vehicle, alpha: float, dt: float = 1.0
) -> Vehicle:
    if (
        a.player_id != b.player_id
        or a.vehicle_id != b.vehicle_id
        or not a.is_alive
        or not a.is_visible
        or not b.is_visible
    ):
        return a

    max_dist = VEHICLE_MAX_SPEED_BW_PER_SEC * max(1.0, float(dt))
    if hypot(b.x - a.x, b.y - a.y) > max_dist:
        return a

    yaw_delta = (b.yaw - a.yaw + 180) % 360 - 180
    return a._replace(
        x=_lerp(a.x, b.x, alpha),
        y=_lerp(a.y, b.y, alpha),
        yaw=a.yaw + yaw_delta * alpha,
    )


def _interpolate_plane(
    a: Plane, b: Plane, alpha: float, dt: float = 1.0
) -> Plane:
    if (
        a.plane_id != b.plane_id
        or a.owner_id != b.owner_id
        or a.params_id != b.params_id
    ):
        return a

    max_dist = PLANE_MAX_SPEED_BW_PER_SEC * max(1.0, float(dt))
    if hypot(b.position[0] - a.position[0], b.position[1] - a.position[1]) > max_dist:
        return a

    return a._replace(
        position=(
            _lerp(a.position[0], b.position[0], alpha),
            _lerp(a.position[1], b.position[1], alpha),
        )
    )


def interpolate_events(
    current: Events,
    following: Events,
    alpha: float,
    include_transients: bool,
    dt: float = 1.0,
) -> Events:
    vehicles = {
        vehicle_id: _interpolate_vehicle(
            vehicle, following.evt_vehicle[vehicle_id], alpha, dt=dt
        )
        if vehicle_id in following.evt_vehicle
        else vehicle
        for vehicle_id, vehicle in current.evt_vehicle.items()
    }
    planes = {
        plane_id: _interpolate_plane(
            plane, following.evt_plane[plane_id], alpha, dt=dt
        )
        if plane_id in following.evt_plane
        else plane
        for plane_id, plane in current.evt_plane.items()
    }
    values = {"evt_vehicle": vehicles, "evt_plane": planes, "last_frame": False}
    if not include_transients:
        values.update(TRANSIENT_FIELDS)
    return current._replace(**values)
