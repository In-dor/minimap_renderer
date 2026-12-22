from math import ceil, hypot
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
}

VEHICLE_MAX_SPEED_BW_PER_SEC = 40.0
PLANE_MAX_SPEED_BW_PER_SEC = 120.0


def _interval_cumulative_times(event_keys: list[int]) -> list[int]:
    cum = [0]
    for i in range(len(event_keys) - 1):
        dt = max(1, int(event_keys[i + 1] - event_keys[i]))
        cum.append(cum[-1] + dt)
    return cum


def native_timeline_frame_count(
    event_keys: list[int], fps: int, speed: float
) -> int:
    """Returns exact output frame count for ``native_timeline`` using real dt gaps."""
    if len(event_keys) < 2:
        return 0
    total_dt = _interval_cumulative_times(event_keys)[-1]
    return ceil(total_dt * fps / speed)


def native_timeline(
    event_keys: list[int],
    fps: int,
    speed: float,
    *,
    include_delta: bool = False,
) -> Iterator[tuple]:
    """Yields output-rate timeline samples respecting real interval ``dt`` gaps.

    By default yields 5-tuples ``(frame_index, current_key, next_key, alpha, first)``.
    When ``include_delta=True``, yields 6-tuples appending the frame's ``frame_delta``
    in game seconds so projectile/torpedo physics stay exact across non-uniform gaps.
    """
    interval_count = max(0, len(event_keys) - 1)
    if interval_count == 0:
        return

    cum = _interval_cumulative_times(event_keys)
    total_dt = cum[-1]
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
