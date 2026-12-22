"""Packet 0x22 post-battle settlement parsing and bounds-checked field accessor."""

from __future__ import annotations

import json
import os
import struct
from collections.abc import Callable
from io import BytesIO
from typing import Any

from replay_parser import CustomReader


def _is_number(val: Any) -> bool:
    return isinstance(val, int | float) and not isinstance(val, bool)


def _safe_int(row: Any, idx: int, default: int = 0) -> int:
    if isinstance(row, list | tuple) and 0 <= idx < len(row):
        val = row[idx]
        if _is_number(val):
            return int(round(float(val)))
    return default


def _safe_float(row: Any, idx: int, default: float = 0.0) -> float:
    if isinstance(row, list | tuple) and 0 <= idx < len(row):
        val = row[idx]
        if _is_number(val):
            return float(val)
    return default


def _safe_bool(row: Any, idx: int) -> bool | None:
    if isinstance(row, list | tuple) and 0 <= idx < len(row):
        val = row[idx]
        if isinstance(val, bool):
            return val
        if isinstance(val, int) and val in (0, 1):
            return bool(val)
    return None


def _safe_str(row: Any, idx: int, default: str = "") -> str:
    if isinstance(row, list | tuple) and 0 <= idx < len(row):
        val = row[idx]
        if isinstance(val, str):
            return val
    return default


def extract_post_battle_results(replay_path: str) -> dict[str, Any] | None:
    """Fallback extractor for official post-battle settlement packet (Packet 0x22)."""
    if not replay_path or not os.path.exists(replay_path):
        return None
    try:
        with open(replay_path, "rb") as f:
            reader = CustomReader(f)
            dec = reader.get_replay_data().decrypted_data
        io = BytesIO(dec)
        slen = len(dec)
        while io.tell() < slen:
            hdr = io.read(12)
            if len(hdr) < 12:
                break
            psize, ptype, _ = struct.unpack("IIf", hdr)
            if ptype == 0x22 and psize > 1024:
                jlen_raw = io.read(4)
                if len(jlen_raw) < 4:
                    break
                jlen = struct.unpack("<I", jlen_raw)[0]
                if 0 < jlen <= psize - 4:
                    payload = io.read(jlen)
                    if payload.startswith(b"{"):
                        return json.loads(payload.decode("utf-8", errors="replace"))
                    io.seek(psize - 4 - jlen, 1)
                else:
                    io.seek(psize - 4, 1)
            else:
                io.seek(psize, 1)
    except Exception:
        pass
    return None


def _detect_ribbon_base(
    pub: dict[str, Any],
    owner_dbid: int,
    owner_ribbons_raw: dict[int, int],
) -> int:
    """Detects ribbon array base offset relative to d_idx inside 0x22 playersPublicInfo."""
    if not pub:
        return 76
    sample = next(iter(pub.values()))
    if not isinstance(sample, list | tuple):
        return 76
    d_idx = next((i for i, v in enumerate(sample) if isinstance(v, dict)), None)
    if d_idx is None:
        return 76

    owner_row = None
    for row in pub.values():
        if isinstance(row, list | tuple) and row and row[0] == owner_dbid:
            owner_row = row
            break

    if owner_row is not None and owner_ribbons_raw:
        non_zero_ribs = [
            (int(rid), int(cnt))
            for rid, cnt in owner_ribbons_raw.items()
            if int(rid) != 0 and int(cnt) > 0
        ]
        if non_zero_ribs:
            candidates = [76, 41] + [
                b for b in range(25, len(owner_row) - d_idx) if b not in (76, 41)
            ]
            for base in candidates:
                ok = True
                for rid, cnt in non_zero_ribs:
                    idx = d_idx + base + rid
                    if idx >= len(owner_row) or owner_row[idx] != cnt:
                        ok = False
                        break
                if ok:
                    return base

    tail_len = len(sample) - d_idx
    return 76 if tail_len >= 120 else 41


