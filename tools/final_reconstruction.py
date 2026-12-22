#!/usr/bin/env python
"""Full battlefield damage reconstruction summary using instance-scoped Wave 1 hooks."""

from __future__ import annotations

import argparse
import os
import sys
from collections import defaultdict
from pathlib import Path

SRC_DIR = str(Path(__file__).resolve().parent.parent / "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from renderer.resman import ResourceManager  # noqa: E402
from replay_parser import ReplayParser  # noqa: E402
from replay_unpack.clients.wows.constants import DEATH_TYPES  # noqa: E402
from replay_unpack.core.entity import SubscriptionRegistry  # noqa: E402


def reconstruct_replay(replay_path: str) -> dict:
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

    hidden = info["hidden"]
    rd = hidden["replay_data"]
    resman = ResourceManager(rd.game_version)
    ships = resman.load_json("ships.json")
    players = rd.player_info
    owner = players.get(rd.owner_id)

    shots_dmg = hidden.get("shots_damage_map", {})
    attacker_direct = {p.ship_id: 0.0 for p in players.values()}
    for _vic, atts in shots_dmg.items():
        for att, dmg in atts.items():
            attacker_direct[att] = attacker_direct.get(att, 0.0) + float(dmg)

    owner_damage_stat = hidden.get("damage_maps", {}).get("Enemy", {})
    owner_official_total = sum(v[1] for v in owner_damage_stat.values())

    order = {"burn": 0, "direct": 1, "hp": 2, "death": 3}
    all_events.sort(key=lambda x: (x[0], order.get(x[1], 4)))

    death_dict = {}
    for t, etype, vid, data in all_events:
        if etype == "death":
            death_dict[vid] = (t, data[0], data[1])

    ramming_dmg: dict[int, float] = defaultdict(float)
    flood_dmg: dict[int, float] = defaultdict(float)
    fire_dmg: dict[int, float] = defaultdict(float)
    fog_kill_dmg: dict[int, float] = defaultdict(float)

    for p in players.values():
        vid = p.ship_id
        if vid not in death_dict:
            continue
        dt, killer, dtype = death_dict[vid]
        prev_hp = float(p.max_health)
        last_drop = 0.0
        for t, etype, ev_vid, data in all_events:
            if ev_vid != vid or etype != "hp":
                continue
            if data == 0.0 and abs(t - dt) <= 2.5 and prev_hp > 0:
                last_drop = prev_hp
            prev_hp = data
        if last_drop <= 0:
            continue
        if dtype == 7:
            ramming_dmg[killer] += last_drop
        elif dtype == 9:
            flood_dmg[killer] += last_drop
        elif dtype == 6:
            fire_dmg[killer] += last_drop
        else:
            near_direct = sum(
                ev[3][1]
                for ev in all_events
                if ev[1] == "direct" and ev[2] == vid and abs(ev[0] - dt) <= 2.0
            )
            if last_drop - near_direct > 500.0:
                fog_kill_dmg[killer] += last_drop - near_direct

    results = []
    for p in sorted(
        players.values(), key=lambda x: (x.team_id, -attacker_direct.get(x.ship_id, 0.0))
    ):
        vid = p.ship_id
        ship_info = ships.get(p.ship_params_id, {})
        d_raw = attacker_direct.get(vid, 0.0)
        d_ram = ramming_dmg.get(vid, 0.0)
        d_fld = flood_dmg.get(vid, 0.0)
        d_fire = fire_dmg.get(vid, 0.0)
        d_fog = fog_kill_dmg.get(vid, 0.0)
        d_corrected = d_raw + d_ram + d_fld + d_fire + d_fog
        results.append(
            {
                "team": p.team_id,
                "vid": vid,
                "name": p.name,
                "ship": ship_info.get("name", "Unknown"),
                "raw_direct": d_raw,
                "ramming": d_ram,
                "flooding": d_fld,
                "fire_kill": d_fire,
                "fog_kill": d_fog,
                "corrected": d_corrected,
                "delta": d_corrected - d_raw,
                "is_recorder": owner is not None and vid == owner.ship_id,
            }
        )

    owner_name = owner.name if owner else "Unknown"
    owner_ship = ships.get(owner.ship_params_id, {}).get("name", "Unknown") if owner else "Unknown"
    print("=" * 140)
    print("WORLD OF WARSHIPS REPLAY FULL DAMAGE RECONSTRUCTION")
    print(f"Replay: {os.path.basename(replay_path)}")
    print(
        f"Recording Player: {owner_name} ({owner_ship}) | "
        f"Official Server Damage: {owner_official_total:,.1f}"
    )
    print("=" * 140)
    header = (
        f"{'Team':4s} | {'Player Name':18s} | {'Ship':14s} | {'Raw Direct':11s} | "
        f"{'Ramming':9s} | {'Flood':10s} | {'Fire':10s} | {'Fog Kill':10s} | "
        f"{'Corrected':11s} | {'Delta':9s}"
    )
    print(header)
    print("-" * len(header))
    for r in results:
        mark = "*" if r["is_recorder"] else " "
        print(
            f"{r['team']:4d} | {mark}{r['name'][:17]:17s} | {r['ship'][:14]:14s} | "
            f"{r['raw_direct']:11.1f} | {r['ramming']:9.1f} | {r['flooding']:10.1f} | "
            f"{r['fire_kill']:10.1f} | {r['fog_kill']:10.1f} | "
            f"{r['corrected']:11.1f} | {r['delta']:+9.1f}"
        )
    print("-" * len(header))
    return {"events_count": len(all_events), "results": results}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Full damage reconstruction table for a replay")
    parser.add_argument("replay", help="Path to .wowsreplay file")
    args = parser.parse_args(argv)
    reconstruct_replay(args.replay)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
