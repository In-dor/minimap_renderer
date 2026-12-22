"""Single-pass replay data extractor for 2.4K battle reports."""

from __future__ import annotations

import math
from bisect import bisect_right
from typing import Any

from renderer import i18n, ui_common
from renderer.const import (
    DEATH_TYPES,
    RIBBON_SOLO_MAP,
    WEAPON_CATEGORY_KEYS,
)
from renderer.const import TIER_ROMAN_REPORT as TIER_ROMAN
from renderer.report.model import (
    GAME_TYPE_NAMES,
    ReportOptions,
    resolve_ids_string,
    resolve_map_title,
    resolve_scenario_title,
)
from renderer.report.post_battle import PostBattleAccessor
from renderer.report.quick_cmd import decode_quick_command
from renderer.report.theme import format_datetime_zh
from renderer.resman import ResourceManager

_TASK_CAT_MAP: dict[Any, int] = {
    1: 1,
    2: 2,
    3: 3,
    "Primary": 1,
    "Secondary": 2,
    "Tertiary": 3,
}

_TASK_STATUS_MAP: dict[Any, int] = {
    0: 0,
    1: 1,
    2: 2,
    3: 3,
    "NotStarted": 0,
    "InProgress": 1,
    "Success": 2,
    "Failure": 3,
}


def _determine_finish_reason(
    victory_type: int,
    winner_team_id: int,
    owner_team_id: int,
    s_ally: int,
    s_enemy: int,
    win_score: int,
    ally_alive: int,
    enemy_alive: int,
    *,
    is_unfinished: bool = False,
    lang: str = i18n.DEFAULT_LANG,
) -> str:
    if is_unfinished or winner_team_id == -2 or (winner_team_id == -1 and victory_type == -1):
        return i18n.t("finish.unfinished", lang)
    if winner_team_id == -1:
        if ally_alive == 0 and enemy_alive == 0:
            return i18n.t("finish.draw_all_sunk", lang)
        if victory_type == 9:
            return i18n.t("finish.draw_time", lang)
        return i18n.t("finish.draw", lang)
    if victory_type in (1, 10):
        if enemy_alive == 0 and ally_alive > 0:
            return i18n.t("finish.enemy_sunk", lang)
        if ally_alive == 0 and enemy_alive > 0:
            return i18n.t("finish.ally_sunk", lang)
        return i18n.t("finish.all_sunk", lang)
    if victory_type == 2:
        return i18n.t("finish.base_captured", lang)
    if victory_type == 9:
        return i18n.t("finish.time_score", lang)
    if victory_type == 11:
        return i18n.t("finish.operation_task", lang)
    if victory_type == 12:
        return i18n.t("finish.score_zero", lang)
    if victory_type == 13:
        return i18n.t("finish.score_reached", lang, win_score=win_score)
    if s_ally >= win_score or s_enemy >= win_score:
        return i18n.t("finish.score_reached", lang, win_score=win_score)
    if enemy_alive == 0 and ally_alive > 0:
        return i18n.t("finish.enemy_sunk", lang)
    if ally_alive == 0 and enemy_alive > 0:
        return i18n.t("finish.ally_sunk", lang)
    return i18n.t("finish.rules", lang)


def _extract_owner_ribbons(
    owner_ribbons_raw: dict[int, int],
    lang: str,
) -> tuple[dict[str, int], dict[str, int], list[dict[str, Any]]]:
    """Aggregates owner ribbons, main-caliber details, and structured penetration breakdown."""
    processed_ribbons: dict[str, int] = {}
    main_caliber_details: dict[str, int] = {}
    pen_counts: dict[str, int] = {
        "citadel": 0,
        "penetration": 0,
        "overpenetration": 0,
        "ricochet": 0,
        "shatter": 0,
        "non_penetration": 0,
    }
    mc_keys = {
        14: "shatter",
        15: "overpenetration",
        16: "ricochet",
        17: "penetration",
        28: "non_penetration",
    }
    if not isinstance(owner_ribbons_raw, dict):
        return processed_ribbons, main_caliber_details, []

    for r_id, count in owner_ribbons_raw.items():
        rid = int(r_id)
        cnt = int(count)
        if cnt <= 0:
            continue
        name: str | None = None
        match rid:
            case 0 | 14 | 15 | 16 | 17 | 28:
                name = "main_caliber"
                pen_key = mc_keys.get(rid)
                if pen_key is not None:
                    pen_counts[pen_key] += cnt
                    mc_type = i18n.t(f"penetration.{pen_key}", lang)
                else:
                    mc_type = i18n.t("penetration.hit", lang)
                main_caliber_details[mc_type] = main_caliber_details.get(mc_type, 0) + cnt
            case 8:
                name = "citadel"
                pen_counts["citadel"] += cnt
            case 24 | 25 | 26 | 30 | 34 | 35:
                name = "rocket"
            case 2 | 20 | 21 | 22 | 23 | 29:
                name = "bomb"
            case 39 | 40 | 41:
                name = "acoustic_hit"
            case 43 | 44:
                name = "dbomb"
            case 45:
                name = "dbomb_mine"
            case _ as solo:
                name = RIBBON_SOLO_MAP.get(solo, f"unknown_{solo}")
        if name:
            processed_ribbons[name] = processed_ribbons.get(name, 0) + cnt

    has_main_hits = processed_ribbons.get("main_caliber", 0) > 0
    pen_order = (
        ("citadel", "penetration", "overpenetration", "ricochet", "shatter", "non_penetration")
        if has_main_hits
        else ()
    )
    main_caliber_penetration = [
        {
            "key": key,
            "label": i18n.t(f"penetration.{key}", lang),
            "count": pen_counts[key],
        }
        for key in pen_order
        if pen_counts[key] > 0
    ]
    return processed_ribbons, main_caliber_details, main_caliber_penetration


def _resolve_ach_code(a_id: Any, achievements_dict: dict[Any, Any]) -> str:
    a_val = (
        achievements_dict.get(a_id)
        or achievements_dict.get(int(a_id))
        or achievements_dict.get(str(a_id))
    )
    if isinstance(a_val, dict):
        return str(a_val.get("name", f"ACH_{a_id}"))
    if isinstance(a_val, str):
        return a_val
    return f"ACH_{a_id}"


def _dedup_achievements(
    raw_ach_map: Any,
    achievements_dict: dict[Any, Any],
) -> list[tuple[int, str, int]]:
    """Deduplicates achievements by achievement code while preserving order and counts."""
    if not isinstance(raw_ach_map, dict):
        return []
    ordered_codes: list[str] = []
    by_code: dict[str, list[Any]] = {}
    for a_id, cnt in raw_ach_map.items():
        count_int = int(cnt)
        if count_int <= 0:
            continue
        ach_code = _resolve_ach_code(a_id, achievements_dict)
        if ach_code not in by_code:
            ordered_codes.append(ach_code)
            by_code[ach_code] = [int(a_id), ach_code, count_int]
        else:
            by_code[ach_code][2] += count_int
    return [(item[0], item[1], item[2]) for code in ordered_codes for item in (by_code[code],)]


