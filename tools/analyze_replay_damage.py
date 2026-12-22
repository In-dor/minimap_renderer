#!/usr/bin/env python
"""Inspect hit-location state changes and death events using instance-scoped hooks."""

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


def analyze_replay_damage(replay_path: str) -> dict:
    clock = {"duration": 0, "t": 0.0}
    timeline: list[dict] = []

    def register_hooks(reg: SubscriptionRegistry) -> None:
        def on_duration(_ent, dur):
            clock["duration"] = int(dur)

        def on_time_left(_ent, tl):
            clock["t"] = float(max(0, clock["duration"] - int(tl)))

        def on_dmg(vehicle, damages):
            timeline.append(
                {
                    "time": clock["t"],
                    "type": "direct_damage",
                    "victim": vehicle.id,
                    "damages": damages,
                }
            )

        def on_hl_change(vehicle, hl_id, state_packed):
            timeline.append(
                {
                    "time": clock["t"],
                    "type": "hl_change",
                    "victim": vehicle.id,
                    "hl_id": hl_id,
                    "state_packed": state_packed,
                }
            )

        def on_burning_flags(vehicle, flags):
            timeline.append(
                {
                    "time": clock["t"],
                    "type": "burning_flags",
                    "victim": vehicle.id,
                    "flags": int(flags),
                }
            )

        def on_health(vehicle, health):
            timeline.append(
                {
                    "time": clock["t"],
                    "type": "health",
                    "victim": vehicle.id,
                    "health": float(health),
                }
            )

        def on_regen(vehicle, health):
            timeline.append(
                {
                    "time": clock["t"],
                    "type": "regenerated_health",
                    "victim": vehicle.id,
                    "health": float(health),
                }
            )

        def on_death(_avatar, killed, fragger, dtype):
            timeline.append(
                {
                    "time": clock["t"],
                    "type": "death",
                    "killed": killed,
                    "fragger": fragger,
                    "dtype": dtype,
                    "death_name": DEATH_TYPES.get(dtype, {}).get("name", str(dtype)),
                }
            )

        reg.subscribe_property_change("BattleLogic", "duration", on_duration)
        reg.subscribe_property_change("BattleLogic", "timeLeft", on_time_left)
        reg.subscribe_method_call("Vehicle", "receiveDamagesOnShip", on_dmg)
        reg.subscribe_method_call("Vehicle", "receiveHitLocationStateChange", on_hl_change)
        reg.subscribe_property_change("Vehicle", "burningFlags", on_burning_flags)
        reg.subscribe_property_change("Vehicle", "health", on_health)
        reg.subscribe_property_change("Vehicle", "regeneratedHealth", on_regen)
        reg.subscribe_method_call("Avatar", "receiveVehicleDeath", on_death)

    with open(replay_path, "rb") as f:
        info = ReplayParser(f, hooks=register_hooks).get_info()

    players = info["hidden"]["replay_data"].player_info
    v_names = {p.ship_id: f"{p.name} ({p.ship_id})" for p in players.values()}

    print(f"Total recorded timeline events: {len(timeline)}")

    hl_ids: dict[int, int] = defaultdict(int)
    deaths = []
    for e in timeline:
        if e["type"] == "hl_change":
            hl_ids[e["hl_id"]] += 1
        elif e["type"] == "death":
            deaths.append(e)

    print(f"Hit location IDs encountered: {dict(hl_ids)}")
    print("\n=== DEATH EVENTS ===")
    for e in deaths:
        k_name = v_names.get(e["killed"], str(e["killed"]))
        f_name = v_names.get(e["fragger"], str(e["fragger"]))
        print(
            f"t={e['time']:.1f}s | {k_name} killed by {f_name} "
            f"via {e['death_name']} (type {e['dtype']})"
        )

    return {"timeline_count": len(timeline), "hl_ids": dict(hl_ids), "deaths": deaths}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Analyze replay damage timeline and deaths")
    parser.add_argument("replay", help="Path to .wowsreplay file")
    args = parser.parse_args(argv)
    analyze_replay_damage(args.replay)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
