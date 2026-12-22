from collections.abc import Sequence
from dataclasses import dataclass

VersionLike = str | Sequence[str | int]


@dataclass(frozen=True)
class ProtocolProfile:
    """Declarative protocol boundary table replacing 58 per-version controller copies."""

    packets_12_6: bool          # >= 12.6.0: packet ID shift + 0x22 post-battle JSON
    ribbon_mode: str            # <0.11.8 avatar_method | <12.0 vehicle_method | >=12.0 pvs_nested
    cap_mode: str               # <0.11.11: battle_logic_state | >=0.11.11: interactive_zone
    battle_result_mode: str     # <12.5.0: on_battle_end_args | >=12.5.0: battle_logic_prop
    common_cmd_5arg: bool       # <12.7.0: 5-arg CommonCMD vs >=12.7.0: 2-arg QUICK_COMMAND
    consumable_mode: str        # <13.2 legacy_method | <15.2 type_kwarg | >=15.2 usage_params
    v13_2_formats: bool         # >=13.2.0: consumablesDict, 3D smoke points, ward kwargs
    ship_cfg_ext: bool          # >=13.2.0: 1x uint32 applied_external_config after units
    ship_cfg_post_camo: bool    # >=15.9.0: 1x uint32 after camouflage loop
    ship_cfg_nested_mod: bool   # >=15.10.0: nested available-slots array in modernizations
    player_map_rev: str         # "0_11_6" | "0_11_11" | "15_9_0" | "15_10_0"
    has_max_health_prop: bool   # >=0.11.8: Vehicle.maxHealth property exists


def parse_version_tuple(version: VersionLike) -> tuple[int, ...]:
    """Normalize a version string/sequence (e.g. '15_11_0', '15.11.0', ['15','11','0']) to ints."""
    if isinstance(version, str):
        cleaned = version.strip().replace(" ", "")
        for sep in ("_", ".", ","):
            if sep in cleaned:
                parts = [p for p in cleaned.split(sep) if p != ""]
                return tuple(int(p) for p in parts)
        return (int(cleaned),)
    return tuple(int(p) for p in version)


def get_protocol_profile(version: VersionLike) -> ProtocolProfile:
    """Resolve the exact ProtocolProfile for a WoWS client version."""
    ver = parse_version_tuple(version)
    v3 = (
        ver[0] if len(ver) > 0 else 0,
        ver[1] if len(ver) > 1 else 0,
        ver[2] if len(ver) > 2 else 0,
    )

    if v3 < (0, 11, 8):
        ribbon_mode = "avatar_method"
    elif v3 < (12, 0, 0):
        ribbon_mode = "vehicle_method"
    else:
        ribbon_mode = "pvs_nested"

    cap_mode = "battle_logic_state" if v3 < (0, 11, 11) else "interactive_zone"
    battle_result_mode = (
        "on_battle_end_args" if v3 < (12, 5, 0) else "battle_logic_prop"
    )

    if v3 < (13, 2, 0):
        consumable_mode = "legacy_method"
    elif v3 < (15, 2, 0):
        consumable_mode = "type_kwarg"
    else:
        consumable_mode = "usage_params"

    if v3 < (0, 11, 11):
        player_map_rev = "0_11_6"
    elif v3 < (15, 9, 0):
        player_map_rev = "0_11_11"
    elif v3 < (15, 10, 0):
        player_map_rev = "15_9_0"
    else:
        player_map_rev = "15_10_0"

    return ProtocolProfile(
        packets_12_6=v3 >= (12, 6, 0),
        ribbon_mode=ribbon_mode,
        cap_mode=cap_mode,
        battle_result_mode=battle_result_mode,
        common_cmd_5arg=v3 < (12, 7, 0),
        consumable_mode=consumable_mode,
        v13_2_formats=v3 >= (13, 2, 0),
        ship_cfg_ext=v3 >= (13, 2, 0),
        ship_cfg_post_camo=v3 >= (15, 9, 0),
        ship_cfg_nested_mod=v3 >= (15, 10, 0),
        player_map_rev=player_map_rev,
        has_max_health_prop=v3 >= (0, 11, 8),
    )