def _extract_operation_summary(
    *,
    pb_accessor: PostBattleAccessor,
    hidden_tasks: Any,
    scenario_code: str,
    is_victory: bool,
    lang: str,
) -> dict[str, Any]:
    """Extracts Operation mode tasks, completion stats, and 0..5 star rating.

    Prioritizes ``commonList[14]['tasks']`` (filtering ``showOnHUD == 1 and status != 0``)
    and gracefully falls back to ``hidden['tasks']`` when Packet 0x22 is absent, naturally
    excluding Arms Race (``showOnHUD == 0`` / tertiary-only countdown timers).
    """
    active_raw = pb_accessor.operation_tasks()
    from_post_battle = bool(active_raw)

    if (
        not active_raw
        and isinstance(hidden_tasks, list)
        and "armsrace" not in scenario_code.lower()
    ):
        for ht in hidden_tasks:
            if not isinstance(ht, dict):
                continue
            cat = _TASK_CAT_MAP.get(ht.get("category"), 0)
            st = _TASK_STATUS_MAP.get(ht.get("status"), 0)
            if cat in (1, 2) and st != 0:
                active_raw.append(
                    {
                        "id": str(ht.get("id", "") or ""),
                        "name": str(ht.get("name", "") or ""),
                        "category": cat,
                        "status": st,
                        "currentValue": ht.get("currentValue", 0),
                        "targetValue": ht.get("targetValue", 0),
                        "type": 1 if ht.get("type") == "Digit" else 0,
                        "startTime": 0.0,
                        "closeTime": 0.0,
                        "showOnHUD": 1,
                    }
                )

    tasks: list[dict[str, Any]] = []
    prim_idx = 0
    sec_idx = 0
    for item in active_raw:
        cat = _TASK_CAT_MAP.get(item.get("category"), 0)
        status = _TASK_STATUS_MAP.get(item.get("status"), 0)
        if cat not in (1, 2, 3) or status == 0:
            continue
        tid = str(item.get("id", "") or "").strip()
        tname = str(item.get("name", "") or "").strip()
        lookup_key = tid or tname
        title = i18n.task_name(lookup_key, lang, fallback="") if lookup_key else ""
        if not title:
            if cat == 1:
                prim_idx += 1
                title = f"{i18n.t('report.ops_primary', lang)} #{prim_idx}"
            else:
                sec_idx += 1
                title = f"{i18n.t('report.ops_secondary', lang)} #{sec_idx}"

        cur_raw = item.get("currentValue", 0)
        tgt_raw = item.get("targetValue", 0)
        cur_val = int(round(float(cur_raw))) if isinstance(cur_raw, int | float) else 0
        tgt_val = int(round(float(tgt_raw))) if isinstance(tgt_raw, int | float) else 0
        task_type = item.get("type", 0)
        is_digit = task_type in (1, "Digit") and tgt_val > 0

        start_t = float(item.get("startTime", 0.0) or 0.0)
        close_t = float(item.get("closeTime", 0.0) or 0.0)

        tasks.append(
            {
                "id": tid,
                "name": tname,
                "title": title,
                "category": cat,
                "status": status,
                "completed": status == 2,
                "current_value": cur_val,
                "target_value": tgt_val,
                "show_progress": is_digit,
                "start_time": start_t,
                "close_time": close_t,
            }
        )

    tasks.sort(key=lambda t: (t["category"], t["start_time"], t["id"], t["title"]))
    primary_tasks = [t for t in tasks if t["category"] == 1]
    secondary_tasks = [t for t in tasks if t["category"] == 2]
    primary_done = sum(1 for t in primary_tasks if t["completed"])
    secondary_done = sum(1 for t in secondary_tasks if t["completed"])

    is_operation = bool(tasks) and (bool(primary_tasks) or bool(secondary_tasks))
    stars = min(5, secondary_done) if (is_operation and is_victory) else 0

    return {
        "is_operation": is_operation,
        "from_post_battle": from_post_battle,
        "stars": stars,
        "primary_done": primary_done,
        "primary_total": len(primary_tasks),
        "secondary_done": secondary_done,
        "secondary_total": len(secondary_tasks),
        "tasks": tasks,
    }


def _collect_owner_unique_triggers(
    evt: Any,
    t: int,
    owner_ids: set[int],
    out: list[dict[str, Any]],
) -> None:
    """Reads optional Wave 2C ``evt.evt_unique_triggers`` with zero overhead if absent."""
    raw = getattr(evt, "evt_unique_triggers", ())
    if not raw:
        return
    items = raw.items() if isinstance(raw, dict) else raw
    for entry in items:
        skill_id: Any = None
        actor_id: int | None = None
        if isinstance(entry, tuple | list):
            if len(entry) == 2 and isinstance(raw, dict):
                actor_id = int(entry[0]) if isinstance(entry[0], int) else None
                val = entry[1]
                skill_ids = val if isinstance(val, list | tuple | set) else (val,)
                if actor_id is None or actor_id in owner_ids:
                    for sid in skill_ids:
                        out.append({"time_sec": t, "skill_id": sid})
                continue
            if len(entry) >= 2:
                actor_id = entry[0] if isinstance(entry[0], int) else None
                skill_id = entry[1]
            elif len(entry) == 1:
                skill_id = entry[0]
        elif isinstance(entry, dict):
            actor_id = (
                entry.get("player_id")
                or entry.get("owner_id")
                or entry.get("ship_id")
                or entry.get("avatar_id")
            )
            skill_id = entry.get("uniqueSkillId") or entry.get("skill_id") or entry.get("id")
        else:
            actor_id = (
                getattr(entry, "player_id", None)
                or getattr(entry, "owner_id", None)
                or getattr(entry, "ship_id", None)
            )
            skill_id = (
                getattr(entry, "unique_skill_id", None)
                or getattr(entry, "skill_id", None)
                or entry
            )
        if skill_id is not None and (actor_id is None or actor_id in owner_ids):
            out.append({"time_sec": t, "skill_id": skill_id})


