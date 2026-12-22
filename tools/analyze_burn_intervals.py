#!/usr/bin/env python
"""Inspect per-ship burning intervals using instance-scoped Wave 1 hooks."""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from pathlib import Path

SRC_DIR = str(Path(__file__).resolve().parent.parent / "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from replay_parser import ReplayParser  # noqa: E402
from replay_unpack.clients.wows.constants import DEATH_TYPES  # noqa: E402
from replay_unpack.core.entity import SubscriptionRegistry  # noqa: E402


def analyze_burn_intervals(replay_path: str) -> dict:
    clock = {"duration": 0, "t": 0.0}
    all_burn_events: dict[int, list[tuple[float, int]]] = defaultdict(list)
    all_hp_events: dict[int, list[tuple[float, float]]] = defaultdict(list)
    all_dmg_events: list[tuple[float, int, int, float]] = []
    all_deaths: list[tuple[float, int, int, int, str]] = []

    def register_hooks(reg: SubscriptionRegistry) -> None:
        def on_duration(_ent, dur):
            clock["duration"] = int(dur)

        def on_time_left(_ent, tl):
            clock["t"] = float(max(0, clock["duration"] - int(tl)))

        def on_burn(v, f):
            all_burn_events[v.id].append((clock["t"], int(f)))

        def on_hp(v, h):
            all_hp_events[v.id].append((clock["t"], float(h)))

        def on_dmg(v, d):
            for item in d:
                all_dmg_events.append((clock["t"], v.id, item["vehicleID"], float(item["damage"])))

        def on_death(_a, k, f, d):
            all_deaths.append((clock["t"], k, f, d, DEATH_TYPES.get(d, {}).get("name", str(d))))

        reg.subscribe_property_change("BattleLogic", "duration", on_duration)
        reg.subscribe_property_change("BattleLogic", "timeLeft", on_time_left)
        reg.subscribe_property_change("Vehicle", "burningFlags", on_burn)
        reg.subscribe_property_change("Vehicle", "health", on_hp)
        reg.subscribe_method_call("Vehicle", "receiveDamagesOnShip", on_dmg)
        reg.subscribe_method_call("Avatar", "receiveVehicleDeath", on_death)

    with open(replay_path, "rb") as f:
        info = ReplayParser(f, hooks=register_hooks).get_info()

    players = info["hidden"]["replay_data"].player_info
    intervals_by_ship: dict[int, list[tuple[float, float, int]]] = {}

    print("=== BURNING INTERVALS ===")
    for p in sorted(players.values(), key=lambda x: x.ship_id):
        vid = p.ship_id
        b_list = all_burn_events[vid]
        if not b_list:
            continue
        print(f"Ship {vid} ({p.name}, {p.ship_params_id}): {len(b_list)} burn flag changes")
        intervals: list[tuple[float, float, int]] = []
        cur_flags = 0
        start_t = 0.0
        for t, flg in b_list:
            if cur_flags == 0 and flg > 0:
                start_t = t
                cur_flags = flg
            elif cur_flags > 0 and flg == 0:
                intervals.append((start_t, t, cur_flags))
                cur_flags = 0
            elif cur_flags > 0 and flg > 0:
                intervals.append((start_t, t, cur_flags))
                start_t = t
                cur_flags = flg
        if cur_flags > 0:
            intervals.append((start_t, max(clock["t"], start_t), cur_flags))
        intervals_by_ship[vid] = intervals
        for s, e, flg in intervals:
            print(f"    t={s:.1f}s - {e:.1f}s: flags={bin(flg)} (duration {e - s:.1f}s)")

    return {
        "burn_events": sum(len(v) for v in all_burn_events.values()),
        "intervals_by_ship": intervals_by_ship,
        "deaths": all_deaths,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Analyze ship burning intervals in a replay")
    parser.add_argument("replay", help="Path to .wowsreplay file")
    args = parser.parse_args(argv)
    analyze_burn_intervals(args.replay)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