def _detect_stat_shift(
    pub: dict[str, Any],
    owner_dbid: int,
    owner_total_dmg: float,
    d_idx: int,
) -> int:
    """Detects 0x22 stats field offset shift (0 for >=14.x, 1 for 13.x)."""
    if owner_total_dmg >= 100:
        for row in pub.values():
            if (
                isinstance(row, list | tuple)
                and row
                and row[0] == owner_dbid
                and len(row) > d_idx + 22
            ):
                v21 = row[d_idx + 21]
                v22 = row[d_idx + 22]
                if _is_number(v22) and abs(v22 - owner_total_dmg) <= 15:
                    if not (_is_number(v21) and abs(v21 - owner_total_dmg) <= 15):
                        return 1
                if _is_number(v21) and abs(v21 - owner_total_dmg) <= 15:
                    return 0

    has_f14 = any(
        isinstance(r, list | tuple) and len(r) > d_idx + 14 and isinstance(r[d_idx + 14], float)
        for r in pub.values()
    )
    has_f11 = any(
        isinstance(r, list | tuple) and len(r) > d_idx + 11 and isinstance(r[d_idx + 11], float)
        for r in pub.values()
    )
    if has_f14 and not has_f11:
        return 1
    if has_f11 and not has_f14:
        return 0
    sample = next(iter(pub.values()))
    return 1 if isinstance(sample, list | tuple) and (len(sample) - d_idx) < 92 else 0