def parse_replay_report(
    replay_path: str,
    replay_info: dict[str, Any] | None = None,
    options: ReportOptions | None = None,
) -> dict[str, Any]:
    """Parses replay (or reuses pre-parsed replay_info) and aggregates battle report data."""
    # Indirect package lookup preserves monkeypatch.setattr(renderer.report, ...) hooks!
    import renderer.report as report_pkg

    opts = options or ReportOptions()
    lang = i18n.normalize_lang(opts.lang)

    if replay_info is None:
        with open(replay_path, "rb") as fp:
            info = report_pkg.ReplayParser(fp).get_info()
    else:
        info = replay_info

    open_meta = info["open"]
    hidden = info["hidden"]
    rd = hidden["replay_data"]
    resman = ResourceManager(rd.game_version)
    ships = resman.load_json("ships.json")
    achievements_dict = resman.load_json("achievements.json")

    players = rd.player_info
    v_to_p = {p.ship_id: p for p in players.values()}
    owner = players[rd.owner_id]

    anonymizer = ui_common.Anonymizer(
        players,
        enabled=opts.anon,
        owner_id=rd.owner_id,
        keep_self=opts.anon_keep_self,
    )

    # Map & game metadata
    map_code = open_meta.get("mapDisplayName", "") or rd.game_map
    map_title = resolve_map_title(map_code, lang)
    scenario_code = open_meta.get("scenario", "")
    scenario_title = resolve_scenario_title(scenario_code, lang)
    game_type_code = open_meta.get("gameType", "")
    game_type_title = i18n.t(
        f"game_type.{game_type_code}",
        lang,
        default=GAME_TYPE_NAMES.get(game_type_code, game_type_code),
    )
    date_time = format_datetime_zh(open_meta.get("dateTime", ""), lang)
    client_version = open_meta.get("clientVersionFromExe", rd.game_version)

    # Pre-map players, localized/anonymized display names, clans, and ship names
    player_ship_name: dict[int, str] = {}
    player_ship_tier: dict[int, str] = {}
    player_display_name: dict[int, str] = {}
    player_clan: dict[int, str] = {}
    for p in players.values():
        s_info = ships.get(p.ship_params_id) or ships.get(str(p.ship_params_id), {})
        s_name = s_info.get("name", "") if isinstance(s_info, dict) else ""
        s_lvl = s_info.get("level", 10) if isinstance(s_info, dict) else 10
        player_ship_name[p.id] = s_name
        player_ship_tier[p.id] = TIER_ROMAN.get(s_lvl, str(s_lvl))
        raw_name = p.name or str(p.id)
        resolved_name = (
            resolve_ids_string(raw_name, lang) if raw_name.startswith("IDS_") else raw_name
        )
        if opts.anon and not p.is_bot:
            player_display_name[p.id] = anonymizer.player_name(p.id, fallback=resolved_name)
        else:
            player_display_name[p.id] = resolved_name
        player_clan[p.id] = anonymizer.clan_tag(p.clan_tag, player_id=p.id)

    dbid_to_player = {p.account_db_id: p for p in players.values() if p.account_db_id}

    # Raw planesCount fallback from BattleController
    raw_players = hidden.get("players", {})
    raw_planes_by_ship: dict[int, int] = {}
    raw_planes_by_dbid: dict[int, int] = {}
    if isinstance(raw_players, dict):
        for rp in raw_players.values():
            if isinstance(rp, dict):
                pc = int(rp.get("planesCount", 0) or 0)
                if rp.get("shipId"):
                    raw_planes_by_ship[int(rp["shipId"])] = pc
                if rp.get("accountDBID"):
                    raw_planes_by_dbid[int(rp["accountDBID"])] = pc

    # Owner ribbons (extracted early so we can detect 0x22 ribbon_base accurately)
    raw_ribbons = hidden.get("ribbons", {})
    owner_ribbons_raw = raw_ribbons.get(rd.owner_avatar_id) or raw_ribbons.get(owner.ship_id, {})
    processed_ribbons, main_caliber_details, main_caliber_penetration = _extract_owner_ribbons(
        owner_ribbons_raw, lang
    )

    # 0. Official post-battle settlement packet (Packet 0x22) via PostBattleAccessor
    if "post_battle" in info:
        post_battle = info["post_battle"]
    else:
        post_battle = report_pkg.extract_post_battle_results(replay_path)
    pb_accessor = PostBattleAccessor(post_battle)
    has_post_battle = pb_accessor.has_players_public_info

    owner_dmg_enemy_pre = hidden.get("damage_maps", {}).get("Enemy", {})
    owner_total_dmg_pre = (
        sum(v[1] for v in owner_dmg_enemy_pre.values()) if owner_dmg_enemy_pre else 0.0
    )
    post_stats_by_dbid, post_stats_by_name, dbid_to_name = pb_accessor.extract_player_stats(
        owner_dbid=owner.account_db_id,
        owner_ribbons_raw=owner_ribbons_raw if isinstance(owner_ribbons_raw, dict) else {},
        owner_total_dmg_pre=owner_total_dmg_pre,
        raw_planes_by_dbid=raw_planes_by_dbid,
        translate_fn=lambda s: resolve_ids_string(s, lang),
    )

    def _safe_name_by_dbid(k_dbid: int, fallback_name: str = "") -> str:
        k_p = dbid_to_player.get(k_dbid)
        if k_p is not None:
            return player_display_name.get(k_p.id, fallback_name)
        if not opts.anon:
            return dbid_to_name.get(k_dbid, fallback_name)
        raw_k = dbid_to_name.get(k_dbid, "")
        if raw_k.startswith(":") and raw_k.endswith(":"):
            return raw_k
        return fallback_name

    # 1. Base direct + visible fire damage from shots_damage_map
    shots_dmg = hidden.get("shots_damage_map", {})
    attacker_damage = {p.ship_id: 0.0 for p in players.values()}
    victim_direct = {p.ship_id: 0.0 for p in players.values()}
    for victim_id, attackers in shots_dmg.items():
        for att_id, dmg in attackers.items():
            attacker_damage[att_id] = attacker_damage.get(att_id, 0.0) + dmg
            victim_direct[victim_id] = victim_direct.get(victim_id, 0.0) + dmg

    # 2. Single pass over timeline events: HP, score, owner dmg, caps, achs, frags, tracks, chat
    hp_last_active: dict[int, float] = {}
    hp_total_drops = {p.ship_id: 0.0 for p in players.values()}
    prev_hp: dict[int, float] = {}
    last_vehicle_alive: dict[int, bool] = {}
    time_keys = sorted(k for k in rd.events.keys() if isinstance(k, int))
    last_t = time_keys[-1] if time_keys else 0

    chat_items: list[dict[str, Any]] = []
    cp_snap_times: list[int] = []
    cp_snap_dicts: list[dict[int, Any]] = []
    prev_cp_rel: dict[int, int] = {}
    cap_flips: list[dict[str, Any]] = []

    map_manifest = None
    try:
        manifest_data = resman.load_json("manifest.json", "spaces")
        map_manifest = manifest_data.get(map_code)
    except Exception:
        pass

    ally_team_id = owner.team_id
    all_allies = [p for p in players.values() if p.team_id == ally_team_id]
    all_enemies = [p for p in players.values() if p.team_id != ally_team_id]

    ship_max_hp: dict[int, float] = {
        p.ship_id: float(max(1, p.max_health or 1)) for p in players.values()
    }
    ally_max_hp = float(sum(ship_max_hp[p.ship_id] for p in all_allies))
    enemy_max_hp = float(sum(ship_max_hp[p.ship_id] for p in all_enemies))
    cur_hp: dict[int, float] = dict(ship_max_hp)
    is_dead_track: dict[int, bool] = {p.ship_id: False for p in players.values()}

    last_known_pos: dict[int, tuple[int, int, int]] = {}  # vid -> (t, x, y)
    owner_track: list[tuple[int, int, int]] = []
    other_tracks_raw: dict[int, list[list[tuple[int, int]]]] = {
        p.ship_id: [] for p in players.values() if p.ship_id != owner.ship_id
    }
    active_seg: dict[int, list[tuple[int, int]]] = {}
    last_seg_t: dict[int, int] = {}

    hp_timeline: list[tuple[int, float, float]] = []
    score_timeline: list[tuple[int, int, int]] = []
    owner_dmg_timeline: list[tuple[int, float]] = []
    owner_ach_events: list[dict[str, Any]] = []
    owner_unique_triggers: list[dict[str, Any]] = []
    hp_frags: list[tuple[int, int, str]] = []
    frag_coords: dict[int, tuple[int, int, int]] = {}  # killed_vid -> (t, x, y)
    owner_sunk_targets: list[dict[str, Any]] = []

    prev_owner_ach_counts: dict[int, int] = {}
    owner_id_set = {rd.owner_id, rd.owner_avatar_id, owner.ship_id}
    running_owner_dmg = 0.0
    last_score_pair = (0, 0)
    has_any_score = False
    max_step_dist_world = 140.0

    for t in time_keys:
        evt = rd.events[t]

        if evt.evt_control:
            cp_snap_times.append(t)
            cp_snap_dicts.append(evt.evt_control)
            for cid, cp in sorted(evt.evt_control.items()):
                if not cp.is_visible:
                    continue
                cur_rel = int(cp.relation)
                if cid in prev_cp_rel and prev_cp_rel[cid] != cur_rel and cur_rel in (0, 1):
                    letter = chr(65 + cid) if 0 <= cid < 26 else str(cid + 1)
                    cap_flips.append(
                        {
                            "time_sec": t,
                            "index": cid,
                            "letter": letter,
                            "relation": cur_rel,
                            "type": int(cp.control_point_type),
                        }
                    )
                prev_cp_rel[cid] = cur_rel

        if evt.evt_score:
            s0 = evt.evt_score[0].score if 0 in evt.evt_score else last_score_pair[0]
            s1 = evt.evt_score[1].score if 1 in evt.evt_score else last_score_pair[1]
            last_score_pair = (int(s0), int(s1))
            has_any_score = True
        if has_any_score:
            score_timeline.append((t, last_score_pair[0], last_score_pair[1]))

        if evt.evt_damage_maps:
            em = evt.evt_damage_maps.get("Enemy")
            if em:
                cur_own_dmg = sum(float(v[1]) for v in em.values())
                if cur_own_dmg > running_owner_dmg:
                    running_owner_dmg = cur_own_dmg
        owner_dmg_timeline.append((t, running_owner_dmg))

        if evt.evt_achievement:
            own_a_frame = (
                evt.evt_achievement.get(rd.owner_id)
                or evt.evt_achievement.get(rd.owner_avatar_id)
                or {}
            )
            if isinstance(own_a_frame, dict):
                for raw_aid, raw_cnt in own_a_frame.items():
                    aid_int = int(raw_aid)
                    cnt_int = int(raw_cnt)
                    prev_c = prev_owner_ach_counts.get(aid_int, 0)
                    if cnt_int > prev_c:
                        ach_code = _resolve_ach_code(aid_int, achievements_dict)
                        owner_ach_events.append(
                            {
                                "time_sec": t,
                                "ach_id": aid_int,
                                "ach_code": ach_code,
                            }
                        )
                        prev_owner_ach_counts[aid_int] = cnt_int

        _collect_owner_unique_triggers(evt, t, owner_id_set, owner_unique_triggers)

        for vid, v in evt.evt_vehicle.items():
            last_vehicle_alive[vid] = bool(v.is_alive)
            if vid not in prev_hp:
                prev_hp[vid] = v.health
            else:
                diff = prev_hp[vid] - v.health
                if diff > 0:
                    hp_total_drops[vid] = hp_total_drops.get(vid, 0.0) + diff
                prev_hp[vid] = v.health
            if v.health > 0:
                hp_last_active[vid] = v.health

            # HP curve update (P1 respawn fix: clear dead flag when v.is_alive returns True)
            if not v.is_alive:
                is_dead_track[vid] = True
                cur_hp[vid] = 0.0
            else:
                if is_dead_track.get(vid, False):
                    is_dead_track[vid] = False
                    cur_hp[vid] = max(
                        0.0, min(float(v.health), ship_max_hp.get(vid, float(v.health)))
                    )
                elif (
                    v.is_visible
                    or v.relation in (-1, 0)
                    or v.health < cur_hp.get(vid, float("inf"))
                ):
                    cur_hp[vid] = max(
                        0.0, min(float(v.health), ship_max_hp.get(vid, float(v.health)))
                    )

            # Trajectory tracking
            valid_pos = v.is_alive and v.is_visible and (v.x != -2500 or v.y != -2500)
            if valid_pos:
                last_known_pos[vid] = (t, int(v.x), int(v.y))
                if vid == owner.ship_id:
                    if not owner_track or owner_track[-1][1] != v.x or owner_track[-1][2] != v.y:
                        owner_track.append((t, int(v.x), int(v.y)))
                elif vid in other_tracks_raw:
                    seg = active_seg.get(vid)
                    prev_t_s = last_seg_t.get(vid, t)
                    if seg:
                        px0, py0 = seg[-1]
                        jump = math.hypot(v.x - px0, v.y - py0)
                        if (t - prev_t_s) > 4 or jump > max_step_dist_world:
                            if len(seg) >= 2:
                                other_tracks_raw[vid].append(seg)
                            seg = [(int(v.x), int(v.y))]
                            active_seg[vid] = seg
                        elif px0 != v.x or py0 != v.y:
                            seg.append((int(v.x), int(v.y)))
                    else:
                        active_seg[vid] = [(int(v.x), int(v.y))]
                    last_seg_t[vid] = t
            else:
                if vid in active_seg:
                    seg = active_seg.pop(vid)
                    if len(seg) >= 2:
                        other_tracks_raw[vid].append(seg)

        # Frags at time t
        if evt.evt_frag:
            for fr in evt.evt_frag:
                is_dead_track[fr.killed_id] = True
                cur_hp[fr.killed_id] = 0.0
                kp = v_to_p.get(fr.killed_id)
                if kp is not None:
                    v_rel = 0 if kp.team_id == ally_team_id else 1
                    ks_name = player_ship_name.get(kp.id, "") or player_display_name.get(kp.id, "")
                    hp_frags.append((t, v_rel, ks_name))
                    if fr.fragger_id == owner.ship_id:
                        dt_int = int(fr.death_type)
                        dt_info = DEATH_TYPES.get(dt_int, DEATH_TYPES[0])
                        owner_sunk_targets.append(
                            {
                                "time_sec": t,
                                "killed_ship_id": fr.killed_id,
                                "ship_name": player_ship_name.get(kp.id, "") or ks_name,
                                "tier": player_ship_tier.get(kp.id, ""),
                                "death_type": dt_int,
                                "icon": f"{dt_info['icon']}.png",
                            }
                        )
                v_cur = evt.evt_vehicle.get(fr.killed_id)
                if v_cur and (v_cur.x != -2500 or v_cur.y != -2500):
                    frag_coords[fr.killed_id] = (t, int(v_cur.x), int(v_cur.y))
                elif fr.killed_id in last_known_pos:
                    _, lx, ly = last_known_pos[fr.killed_id]
                    frag_coords[fr.killed_id] = (t, lx, ly)

        # Record team HP snapshot
        ally_cur = sum(cur_hp.get(p.ship_id, 0.0) for p in all_allies)
        enemy_cur = sum(cur_hp.get(p.ship_id, 0.0) for p in all_enemies)
        ally_pct = (100.0 * ally_cur / ally_max_hp) if ally_max_hp > 0 else 0.0
        enemy_pct = (100.0 * enemy_cur / enemy_max_hp) if enemy_max_hp > 0 else 0.0
        hp_timeline.append((t, ally_pct, enemy_pct))

        # Chat messages (with full Anonymizer coverage)
        if evt.evt_chat:
            for m in evt.evt_chat:
                speaker = players.get(m.player_id)
                chat_items.append(
                    {
                        "time_sec": t,
                        "player_id": m.player_id,
                        "player_name": (
                            player_display_name.get(m.player_id, str(m.player_id))
                            if speaker
                            else str(m.player_id)
                        ),
                        "ship_name": player_ship_name.get(m.player_id, ""),
                        "clan": player_clan.get(m.player_id, "") if speaker else "",
                        "clan_color": getattr(speaker, "clan_color", 0) if speaker else 0,
                        "team_id": speaker.team_id if speaker else -1,
                        "namespace": m.namespace,
                        "message": anonymizer.sanitize_chat_text(m.message),
                        "is_quick_cmd": False,
                    }
                )

    # Flush remaining open trajectory segments
    for vid, seg in active_seg.items():
        if len(seg) >= 2 and vid in other_tracks_raw:
            other_tracks_raw[vid].append(seg)

    ally_tracks = [
        segs
        for vid, segs in other_tracks_raw.items()
        if segs and vid in v_to_p and v_to_p[vid].team_id == ally_team_id
    ]
    enemy_tracks = [
        segs
        for vid, segs in other_tracks_raw.items()
        if segs and vid in v_to_p and v_to_p[vid].team_id != ally_team_id
    ]

    # Final visible control points
    final_cps_dict = cp_snap_dicts[-1] if cp_snap_dicts else {}
    tactical_cps = [
        {
            "index": cid,
            "x": cp.position[0],
            "y": cp.position[1],
            "radius": cp.radius,
            "relation": cp.relation,
            "type": cp.control_point_type,
            "is_visible": bool(cp.is_visible),
        }
        for cid, cp in sorted(final_cps_dict.items())
        if cp.is_visible
    ]

    # Decode quick commands using control-point snapshot at cmd_t (bisect_right)
    raw_cmd_events = hidden.get("quick_commands", [])
    battle_start_time = hidden.get("battle_start_time")
    ships_by_id = {p.ship_id: p for p in players.values()}

    for t_sec, p_id, cmd_blob in raw_cmd_events:
        speaker = players.get(p_id)
        if battle_start_time is not None:
            cmd_t = max(
                0, min(last_t if last_t > 0 else 99999, int(round(t_sec - battle_start_time)))
            )
        else:
            cmd_t = max(0, int(round(t_sec)))

        cp_at_cmd = final_cps_dict
        if cp_snap_times:
            snap_idx = bisect_right(cp_snap_times, cmd_t) - 1
            cp_at_cmd = cp_snap_dicts[snap_idx] if snap_idx >= 0 else cp_snap_dicts[0]

        msg_text = decode_quick_command(
            cmd_blob,
            players,
            ships_by_id,
            map_manifest,
            ships_dict=ships,
            sender_team_id=speaker.team_id if speaker else -1,
            control_points=cp_at_cmd,
            lang=lang,
        )
        if opts.anon:
            msg_text = anonymizer.sanitize_chat_text(msg_text)
        chat_items.append(
            {
                "time_sec": cmd_t,
                "player_id": p_id,
                "player_name": (
                    player_display_name.get(p_id, str(p_id)) if speaker else str(p_id)
                ),
                "ship_name": player_ship_name.get(p_id, ""),
                "clan": player_clan.get(p_id, "") if speaker else "",
                "clan_color": getattr(speaker, "clan_color", 0) if speaker else 0,
                "team_id": speaker.team_id if speaker else -1,
                "namespace": "battle_quick",
                "message": msg_text,
                "is_quick_cmd": True,
            }
        )

    chat_items.sort(key=lambda c: c["time_sec"])

    # 3. Frags, death reasons, and fallback owner_sunk_targets from death_map
    death_info = hidden.get("death_info", {})
    frags = {p.ship_id: 0 for p in players.values()}
    killed_by: dict[int, tuple[int, str]] = {}
    for vid, d_data in death_info.items():
        k_id = d_data.get("killer_id", 0)
        killed_by[vid] = (k_id, d_data.get("name", ""))
        if k_id in frags:
            frags[k_id] += 1
    for t in time_keys:
        for fr in rd.events[t].evt_frag:
            if fr.killed_id not in killed_by:
                killed_by[fr.killed_id] = (fr.fragger_id, str(fr.death_type))
                if fr.fragger_id in frags:
                    frags[fr.fragger_id] += 1

    # Backfill owner_sunk_targets from hidden['death_map'] if evt_frag missed any kill
    seen_owner_kills = {st["killed_ship_id"] for st in owner_sunk_targets}
    for dm_entry in hidden.get("death_map", ()) or ():
        if isinstance(dm_entry, tuple | list) and len(dm_entry) >= 3:
            v_id, k_id, dt_raw = int(dm_entry[0]), int(dm_entry[1]), int(dm_entry[2])
            if k_id == owner.ship_id and v_id not in seen_owner_kills:
                kp = v_to_p.get(v_id)
                if kp is not None:
                    dt_info = DEATH_TYPES.get(dt_raw, DEATH_TYPES[0])
                    fc = frag_coords.get(v_id)
                    owner_sunk_targets.append(
                        {
                            "time_sec": fc[0] if fc else last_t,
                            "killed_ship_id": v_id,
                            "ship_name": player_ship_name.get(kp.id, ""),
                            "tier": player_ship_tier.get(kp.id, ""),
                            "death_type": dt_raw,
                            "icon": f"{dt_info['icon']}.png",
                        }
                    )
                    seen_owner_kills.add(v_id)

    # 4. P0 Fix: Compensate fire/flood tick damage keyed by ship_id (not player.id!)
    for p in players.values():
        vid = p.ship_id
        if vid in killed_by:
            killer_id, _ = killed_by[vid]
            accounted = victim_direct.get(vid, 0.0)
            lost = hp_total_drops.get(vid, 0.0)
            unaccounted = max(0.0, lost - accounted)
            if unaccounted > 50 and killer_id in attacker_damage and killer_id != vid:
                attacker_damage[killer_id] += unaccounted

    # 5. Owner specific stats
    damage_maps = hidden.get("damage_maps", {})
    owner_dmg_enemy = damage_maps.get("Enemy", {})
    owner_total_dmg = sum(v[1] for v in owner_dmg_enemy.values()) if owner_dmg_enemy else 0.0

    # Aggregate damage breakdown by localized weapon category (zero hardcoded Chinese)
    agg_breakdown: dict[str, float] = {}
    other_label = i18n.t("weapon.other", lang)
    if isinstance(owner_dmg_enemy, dict):
        for w_id, (_, dmg_val) in owner_dmg_enemy.items():
            wid_int = int(w_id)
            w_key = WEAPON_CATEGORY_KEYS.get(wid_int)
            cat_name = i18n.t(w_key, lang) if w_key else other_label
            agg_breakdown[cat_name] = agg_breakdown.get(cat_name, 0.0) + float(dmg_val)
    aggregated_breakdown = sorted(agg_breakdown.items(), key=lambda kv: kv[1], reverse=True)

    spot_map = damage_maps.get("Spot", {})
    owner_spot_dmg = sum(v[1] for v in spot_map.values()) if spot_map else 0.0

    agro_map = damage_maps.get("Agro", {})
    owner_agro_dmg = sum(v[1] for v in agro_map.values()) if agro_map else 0.0

    # Owner achievements (deduplicated by code with aggregated count)
    raw_achs = hidden.get("achievements", {})
    owner_achs_raw = raw_achs.get(rd.owner_id) or raw_achs.get(rd.owner_avatar_id, {})
    owner_achievements = _dedup_achievements(owner_achs_raw, achievements_dict)

    # Match outcome, finish reason & duration: prioritize 0x22 commonList[3, 4, 8]
    cl_winner, cl_reason, cl_duration = pb_accessor.common_result()
    gr = rd.game_result
    if has_post_battle and cl_winner is not None and cl_reason is not None:
        winner_team_id = cl_winner
        victory_type = cl_reason
        duration_sec = cl_duration if (cl_duration is not None and cl_duration > 0) else last_t
    else:
        winner_team_id = gr.team_id if gr else -2
        victory_type = gr.victory_type if gr else -1
        duration_sec = last_t

    is_unfinished = (winner_team_id == -2) or (winner_team_id == -1 and victory_type == -1)
    is_draw = (not is_unfinished) and (winner_team_id == -1)
    is_victory = (not is_unfinished) and (not is_draw) and (winner_team_id == owner.team_id)

    # Operation mode detection, tasks & 0..5 star rating
    operation_summary = _extract_operation_summary(
        pb_accessor=pb_accessor,
        hidden_tasks=hidden.get("tasks", []),
        scenario_code=scenario_code,
        is_victory=is_victory,
        lang=lang,
    )

    final_score = {0: 0, 1: 0}
    for t in reversed(time_keys):
        if rd.events[t].evt_score:
            for rel_id, sc in rd.events[t].evt_score.items():
                final_score[rel_id] = sc.score
            break

    # Extract Division (pre-battle squad) info for arbitrary team IDs (with full anonymization!)
    player_division_info: dict[int, dict[str, Any]] = {}
    team_div_counts: dict[int, int] = {}

    if raw_players:
        team_squad_groups: dict[int, dict[int, list[Any]]] = {}
        for rp in raw_players.values():
            tid = rp.get("teamId", 0)
            pre_id = rp.get("preBattleIdOnStart", 0) or rp.get("prebattleId", 0)
            if pre_id > 0:
                team_squad_groups.setdefault(tid, {}).setdefault(pre_id, []).append(rp)

        owner_raw_pre_id = 0
        for rp in raw_players.values():
            if rp.get("shipId") == owner.ship_id:
                owner_raw_pre_id = rp.get("preBattleIdOnStart", 0) or rp.get("prebattleId", 0)
                break

        for tid, groups in team_squad_groups.items():
            valid_squads = [(s_id, mems) for s_id, mems in groups.items() if len(mems) >= 2]
            valid_squads.sort(key=lambda item: min(m.get("shipId", 0) for m in item[1]))
            team_div_counts[tid] = len(valid_squads)

            for squad_num, (s_id, mems) in enumerate(valid_squads, start=1):
                mem_names: list[str] = []
                for m in mems:
                    m_vid = int(m.get("shipId", 0) or 0)
                    m_dbid = int(m.get("accountDBID", 0) or 0)
                    m_raw_name = str(m.get("name", "") or "")
                    if m_vid in v_to_p:
                        mem_names.append(player_display_name[v_to_p[m_vid].id])
                    elif m_dbid in dbid_to_player:
                        mem_names.append(player_display_name[dbid_to_player[m_dbid].id])
                    elif opts.anon:
                        mem_names.append(anonymizer.sanitize_chat_text(m_raw_name))
                    else:
                        mem_names.append(m_raw_name)

                is_owner_div = s_id == owner_raw_pre_id and owner_raw_pre_id > 0
                for rp in mems:
                    v_id = rp.get("shipId", 0)
                    player_division_info[v_id] = {
                        "division_num": squad_num,
                        "division_raw_id": s_id,
                        "is_owner_division": is_owner_div,
                        "is_leader": rp.get("isPreBattleOwner", False),
                        "division_members": mem_names,
                    }

    # Determine owner's killer ship_id / dbid to flag high-threat AI for --compact-ops
    owner_post = post_stats_by_dbid.get(owner.account_db_id)
    if owner_post is None and owner.account_db_id == 0:
        owner_post = post_stats_by_name.get(owner.name)
    owner_killer_vid = killed_by.get(owner.ship_id, (0, ""))[0]
    owner_killer_dbid = owner_post["killer_dbid"] if owner_post else 0

    # Owner unified planes killed fallback
    owner_fallback_planes = max(
        raw_planes_by_ship.get(owner.ship_id, 0),
        processed_ribbons.get("plane", 0) + processed_ribbons.get("splane", 0),
    )

    # Compile player rows
    player_rows: list[dict[str, Any]] = []
    sunk_markers: list[dict[str, Any]] = []

    for p in players.values():
        vid = p.ship_id
        ship_info = ships.get(p.ship_params_id) or ships.get(str(p.ship_params_id), {})
        if not isinstance(ship_info, dict):
            ship_info = {}
        s_name = ship_info.get("name", "Unknown")
        s_species = ship_info.get("species", "Battleship")
        s_level = ship_info.get("level", 10)
        disp_name = player_display_name.get(p.id, p.name)
        disp_clan = player_clan.get(p.id, "")

        d_out = (
            owner_total_dmg
            if (vid == owner.ship_id and owner_total_dmg > 0)
            else attacker_damage.get(vid, 0.0)
        )
        d_in = victim_direct.get(vid, 0.0)
        tot_hp_lost = hp_total_drops.get(vid, 0.0)
        k = frags.get(vid, 0)

        # Official post-battle stats (match primarily by unique account_db_id)
        stat = post_stats_by_dbid.get(p.account_db_id)
        if stat is None and p.account_db_id == 0:
            stat = post_stats_by_name.get(p.name)

        # P1 Respawn survival fix: prefer 0x22 pub[21], else last-frame evt_vehicle.is_alive
        if stat is not None and stat.get("is_alive_end") is not None:
            is_sunk = not bool(stat["is_alive_end"])
        elif vid in last_vehicle_alive:
            is_sunk = not last_vehicle_alive[vid]
        else:
            is_sunk = vid in killed_by

        killer_vid = killed_by.get(vid, (0, ""))[0] if (is_sunk and vid in killed_by) else 0
        killer_name = ""
        killer_ship_name = ""
        if is_sunk and killer_vid in v_to_p:
            kp_row = v_to_p[killer_vid]
            killer_name = player_display_name.get(kp_row.id, kp_row.name)
            killer_ship_name = player_ship_name.get(kp_row.id, "")

        if stat:
            d_out = float(stat["damage"])
            k = stat["frags"]
            if is_sunk and stat["killer_dbid"] != 0:
                k_dbid = stat["killer_dbid"]
                killer_name = _safe_name_by_dbid(k_dbid, killer_name)
                k_p = dbid_to_player.get(k_dbid)
                if k_p:
                    killer_ship_name = player_ship_name.get(k_p.id, killer_ship_name)
            base_xp = stat["base_xp"]
            raw_xp = stat["raw_xp"]
            spot_dmg = stat["spotting_damage"]
            potential_dmg = stat["potential_damage"]
            survival_sec = stat["survival_time"]
            planes_killed = stat.get("planes_killed", 0)
            distance_km = stat.get("distance_km", 0.0)
            capture_points = stat.get("capture_points", 0)
            defense_points = stat.get("defense_points", 0)
            main_shots = stat.get("main_shots", 0)
            spotted_count = stat.get("spotted_count", 0)
        else:
            base_xp = 0
            raw_xp = 0
            spot_dmg = 0
            potential_dmg = 0
            survival_sec = float(duration_sec)
            distance_km = 0.0
            capture_points = 0
            defense_points = 0
            main_shots = 0
            spotted_count = processed_ribbons.get("detected", 0) if vid == owner.ship_id else 0
            if vid == owner.ship_id:
                planes_killed = owner_fallback_planes
            else:
                planes_killed = raw_planes_by_ship.get(vid, 0)

        # P1 Potential damage Agro fusion for recorder (covers ASW depth charges & new weapons)
        if vid == owner.ship_id:
            potential_dmg = max(potential_dmg, int(round(owner_agro_dmg)))

        div_info = player_division_info.get(
            vid,
            {
                "division_num": 0,
                "division_raw_id": 0,
                "is_owner_division": False,
                "is_leader": False,
                "division_members": [],
            },
        )

        # Deduplicated player achievements with count: list[(ach_id, ach_code, count)]
        p_achs_raw = raw_achs.get(p.id) or raw_achs.get(getattr(p, "avatar_id", 0), {})
        p_achs = _dedup_achievements(p_achs_raw, achievements_dict)

        killed_owner_flag = bool(
            (owner_killer_vid != 0 and vid == owner_killer_vid)
            or (owner_killer_dbid != 0 and p.account_db_id == owner_killer_dbid)
        )

        player_rows.append(
            {
                "player_id": p.id,
                "ship_id": vid,
                "account_db_id": anonymizer.sanitize_account_id(
                    p.account_db_id, player_id=p.id
                ),
                "clan_id": anonymizer.sanitize_clan_id(
                    getattr(p, "clan_id", 0), player_id=p.id
                ),
                "is_bot": bool(p.is_bot),
                "name": disp_name,
                "clan": disp_clan,
                "clan_color": getattr(p, "clan_color", 0),
                "team_id": p.team_id,
                "is_owner": (vid == owner.ship_id),
                "killed_owner": killed_owner_flag,
                "ship_name": s_name,
                "species": s_species,
                "level": s_level,
                "frags": k,
                "planes_killed": planes_killed,
                "damage_dealt": d_out,
                "damage_taken": max(d_in, tot_hp_lost),
                "base_xp": base_xp,
                "raw_xp": raw_xp,
                "spotting_damage": spot_dmg,
                "potential_damage": potential_dmg,
                "distance_km": distance_km,
                "capture_points": capture_points,
                "defense_points": defense_points,
                "main_shots": main_shots,
                "spotted_count": spotted_count,
                "survival_sec": survival_sec,
                "is_sunk": is_sunk,
                "killer_name": killer_name,
                "killer_ship_name": killer_ship_name,
                "division_num": div_info["division_num"],
                "division_raw_id": div_info["division_raw_id"],
                "is_owner_division": div_info["is_owner_division"],
                "is_division_leader": div_info["is_leader"],
                "division_members": div_info["division_members"],
                "achievements": p_achs,
            }
        )

        if is_sunk:
            pos_t = frag_coords.get(vid) or last_known_pos.get(vid)
            if pos_t is not None:
                st, sx, sy = pos_t
                sunk_markers.append(
                    {
                        "x": sx,
                        "y": sy,
                        "relation": (
                            -1
                            if vid == owner.ship_id
                            else (0 if p.team_id == ally_team_id else 1)
                        ),
                        "ship_name": s_name,
                        "tier": TIER_ROMAN.get(s_level, str(s_level)),
                        "time_sec": st,
                        "killed_by_owner": (killer_vid == owner.ship_id)
                        or (
                            bool(
                                stat
                                and stat["killer_dbid"] == owner.account_db_id
                                and owner.account_db_id != 0
                            )
                        ),
                    }
                )

    use_raw_xp_fallback = bool(
        has_post_battle
        and max((r["base_xp"] for r in player_rows), default=0) == 0
        and max((r["raw_xp"] for r in player_rows), default=0) > 0
    )

    owner_div_info = player_division_info.get(owner.ship_id, {})
    owner_ship_info = ships.get(owner.ship_params_id) or ships.get(str(owner.ship_params_id), {})
    if not isinstance(owner_ship_info, dict):
        owner_ship_info = {}

    owner_row = next((r for r in player_rows if r["is_owner"]), None)
    owner_unified_dmg = (
        owner_row["damage_dealt"]
        if owner_row
        else (float(owner_post["damage"]) if owner_post else owner_total_dmg)
    )
    owner_unified_planes = owner_row["planes_killed"] if owner_row else owner_fallback_planes
    owner_unified_potential = (
        max(owner_post["potential_damage"], int(round(owner_agro_dmg)))
        if owner_post
        else int(round(owner_agro_dmg))
    )

    owner_main_shots = owner_post["main_shots"] if owner_post else 0
    owner_main_hits = processed_ribbons.get("main_caliber", 0)
    owner_main_hit_rate = (
        round(min(100.0, 100.0 * owner_main_hits / owner_main_shots), 1)
        if owner_main_shots > 0
        else None
    )
    owner_spotted_count = (
        owner_post["spotted_count"]
        if owner_post
        else processed_ribbons.get("detected", 0)
    )

    ally_alive_end = sum(
        1 for r in player_rows if r["team_id"] == ally_team_id and not r["is_sunk"]
    )
    enemy_alive_end = sum(
        1 for r in player_rows if r["team_id"] != ally_team_id and not r["is_sunk"]
    )

    finish_reason = _determine_finish_reason(
        victory_type=victory_type,
        winner_team_id=winner_team_id,
        owner_team_id=owner.team_id,
        s_ally=final_score.get(0, 0),
        s_enemy=final_score.get(1, 0),
        win_score=rd.game_win_score,
        ally_alive=ally_alive_end,
        enemy_alive=enemy_alive_end,
        is_unfinished=is_unfinished,
        lang=lang,
    )

    owner_killer_name = ""
    if owner_row and owner_row["is_sunk"]:
        owner_killer_name = owner_row["killer_name"]
    elif owner_post and owner_row and owner_row["is_sunk"] and owner_post["killer_dbid"] != 0:
        owner_killer_name = _safe_name_by_dbid(owner_post["killer_dbid"], "")

    return {
        "lang": lang,
        "anon": bool(opts.anon),
        "anon_keep_self": bool(opts.anon_keep_self),
        "compact_ops": bool(opts.compact_ops),
        "map_code": map_code,
        "map_title": map_title,
        "scenario_title": scenario_title,
        "game_type_title": game_type_title,
        "date_time": date_time,
        "client_version": client_version,
        "game_version": rd.game_version,
        "duration_sec": duration_sec,
        "is_victory": is_victory,
        "is_draw": is_draw,
        "is_unfinished": is_unfinished,
        "victory_type": victory_type,
        "finish_reason": finish_reason,
        "win_score": rd.game_win_score,
        "final_score": final_score,
        "has_post_battle": has_post_battle,
        "use_raw_xp_fallback": use_raw_xp_fallback,
        "team_division_counts": team_div_counts,
        "operation": operation_summary,
        "owner": {
            "account_db_id": anonymizer.sanitize_account_id(
                owner.account_db_id, player_id=owner.id
            ),
            "clan_id": anonymizer.sanitize_clan_id(
                getattr(owner, "clan_id", 0), player_id=owner.id
            ),
            "name": player_display_name.get(owner.id, owner.name),
            "clan": player_clan.get(owner.id, ""),
            "clan_color": getattr(owner, "clan_color", 0),
            "ship_name": owner_ship_info.get("name", "Unknown"),
            "species": owner_ship_info.get("species", "Battleship"),
            "level": owner_ship_info.get("level", 10),
            "nation": owner_ship_info.get("nation", ""),
            "team_id": owner.team_id,
            "total_dmg": owner_unified_dmg,
            "base_xp": owner_post["base_xp"] if owner_post else 0,
            "raw_xp": owner_post["raw_xp"] if owner_post else 0,
            "spot_dmg": owner_post["spotting_damage"] if owner_post else owner_spot_dmg,
            "agro_dmg": owner_unified_potential,
            "frags": owner_post["frags"] if owner_post else frags.get(owner.ship_id, 0),
            "planes_killed": owner_unified_planes,
            "distance_km": owner_post["distance_km"] if owner_post else 0.0,
            "capture_points": owner_post["capture_points"] if owner_post else 0,
            "defense_points": owner_post["defense_points"] if owner_post else 0,
            "has_cap_def_stats": bool(owner_post),
            "main_shots": owner_main_shots,
            "main_hits": owner_main_hits,
            "main_hit_rate": owner_main_hit_rate,
            "secondary_shots": owner_post["secondary_shots"] if owner_post else 0,
            "spotted_count": owner_spotted_count,
            "damage_breakdown": owner_dmg_enemy,
            "damage_breakdown_agg": aggregated_breakdown,
            "ribbons": processed_ribbons,
            "main_caliber_details": main_caliber_details,
            "main_caliber_penetration": main_caliber_penetration,
            "achievements": owner_achievements,
            "sunk_targets": owner_sunk_targets,
            "unique_triggers": owner_unique_triggers,
            "is_sunk": bool(owner_row["is_sunk"]) if owner_row else (owner.ship_id in killed_by),
            "killer_name": owner_killer_name,
            "division_num": owner_div_info.get("division_num", 0),
            "division_members": owner_div_info.get("division_members", []),
            "is_division_leader": owner_div_info.get("is_leader", False),
        },
        "players": player_rows,
        "chat": chat_items,
        "tactical": {
            "map_manifest": map_manifest,
            "control_points": tactical_cps,
            "cap_flips": cap_flips,
            "owner_track": owner_track,
            "ally_tracks": ally_tracks,
            "enemy_tracks": enemy_tracks,
            "sunk_markers": sunk_markers,
            "hp_timeline": hp_timeline,
            "score_timeline": score_timeline,
            "owner_dmg_timeline": owner_dmg_timeline,
            "owner_ach_events": owner_ach_events,
            "owner_unique_triggers": owner_unique_triggers,
            "hp_frags": hp_frags,
            "ally_alive_end": ally_alive_end,
            "enemy_alive_end": enemy_alive_end,
        },
    }


__all__ = ["_determine_finish_reason", "parse_replay_report"]
