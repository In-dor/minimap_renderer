#!/usr/bin/env python
"""Inspect special death cases (ramming, flooding, fire) using instance-scoped hooks."""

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


def analyze_cases(replay_path: str, vehicle_id: int | None = None, window: float = 20.0) -> dict:
    clock = {"duration": 0, "t": 0.0}
    events_by_vehicle: dict[int, list[dict]] = defaultdict(list)
    special_deaths: list[tuple[str, int, float]] = []

    def register_hooks(reg: SubscriptionRegistry) -> None:
        def on_duration(_ent, dur):
            clock["duration"] = int(dur)

        def on_time_left(_ent, tl):
            clock["t"] = float(max(0, clock["duration"] - int(tl)))

        def on_dmg(vehicle, damages):
            events_by_vehicle[vehicle.id].append(
                {"time": clock["t"], "type": "direct_damage", "damages": damages}
            )

        def on_burning_flags(vehicle, flags):
            events_by_vehicle[vehicle.id].append(
                {"time": clock["t"], "type": "burning_flags", "flags": int(flags)}
            )

        def on_health(vehicle, health):
            events_by_vehicle[vehicle.id].append(
                {"time": clock["t"], "type": "health", "health": float(health)}
            )

        def on_regen(vehicle, health):
            events_by_vehicle[vehicle.id].append(
                {"time": clock["t"], "type": "regenerated_health", "health": float(health)}
            )

        def on_death(_avatar, killed, fragger, dtype):
            dname = DEATH_TYPES.get(dtype, {}).get("name", str(dtype))
            events_by_vehicle[killed].append(
                {
                    "time": clock["t"],
                    "type": "death",
                    "fragger": fragger,
                    "dtype": dtype,
                    "name": dname,
                }
            )
            if dtype in (6, 7, 9):  # BURNING, RAM, FLOOD
                special_deaths.append((dname, killed, clock["t"]))

        reg.subscribe_property_change("BattleLogic", "duration", on_duration)
        reg.subscribe_property_change("BattleLogic", "timeLeft", on_time_left)
        reg.subscribe_method_call("Vehicle", "receiveDamagesOnShip", on_dmg)
        reg.subscribe_property_change("Vehicle", "burningFlags", on_burning_flags)
        reg.subscribe_property_change("Vehicle", "health", on_health)
        reg.subscribe_property_change("Vehicle", "regeneratedHealth", on_regen)
        reg.subscribe_method_call("Avatar", "receiveVehicleDeath", on_death)

    with open(replay_path, "rb") as f:
        info = ReplayParser(f, hooks=register_hooks).get_info()

    players = info["hidden"]["replay_data"].player_info
    by_ship_id = {p.ship_id: p for p in players.values()}

    if vehicle_id is not None:
        p_obj = by_ship_id.get(vehicle_id)
        label = f"{p_obj.name} ({vehicle_id})" if p_obj else str(vehicle_id)
        print(f"=== EVENTS FOR {label} ===")
        for ev in events_by_vehicle[vehicle_id]:
            print(f"  t={ev['time']:.2f}s: {ev}")
    elif special_deaths:
        for dname, vid, dt in special_deaths:
            p_obj = by_ship_id.get(vid)
            label = (
                f"{p_obj.name} (ship_id {vid}, max_hp {p_obj.max_health})"
                if p_obj
                else str(vid)
            )
            print(f"\n=== CASE: {dname} ({label}) around t={dt:.1f}s ===")
            for ev in events_by_vehicle[vid]:
                if dt - window <= ev["time"] <= dt + 5.0:
                    print(f"  t={ev['time']:.2f}s: {ev}")
    else:
        print("No RAM/FLOOD/BURNING special deaths recorded in this replay.")

    return {
        "total_events": sum(len(v) for v in events_by_vehicle.values()),
        "special_deaths": special_deaths,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Inspect special death cases (RAM/FLOOD/FIRE)")
    parser.add_argument("replay", help="Path to .wowsreplay file")
    parser.add_argument(
        "--vehicle-id", type=int, default=None, help="Inspect a specific vehicle ID"
    )
    parser.add_argument(
        "--window", type=float, default=20.0, help="Seconds before death to display"
    )
    args = parser.parse_args(argv)
    analyze_cases(args.replay, vehicle_id=args.vehicle_id, window=args.window)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