class PostBattleAccessor:
    """Bounds- and type-safe accessor for WoWS Packet 0x22 post-battle data."""

    def __init__(self, post_battle: dict[str, Any] | None) -> None:
        self._raw: dict[str, Any] = post_battle if isinstance(post_battle, dict) else {}
        pub = self._raw.get("playersPublicInfo")
        self._pub: dict[str, Any] = pub if isinstance(pub, dict) else {}
        cl = self._raw.get("commonList")
        self._common_list: list[Any] = cl if isinstance(cl, list) else []

    @property
    def has_players_public_info(self) -> bool:
        return bool(self._pub)

    def common_result(self) -> tuple[int | None, int | None, int | None]:
        """Returns ``(winner_team_id, finish_reason, duration_sec)`` from commonList[3,4,8]."""
        cl = self._common_list
        if len(cl) < 9:
            return (None, None, None)
        winner = int(cl[3]) if _is_number(cl[3]) else None
        reason = int(cl[4]) if _is_number(cl[4]) else None
        duration = int(round(float(cl[8]))) if _is_number(cl[8]) and float(cl[8]) >= 0 else None
        return (winner, reason, duration)

    def operation_tasks(self) -> list[dict[str, Any]]:
        """Extracts HUD-visible active Operation tasks from ``commonList[14]['tasks']``."""
        cl = self._common_list
        if len(cl) <= 14 or not isinstance(cl[14], dict):
            return []
        raw_tasks = cl[14].get("tasks")
        if not isinstance(raw_tasks, list):
            return []
        return [
            t
            for t in raw_tasks
            if isinstance(t, dict) and t.get("showOnHUD") == 1 and t.get("status", 0) != 0
        ]

    def _find_d_idx(self) -> int | None:
        rows = [r for r in self._pub.values() if isinstance(r, list | tuple)]
        if not rows:
            return None
        sample = rows[0]
        for i in range(len(sample)):
            if any(len(r) > i and isinstance(r[i], dict) and len(r[i]) > 0 for r in rows):
                return i
        for i, v in enumerate(sample):
            if isinstance(v, dict):
                return i
        return None

    def extract_player_stats(
        self,
        *,
        owner_dbid: int,
        owner_ribbons_raw: dict[int, int],
        owner_total_dmg_pre: float,
        raw_planes_by_dbid: dict[int, int],
        translate_fn: Callable[[str], str],
    ) -> tuple[dict[int, dict[str, Any]], dict[str, dict[str, Any]], dict[int, str]]:
        """Extracts per-player stats indexed by DBID and raw name with full bounds validation."""
        stats_by_dbid: dict[int, dict[str, Any]] = {}
        stats_by_name: dict[str, dict[str, Any]] = {}
        dbid_to_name: dict[int, str] = {}

        if not self._pub:
            return stats_by_dbid, stats_by_name, dbid_to_name

        d_idx = self._find_d_idx()
        if d_idx is None:
            return stats_by_dbid, stats_by_name, dbid_to_name

        ribbon_base = _detect_ribbon_base(self._pub, owner_dbid, owner_ribbons_raw)
        stat_shift = _detect_stat_shift(self._pub, owner_dbid, owner_total_dmg_pre, d_idx)

        for p_data in self._pub.values():
            if not isinstance(p_data, list | tuple) or len(p_data) < 2:
                continue
            dbid = _safe_int(p_data, 0, 0)
            raw_n = _safe_str(p_data, 1, "")
            disp_n = translate_fn(raw_n) if raw_n.startswith("IDS_") else raw_n
            dbid_to_name[dbid] = disp_n

        for p_data in self._pub.values():
            if not isinstance(p_data, list | tuple) or len(p_data) < 2:
                continue
            dbid = _safe_int(p_data, 0, 0)
            rib_plane_idx = d_idx + ribbon_base + 3
            rib_splane_idx = d_idx + ribbon_base + 27
            pk_aa = _safe_int(p_data, rib_plane_idx, 0)
            pk_sp = _safe_int(p_data, rib_splane_idx, 0)
            planes_killed = pk_aa + pk_sp
            if planes_killed == 0 and dbid in raw_planes_by_dbid:
                planes_killed = raw_planes_by_dbid[dbid]

            raw_n = _safe_str(p_data, 1, "")
            disp_n = translate_fn(raw_n) if raw_n.startswith("IDS_") else raw_n

            pot_raw = (
                _safe_float(p_data, d_idx + 11 + stat_shift, 0.0)
                + _safe_float(p_data, d_idx + 12 + stat_shift, 0.0)
                + _safe_float(p_data, d_idx + 13 + stat_shift, 0.0)
            )
            dist_raw = _safe_float(p_data, 23, 0.0)
            distance_km = dist_raw if 0.0 <= dist_raw <= 500.0 else 0.0
            # Personal capture/defense points sit at d_idx+9+shift / d_idx+10+shift
            # (never d_idx+15/16 which are team-wide totals).
            cap_pts = max(0, _safe_int(p_data, d_idx + 9 + stat_shift, 0))
            def_pts = max(0, _safe_int(p_data, d_idx + 10 + stat_shift, 0))
            main_shots = sum(max(0, _safe_int(p_data, idx_s, 0)) for idx_s in (35, 36, 37))
            secondary_shots = sum(max(0, _safe_int(p_data, idx_s, 0)) for idx_s in (38, 39, 40))
            spotted_count = max(0, _safe_int(p_data, d_idx + ribbon_base + 19, 0))

            p_stat = {
                "account_dbid": dbid,
                "name": disp_n,
                "raw_name": raw_n,
                "base_xp": _safe_int(p_data, d_idx - 1, 0),
                "raw_xp": _safe_int(p_data, d_idx - 2, 0),
                "damage": _safe_int(p_data, d_idx + 21 + stat_shift, 0),
                "killer_dbid": _safe_int(p_data, d_idx + 3, 0),
                "death_reason": _safe_int(p_data, d_idx + 5, 0),
                "spotting_damage": _safe_int(p_data, d_idx + 7 + stat_shift, 0),
                "potential_damage": max(0, int(round(pot_raw))),
                "capture_points": cap_pts,
                "defense_points": def_pts,
                "main_shots": main_shots,
                "secondary_shots": secondary_shots,
                "spotted_count": spotted_count,
                "is_alive_end": _safe_bool(p_data, 21),
                "remaining_hp": _safe_int(p_data, 20, 0),
                "survival_time": _safe_float(p_data, 22, 0.0),
                "distance_km": distance_km,
                "frags": _safe_int(p_data, 32, 0),
                "planes_killed": planes_killed,
            }
            stats_by_dbid[dbid] = p_stat
            if raw_n:
                stats_by_name[raw_n] = p_stat

        return stats_by_dbid, stats_by_name, dbid_to_name


__all__ = [
    "PostBattleAccessor",
    "_detect_ribbon_base",
    "_detect_stat_shift",
    "extract_post_battle_results",
]
