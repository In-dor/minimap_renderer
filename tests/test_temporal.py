import pytest

from renderer.data import Events, Plane, Vehicle
from renderer.temporal import (
    interpolate_events,
    native_timeline,
    native_timeline_frame_count,
)


def vehicle(
    vehicle_id=1,
    x=0,
    y=0,
    yaw=0,
    is_visible=True,
    is_alive=True,
    not_in_range=False,
):
    return Vehicle(
        player_id=vehicle_id,
        vehicle_id=vehicle_id,
        health=100,
        is_alive=is_alive,
        x=x,
        y=y,
        yaw=yaw,
        relation=0,
        is_visible=is_visible,
        not_in_range=not_in_range,
        visibility_flag=0,
        burn_flags=0,
        consumables_state={},
    )


def event(vehicle_value, plane_value=None, **overrides):
    values = dict(
        time_left=100,
        evt_vehicle={vehicle_value.vehicle_id: vehicle_value},
        evt_building={},
        evt_plane={} if plane_value is None else {plane_value.plane_id: plane_value},
        evt_ward={},
        evt_smoke={},
        evt_shot=["shot"],
        evt_torpedo={1: "torpedo"},
        evt_hits=[1],
        evt_consumable={1: ["consumable"]},
        evt_control={},
        evt_score={},
        evt_damage_maps={},
        evt_frag=["frag"],
        evt_ribbon={},
        evt_achievement={},
        evt_times_to_win=None,
        evt_chat=["chat"],
        evt_acoustic_torpedo={1: "acoustic"},
    )
    values.update(overrides)
    return Events(**values)


def test_native_timeline_emits_output_rate_samples():
    samples = list(native_timeline([10, 11, 12], fps=60, speed=15))

    assert len(samples) == 8
    assert samples[:4] == [
        (0, 10, 11, 0.0, True),
        (1, 10, 11, 0.25, False),
        (2, 10, 11, 0.5, False),
        (3, 10, 11, 0.75, False),
    ]
    assert samples[4] == (4, 11, 12, 0.0, True)


def test_native_timeline_allocates_frames_by_real_dt_gap_and_emits_delta():
    keys = [10, 18, 19]  # dt=8s gap followed by dt=1s (total 9s)
    assert native_timeline_frame_count(keys, fps=60, speed=15) == 36
    samples = list(native_timeline(keys, fps=60, speed=15, include_delta=True))
    assert len(samples) == 36

    gap_samples = [s for s in samples if s[1] == 10 and s[2] == 18]
    tail_samples = [s for s in samples if s[1] == 18 and s[2] == 19]
    assert len(gap_samples) == 32
    assert len(tail_samples) == 4
    assert gap_samples[0] == (0, 10, 18, 0.0, True, 0.25)
    assert gap_samples[16][3] == pytest.approx(0.5)
    assert tail_samples[0] == (32, 18, 19, 0.0, True, 0.25)
    assert sum(s[5] for s in samples) == pytest.approx(9.0)


def test_interpolates_vehicle_position_and_shortest_yaw():
    current = event(vehicle(x=10, y=20, yaw=170))
    following = event(vehicle(x=20, y=40, yaw=-170))

    result = interpolate_events(current, following, 0.5, True)

    sampled = result.evt_vehicle[1]
    assert sampled.x == 15
    assert sampled.y == 30
    assert sampled.yaw == 180


def test_does_not_interpolate_visibility_transition():
    current = event(vehicle(x=10, is_visible=True))
    following = event(vehicle(x=20, is_visible=False))

    result = interpolate_events(current, following, 0.75, True)

    assert result.evt_vehicle[1] == current.evt_vehicle[1]


def test_vehicle_interpolates_not_in_range_and_sinking_glide_with_teleport_guard():
    # not_in_range transition still interpolates
    r_range = interpolate_events(
        event(vehicle(x=0, y=0, not_in_range=False)),
        event(vehicle(x=20, y=0, not_in_range=True)),
        0.5,
        True,
    )
    assert r_range.evt_vehicle[1].x == 10

    # is_alive True -> False allows smooth sinking glide
    r_sink = interpolate_events(
        event(vehicle(x=0, y=0, is_alive=True)),
        event(vehicle(x=20, y=0, is_alive=False)),
        0.5,
        True,
    )
    assert r_sink.evt_vehicle[1].x == 10
    assert r_sink.evt_vehicle[1].is_alive is True

    # Already-dead ships do not move
    r_dead = interpolate_events(
        event(vehicle(x=0, y=0, is_alive=False)),
        event(vehicle(x=20, y=0, is_alive=False)),
        0.5,
        True,
    )
    assert r_dead.evt_vehicle[1].x == 0

    # Teleport guard (> 40 * dt BW) suppresses jump at dt=1, permits at dt=2
    r_tp = interpolate_events(
        event(vehicle(x=0, y=0)),
        event(vehicle(x=50, y=0)),
        0.5,
        True,
        dt=1.0,
    )
    assert r_tp.evt_vehicle[1].x == 0

    r_dt2 = interpolate_events(
        event(vehicle(x=0, y=0)),
        event(vehicle(x=50, y=0)),
        0.5,
        True,
        dt=2.0,
    )
    assert r_dt2.evt_vehicle[1].x == 25


def test_interpolates_matching_plane_and_clears_repeated_transients():
    current_plane = Plane(1, 1, 2, 3, 0, 1, 0, (10, 20))
    # purpose & departures change during drop/return must still interpolate smoothly
    following_plane = current_plane._replace(
        purpose=1, departures=2, position=(30, 60)
    )

    result = interpolate_events(
        event(vehicle(), current_plane),
        event(vehicle(), following_plane),
        0.5,
        include_transients=False,
    )

    assert result.evt_plane[1].position == (20, 40)
    assert result.evt_shot == []
    assert result.evt_torpedo == {}
    assert result.evt_frag == []
    assert result.evt_chat == []

    # Plane teleport guard (> 120 * dt BW)
    far_plane = current_plane._replace(position=(200, 20))
    blocked = interpolate_events(
        event(vehicle(), current_plane),
        event(vehicle(), far_plane),
        0.5,
        include_transients=True,
        dt=1.0,
    )
    assert blocked.evt_plane[1].position == (10, 20)
