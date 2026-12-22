#!/usr/bin/env python
"""Attribute fire ignitions to attackers using instance-scoped Wave 1 hooks."""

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


def attribute_fires(replay_path: str) -> dict:
    clock = {"duration": 0, "t": 0.0}
    all_events: list[tuple] = []

    def register_hooks(reg: SubscriptionRegistry) -> None:
        def on_duration(_ent, dur):
            clock["duration"] = int(dur)

        def on_time_left(_ent, tl):
            clock["t"] = float(max(0, clock["duration"] - int(tl)))

        def on_hp(v, h):
            all_events.append((clock["t"], "hp", v.id, float(h)))

        def on_burn(v, f):
            all_events.append((clock["t"], "burn", v.id, int(f)))

        def on_dmg(v, d):
            for item in d:
                all_events.append(
                    (clock["t"], "direct", v.id, (item["vehicleID"], float(item["damage"])))
                )

        def on_death(_a, k, f, d):
            all_events.append(
                (clock["t"], "death", k, (f, d, DEATH_TYPES.get(d, {}).get("name", str(d))))
            )

        reg.subscribe_property_change("BattleLogic", "duration", on_duration)
        reg.subscribe_property_change("BattleLogic", "timeLeft", on_time_left)
        reg.subscribe_property_change("Vehicle", "health", on_hp)
        reg.subscribe_property_change("Vehicle", "burningFlags", on_burn)
        reg.subscribe_method_call("Vehicle", "receiveDamagesOnShip", on_dmg)
        reg.subscribe_method_call("Avatar", "receiveVehicleDeath", on_death)

    with open(replay_path, "rb") as f:
        info = ReplayParser(f, hooks=register_hooks).get_info()

    players = info["hidden"]["replay_data"].player_info
    v_names = {p.ship_id: p.name for p in players.values()}

    order = {"burn": 0, "direct": 1, "hp": 2, "death": 3}
    all_events.sort(key=lambda x: (x[0], order.get(x[1], 4)))

    fire_attributions: dict[tuple[int, float], int] = {}
    burn_states: dict[int, int] = defaultdict(int)
    for t, etype, vid, data in all_events:
        if etype != "burn":
            continue
        old_f = burn_states[vid]
        new_f = data
        if new_f > old_f:
            candidates = [
                (abs(item[0] - t), item[3][0], item[3][1])
                for item in all_events
                if item[1] == "direct" and item[2] == vid and abs(item[0] - t) <= 2.5
            ]
            candidates.sort(key=lambda x: x[0])
            if candidates:
                fire_attributions[(vid, t)] = candidates[0][1]
        burn_states[vid] = new_f

    print(f"Total fire ignitions attributed: {len(fire_attributions)}")
    for (vid, t), att in sorted(fire_attributions.items(), key=lambda x: x[0][1]):
        v_n = v_names.get(vid, str(vid))
        a_n = v_names.get(att, str(att))
        print(f"  t={t:6.1f}s | {v_n:18s} fire set by {a_n:18s}")

    return {"events_count": len(all_events), "attributions": fire_attributions}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Attribute fire ignitions to attackers")
    parser.add_argument("replay", help="Path to .wowsreplay file")
    args = parser.parse_args(argv)
    attribute_fires(args.replay)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
