"""Tactical quick radio command decoder (12.7+ binary & pre-12.7 5-arg legacy tuples)."""

from __future__ import annotations

import struct
from typing import Any

from renderer import i18n, ui_common
from renderer.const import TIER_ROMAN_REPORT as TIER_ROMAN

MAX_QUICK_CMD_BYTES = 64


def _format_target_ship(
    tp: Any,
    ships_dict: dict[Any, Any],
) -> str:
    if not tp:
        return ""
    s_info = ships_dict.get(tp.ship_params_id) or ships_dict.get(str(tp.ship_params_id), {})
    if isinstance(s_info, dict) and s_info.get("name"):
        tier = TIER_ROMAN.get(s_info.get("level", 0), str(s_info.get("level", "")))
        return f"[{tier} {s_info['name']}]"
    return tp.name or str(tp.ship_id)


def _legacy_sector_to_grid(
    arg3: int,
    arg4: int,
    map_manifest: Any,
) -> str:
    """Converts pre-12.7 unsigned top-down map coordinates (arg3, arg4) into A1-J10 grid."""
    if not map_manifest or len(map_manifest) < 3:
        return f"{arg3}, {arg4}"
    m_size, m_world, m_scaling = map_manifest
    world_span = float(m_world) if m_world else (float(m_size) / float(m_scaling))
    wx = float(arg3) - world_span / 2.0
    wz = world_span / 2.0 - float(arg4)
    return ui_common.world_to_grid(wx, wz, map_manifest)


def _dispatch_quick_cmd(
    *,
    cid: int,
    sub_flag: int,
    has_target: bool,
    arg1: int,
    tid: int,
    players_by_id: dict[Any, Any],
    ships_by_id: dict[Any, Any],
    ships_dict: dict[Any, Any],
    sender_team_id: int,
    control_points: dict[int, Any] | None,
    lang: str,
) -> str:
    tp = (ships_by_id.get(tid) or players_by_id.get(tid)) if has_target else None

    if cid == 2 and has_target:
        if arg1 == 11:
            letter = chr(65 + tid) if 0 <= tid < 26 else str(tid + 1)
            cp = control_points.get(tid) if control_points else None
            if cp is not None and sender_team_id != -1:
                if getattr(cp, "team_id", -1) == sender_team_id:
                    return i18n.t("quick_cmd.cap_defend", lang, letter=letter)
                return i18n.t("quick_cmd.cap_capture", lang, letter=letter)
            return i18n.t("quick_cmd.cap_generic", lang, letter=letter)
        if arg1 == 15:
            return i18n.t("quick_cmd.objective", lang)
        if tp is not None:
            t_label = _format_target_ship(tp, ships_dict) or str(tid)
            if sender_team_id != -1 and tp.team_id != sender_team_id:
                return i18n.t("quick_cmd.attack_target", lang, target=t_label)
            return i18n.t("quick_cmd.protect_ally", lang, target=t_label)
        return i18n.t("quick_cmd.attention_target", lang)

    if cid == 3:
        if has_target and arg1 == 0 and tp is not None:
            t_label = _format_target_ship(tp, ships_dict) or str(tid)
            return i18n.t("quick_cmd.retreat_target", lang, target=t_label)
        return i18n.t("quick_cmd.retreat", lang)

    if cid == 1:
        return i18n.t("quick_cmd.air_support", lang)
    if cid == 4:
        return i18n.t("quick_cmd.need_smoke", lang)
    if cid == 5:
        return i18n.t("quick_cmd.affirmative", lang)
    if cid == 6:
        return i18n.t("quick_cmd.negative", lang)
    if cid == 7:
        if has_target and arg1 == 0 and tp is not None:
            t_label = _format_target_ship(tp, ships_dict) or str(tid)
            return i18n.t("quick_cmd.need_support_target", lang, target=t_label)
        if sub_flag == 1:
            return i18n.t("quick_cmd.need_aa", lang)
        return i18n.t("quick_cmd.need_support", lang)
    if cid == 8:
        return i18n.t("quick_cmd.good_luck", lang)
    if cid == 9:
        return i18n.t("quick_cmd.need_aa", lang)
    if cid == 10:
        if has_target and arg1 == 0 and tp is not None:
            t_label = _format_target_ship(tp, ships_dict) or str(tid)
            return i18n.t("quick_cmd.thanks_target", lang, target=t_label)
        return i18n.t("quick_cmd.thanks", lang)
    if cid == 11:
        return i18n.t("quick_cmd.need_intel_or_rescue", lang)
    if cid == 12:
        if has_target and arg1 == 0 and tp is not None:
            t_label = _format_target_ship(tp, ships_dict) or str(tid)
            return i18n.t("quick_cmd.well_done_target", lang, target=t_label)
        return i18n.t("quick_cmd.well_done", lang)
    if cid == 13:
        return i18n.t("quick_cmd.curse", lang)
    if cid == 14:
        return i18n.t("quick_cmd.sorry", lang)
    if cid == 15:
        return i18n.t("quick_cmd.using_radar", lang)
    if cid == 16:
        return i18n.t("quick_cmd.using_hydro", lang)
    if cid == 17:
        return i18n.t("quick_cmd.need_intel", lang)
    if cid == 19:
        return i18n.t("quick_cmd.using_sub_surveillance", lang)
    return i18n.t("quick_cmd.unknown_id", lang, cid=cid)


