#!/usr/bin/env python
"""Reconstruct per-player direct/fire/flood/ram/AoI damage using instance-scoped hooks."""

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


def calc_all_players(replay_path: str) -> dict:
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
    order = {"burn": 0, "direct": 1, "hp": 2, "death": 3}
    all_events.sort(key=lambda x: (x[0], order.get(x[1], 4)))

    # Step 1: Attribute fire ignitions
    burn_intervals: list[dict] = []
    cur_burn: dict[int, dict] = defaultdict(lambda: {"flags": 0, "start_t": 0.0, "attacker": None})

    for t, etype, vid, data in all_events:
        if etype != "burn":
            continue
        old_f = cur_burn[vid]["flags"]
        new_f = data
        if new_f > old_f:
            candidates = [
                (abs(item[0] - t), item[3][0], item[3][1])
                for item in all_events
                if item[1] == "direct" and item[2] == vid and abs(item[0] - t) <= 2.5
            ]
            candidates.sort(key=lambda x: x[0])
            att = candidates[0][1] if candidates else None
            if old_f > 0:
                burn_intervals.append(
                    {
                        "vid": vid,
                        "start_t": cur_burn[vid]["start_t"],
                        "end_t": t,
                        "attacker": cur_burn[vid]["attacker"],
                        "flags": old_f,
                    }
                )
            cur_burn[vid] = {"flags": new_f, "start_t": t, "attacker": att}
        elif new_f < old_f:
            if old_f > 0:
                burn_intervals.append(
                    {
                        "vid": vid,
                        "start_t": cur_burn[vid]["start_t"],
                        "end_t": t,
                        "attacker": cur_burn[vid]["attacker"],
                        "flags": old_f,
                    }
                )
            cur_burn[vid] = {"flags": new_f, "start_t": t, "attacker": None}

    for vid, st in cur_burn.items():
        if st["flags"] > 0:
            burn_intervals.append(
                {
                    "vid": vid,
                    "start_t": st["start_t"],
                    "end_t": 9999.0,
                    "attacker": st["attacker"],
                    "flags": st["flags"],
                }
            )

    # Step 2: Deaths
    death_info = {}
    for t, etype, vid, data in all_events:
        if etype == "death":
            fragger, dtype, dname = data
            death_info[vid] = {"time": t, "fragger": fragger, "dtype": dtype, "dname": dname}

    # Step 3: Damage accounting
    damage_dealt: dict[int, dict[str, float]] = defaultdict(
        lambda: {"direct": 0.0, "fire": 0.0, "flood": 0.0, "ram": 0.0, "unspotted_death": 0.0}
    )

    for _t, etype, _vid, data in all_events:
        if etype == "direct":
            att_id, dmg = data
            damage_dealt[att_id]["direct"] += dmg

    for p in players.values():
        vid = p.ship_id
        cur_h = float(p.max_health)
        is_flood_death = vid in death_info and death_info[vid]["dtype"] == 9
        v_events = [ev for ev in all_events if ev[2] == vid]

        for t, etype, _, data in v_events:
            if etype != "hp":
                continue
            if cur_h > data:
                drop = cur_h - data
                recent_direct = [
                    ev
                    for ev in all_events
                    if ev[1] == "direct" and ev[2] == vid and abs(ev[0] - t) <= 1.2
                ]
                if data == 0.0 and vid in death_info and abs(death_info[vid]["time"] - t) <= 2.0:
                    d_item = death_info[vid]
                    killer = d_item["fragger"]
                    dtype = d_item["dtype"]
                    if dtype == 7:
                        damage_dealt[killer]["ram"] += drop
                    elif dtype == 9:
                        damage_dealt[killer]["flood"] += drop
                    elif dtype == 6:
                        damage_dealt[killer]["fire"] += drop
                    else:
                        dir_sum = sum(ev[3][1] for ev in recent_direct)
                        unaccounted = max(0.0, drop - dir_sum)
                        if unaccounted > 500.0:
                            damage_dealt[killer]["unspotted_death"] += unaccounted
                else:
                    active_burn = [
                        b
                        for b in burn_intervals
                        if b["vid"] == vid and b["start_t"] <= t <= b["end_t"]
                    ]
                    if active_burn and not recent_direct:
                        att = active_burn[0]["attacker"]
                        if att:
                            damage_dealt[att]["fire"] += drop
                    elif is_flood_death and not recent_direct:
                        damage_dealt[death_info[vid]["fragger"]]["flood"] += drop
            cur_h = data

    print(f"=== CORRECTED DAMAGE DEALT SUMMARY ({len(players)} PLAYERS) ===")
    print(
        f"{'Team':4s} | {'ShipID':8s} | {'Player Name':20s} | {'Direct':10s} | "
        f"{'Fire DoT':9s} | {'Flood DoT':9s} | {'Ramming':9s} | "
        f"{'AoI/Unspot':10s} | {'Total Damage':12s}"
    )
    print("-" * 115)
    for p in sorted(players.values(), key=lambda x: (x.team_id, x.ship_id)):
        vid = p.ship_id
        d = damage_dealt[vid]
        tot = d["direct"] + d["fire"] + d["flood"] + d["ram"] + d["unspotted_death"]
        print(
            f"{p.team_id:4d} | {vid:8d} | {p.name[:20]:20s} | {d['direct']:10.1f} | "
            f"{d['fire']:9.1f} | {d['flood']:9.1f} | {d['ram']:9.1f} | "
            f"{d['unspotted_death']:10.1f} | {tot:12.1f}"
        )

    return {"events_count": len(all_events), "damage_dealt": dict(damage_dealt)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Reconstruct damage dealt across all players")
    parser.add_argument("replay", help="Path to .wowsreplay file")
    args = parser.parse_args(argv)
    calc_all_players(args.replay)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
