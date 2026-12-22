#!/usr/bin/env python
"""Inspect per-ship HP loss breakdown vs direct damage using instance-scoped hooks."""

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


def analyze_breakdown(replay_path: str) -> dict:
    clock = {"duration": 0, "t": 0.0}
    vehicle_history: dict[int, list[tuple[float, str, float]]] = defaultdict(list)
    direct_damages: dict[int, list[tuple[float, int, float]]] = defaultdict(list)
    deaths: list[tuple[float, int, int, int, str]] = []

    def register_hooks(reg: SubscriptionRegistry) -> None:
        def on_duration(_ent, dur):
            clock["duration"] = int(dur)

        def on_time_left(_ent, tl):
            clock["t"] = float(max(0, clock["duration"] - int(tl)))

        def on_hp(v, h):
            vehicle_history[v.id].append((clock["t"], "hp", float(h)))

        def on_burn(v, f):
            vehicle_history[v.id].append((clock["t"], "burn", int(f)))

        def on_regen(v, h):
            vehicle_history[v.id].append((clock["t"], "regen", float(h)))

        def on_dmg(v, d):
            for item in d:
                direct_damages[v.id].append((clock["t"], item["vehicleID"], float(item["damage"])))

        def on_death(_a, k, f, d):
            deaths.append((clock["t"], k, f, d, DEATH_TYPES.get(d, {}).get("name", str(d))))

        reg.subscribe_property_change("BattleLogic", "duration", on_duration)
        reg.subscribe_property_change("BattleLogic", "timeLeft", on_time_left)
        reg.subscribe_property_change("Vehicle", "health", on_hp)
        reg.subscribe_property_change("Vehicle", "burningFlags", on_burn)
        reg.subscribe_property_change("Vehicle", "regeneratedHealth", on_regen)
        reg.subscribe_method_call("Vehicle", "receiveDamagesOnShip", on_dmg)
        reg.subscribe_method_call("Avatar", "receiveVehicleDeath", on_death)

    with open(replay_path, "rb") as f:
        info = ReplayParser(f, hooks=register_hooks).get_info()

    players = info["hidden"]["replay_data"].player_info
    summary = {}
    print("=== DETAILED SHIP HP BREAKDOWN ===")
    for p in sorted(players.values(), key=lambda x: (x.team_id, x.ship_id)):
        vid = p.ship_id
        mhp = float(p.max_health)
        tot_direct_taken = sum(d[2] for d in direct_damages[vid])

        merged = sorted(vehicle_history[vid], key=lambda x: x[0])
        burn_st = 0
        hp_st = mhp
        fire_drops = 0.0
        non_fire_drops = 0.0

        for _t, kind, val in merged:
            if kind == "burn":
                burn_st = int(val)
            elif kind == "hp":
                if hp_st > val:
                    drop = hp_st - val
                    if burn_st > 0:
                        fire_drops += drop
                    else:
                        non_fire_drops += drop
                hp_st = val

        summary[vid] = {
            "direct_taken": tot_direct_taken,
            "fire_drops": fire_drops,
            "non_fire_drops": non_fire_drops,
        }
        print(f"\n{p.name:20s} ({vid}, Team {p.team_id}) MaxHP={mhp:7.1f}:")
        print(f"  Direct taken:     {tot_direct_taken:9.1f}")
        print(f"  Fire state drops: {fire_drops:9.1f}")
        print(f"  Non-fire drops:   {non_fire_drops:9.1f}")
        print(f"  Total drops:      {fire_drops + non_fire_drops:9.1f}")
        print(f"  Delta vs Direct:  {(fire_drops + non_fire_drops) - tot_direct_taken:9.1f}")

    return {
        "summary": summary,
        "deaths": deaths,
        "history_count": sum(len(v) for v in vehicle_history.values()),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Analyze per-ship HP loss breakdown")
    parser.add_argument("replay", help="Path to .wowsreplay file")
    args = parser.parse_args(argv)
    analyze_breakdown(args.replay)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