def decode_quick_command(
    raw_cmd: Any,
    players_by_id: dict[Any, Any],
    ships_by_id: dict[Any, Any],
    map_manifest: Any = None,
    ships_dict: dict[Any, Any] | None = None,
    sender_team_id: int = -1,
    control_points: dict[int, Any] | None = None,
    *,
    lang: str = i18n.DEFAULT_LANG,
) -> str:
    """Decodes BigWorld QUICK_COMMAND payloads (12.7+ bytes or pre-12.7 legacy5 tuple).

    Never calls ``bytes()`` on integers and rejects oversized binary payloads (> 64 bytes).
    """
    norm_lang = i18n.normalize_lang(lang)
    ships_dict = ships_dict or {}

    if raw_cmd is None or isinstance(raw_cmd, int):
        return i18n.t("quick_cmd.fallback", norm_lang)

    # Pre-12.7 5-argument legacy contract from Lane 1A:
    # ("legacy5", bool(sub_flag), int(cid), int(arg3), int(arg4))
    if (
        isinstance(raw_cmd, tuple | list)
        and len(raw_cmd) == 5
        and raw_cmd[0] == "legacy5"
    ):
        try:
            sub_flag = 1 if bool(raw_cmd[1]) else 0
            cid = int(raw_cmd[2])
            arg3 = int(raw_cmd[3])
            arg4 = int(raw_cmd[4])
        except (TypeError, ValueError):
            return i18n.t("quick_cmd.fallback", norm_lang)

        if cid == 18:
            grid = _legacy_sector_to_grid(arg3, arg4, map_manifest)
            return i18n.t("quick_cmd.sector", norm_lang, grid=grid)

        return _dispatch_quick_cmd(
            cid=cid,
            sub_flag=sub_flag,
            has_target=True,
            arg1=arg3,
            tid=arg4,
            players_by_id=players_by_id,
            ships_by_id=ships_by_id,
            ships_dict=ships_dict,
            sender_team_id=sender_team_id,
            control_points=control_points,
            lang=norm_lang,
        )

    # 12.7+ binary QUICK_COMMAND payload
    if not isinstance(raw_cmd, bytes | bytearray | memoryview):
        return i18n.t("quick_cmd.fallback", norm_lang)

    raw_bytes = bytes(raw_cmd)
    if not raw_bytes or len(raw_bytes) > MAX_QUICK_CMD_BYTES:
        return i18n.t("quick_cmd.fallback", norm_lang)

    cid = raw_bytes[0]
    sub_flag = raw_bytes[2] if len(raw_bytes) >= 3 else 0

    if cid == 18 and len(raw_bytes) >= 11:
        x, z = struct.unpack("<ff", raw_bytes[3:11])
        grid = ui_common.world_to_grid(x, z, map_manifest)
        return i18n.t("quick_cmd.sector", norm_lang, grid=grid)

    has_target = len(raw_bytes) >= 9
    if has_target:
        arg1 = struct.unpack("<H", raw_bytes[3:5])[0]
        tid = struct.unpack("<I", raw_bytes[5:9])[0]
    else:
        arg1, tid = 0, 0

    return _dispatch_quick_cmd(
        cid=cid,
        sub_flag=sub_flag,
        has_target=has_target,
        arg1=arg1,
        tid=tid,
        players_by_id=players_by_id,
        ships_by_id=ships_by_id,
        ships_dict=ships_dict,
        sender_team_id=sender_team_id,
        control_points=control_points,
        lang=norm_lang,
    )


__all__ = ["MAX_QUICK_CMD_BYTES", "decode_quick_command"]
