#!/usr/bin/env python
"""Inspect HP drops without direct damage packets using instance-scoped hooks."""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from pathlib import Path

SRC_DIR = str(Path(__file__).resolve().parent.parent / "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from replay_parser import ReplayParser  # noqa: E402
from replay_unpack.core.entity import SubscriptionRegistry  # noqa: E402


def analyze_drops(replay_path: str, limit: int = 30) -> dict:
    clock = {"duration": 0, "t": 0.0}
    vehicle_states: dict[int, dict] = defaultdict(
        lambda: {"hp": 0.0, "burn_flags": 0, "regen_hp": 0.0}
    )
    hp_drop_events: list[dict] = []
    direct_damages_at_sec: dict[tuple[int, int], list] = defaultdict(list)

    def register_hooks(reg: SubscriptionRegistry) -> None:
        def on_duration(_ent, dur):
            clock["duration"] = int(dur)

        def on_time_left(_ent, tl):
            clock["t"] = float(max(0, clock["duration"] - int(tl)))

        def on_dmg(v, d):
            sec = int(clock["t"])
            for item in d:
                direct_damages_at_sec[(sec, v.id)].append(item)

        def on_burn(v, f):
            vehicle_states[v.id]["burn_flags"] = int(f)

        def on_regen(v, h):
            vehicle_states[v.id]["regen_hp"] = float(h)

        def on_hp(v, h):
            st = vehicle_states[v.id]
            prev_hp = st["hp"]
            val = float(h)
            st["hp"] = val
            if prev_hp > 0 and val < prev_hp:
                drop = prev_hp - val
                sec = int(clock["t"])
                dmgs = []
                for off in (0, -1, 1):
                    k = (sec + off, v.id)
                    if k in direct_damages_at_sec:
                        dmgs.extend(direct_damages_at_sec[k])
                hp_drop_events.append(
                    {
                        "time": clock["t"],
                        "vid": v.id,
                        "prev_hp": prev_hp,
                        "new_hp": val,
                        "drop": drop,
                        "has_direct": len(dmgs) > 0,
                        "dmgs": dmgs,
                        "burn_flags": st["burn_flags"],
                        "regen_hp": st["regen_hp"],
                    }
                )

        reg.subscribe_property_change("BattleLogic", "duration", on_duration)
        reg.subscribe_property_change("BattleLogic", "timeLeft", on_time_left)
        reg.subscribe_method_call("Vehicle", "receiveDamagesOnShip", on_dmg)
        reg.subscribe_property_change("Vehicle", "burningFlags", on_burn)
        reg.subscribe_property_change("Vehicle", "regeneratedHealth", on_regen)
        reg.subscribe_property_change("Vehicle", "health", on_hp)

    with open(replay_path, "rb") as f:
        info = ReplayParser(f, hooks=register_hooks).get_info()

    players = info["hidden"]["replay_data"].player_info
    v_names = {p.ship_id: p.name for p in players.values()}

    non_direct_drops = [e for e in hp_drop_events if not e["has_direct"]]
    burn_drops = [e for e in non_direct_drops if e["burn_flags"] > 0]
    no_burn_drops = [e for e in non_direct_drops if e["burn_flags"] == 0]

    print(f"Total HP drop events: {len(hp_drop_events)}")
    print(f"HP drop events with direct damage: {len(hp_drop_events) - len(non_direct_drops)}")
    print(f"HP drop events WITHOUT direct damage: {len(non_direct_drops)}")
    print(
        f"\nNon-direct drops with burningFlags > 0 (Fire DoT): "
        f"{len(burn_drops)}, total drop: {sum(e['drop'] for e in burn_drops):.1f}"
    )
    print(
        f"Non-direct drops with burningFlags == 0: "
        f"{len(no_burn_drops)}, total drop: {sum(e['drop'] for e in no_burn_drops):.1f}"
    )

    print(f"\nSample non-direct drops with burningFlags == 0 (first {limit}):")
    for e in no_burn_drops[:limit]:
        p_name = v_names.get(e["vid"], str(e["vid"]))
        print(
            f"  t={e['time']:.1f}s | {p_name} ({e['vid']}) lost {e['drop']:.1f} HP "
            f"(from {e['prev_hp']:.1f} to {e['new_hp']:.1f})"
        )

    return {
        "total_drops": len(hp_drop_events),
        "burn_drops": len(burn_drops),
        "no_burn_drops": len(no_burn_drops),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Analyze non-direct HP drops in a replay")
    parser.add_argument("replay", help="Path to .wowsreplay file")
    parser.add_argument("--limit", type=int, default=30, help="Max sample rows to display")
    args = parser.parse_args(argv)
    analyze_drops(args.replay, limit=args.limit)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
