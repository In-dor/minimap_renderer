#!/usr/bin/env python
"""Protocol schema diff, asset/enum audit, and strict replay smoke checker.

Subcommands:
    diff <old_ver> <new_ver>    Compare two BigWorld entity_defs versions.
    audit                       Validate GameParams consumable mappings, icons, and spaces manifest.
    smoke --replay <path>...    Run strict=True parsing + protocol drift + ShipBuilder assertions.
"""

from __future__ import annotations

import argparse
import base64
import glob
import json
import logging
import math
import os
import sys
import zlib
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import unquote

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
for _p in (str(REPO_ROOT), str(SRC_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from renderer.const import RIBBON_SOLO_MAP, SPECIES_ORDER  # noqa: E402
from renderer.data import ParseConfig  # noqa: E402
from renderer.resman import ResourceManager  # noqa: E402
from renderer.shipbuilder import (  # noqa: E402
    COMBAT_SIGNAL_PREFIX,
    DEFAULT_CAPTAIN_INDEX,
    ShipBuilder,
)
from replay_parser import ReplayParser  # noqa: E402
from replay_unpack.clients.wows.battle_controller import BattleController  # noqa: E402
from replay_unpack.clients.wows.constants import DEATH_TYPES  # noqa: E402
from replay_unpack.clients.wows.helper import get_definitions, is_version_supported  # noqa: E402
from replay_unpack.core.entity_def.data_types.other import FixedDict  # noqa: E402
from replay_unpack.core.entity_def.definitions import Definitions  # noqa: E402

WATCHED_CONTAINERS: tuple[tuple[str, str], ...] = (
    ("Vehicle", "state"),
    ("BattleLogic", "state"),
    ("Avatar", "privateVehicleState"),
    ("Vehicle", "crewModifiersCompactParams"),
)

# Historical fallback/event icons where renderer intentionally degrades gracefully.
KNOWN_FALLBACK_FRAG_ICONS = frozenset({"icon_timer"})


@dataclass
class Finding:
    severity: str  # "CRITICAL" | "ERROR" | "WARNING" | "INFO"
    category: str
    message: str
    detail: dict[str, Any] = field(default_factory=dict)


@dataclass
class HealthReport:
    mode: str
    findings: list[Finding] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)

    @property
    def has_critical_or_error(self) -> bool:
        return any(f.severity in ("CRITICAL", "ERROR") for f in self.findings)

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "ok": not self.has_critical_or_error,
            "counts": {
                sev: sum(1 for f in self.findings if f.severity == sev)
                for sev in ("CRITICAL", "ERROR", "WARNING", "INFO")
            },
            "metrics": self.metrics,
            "findings": [asdict(f) for f in self.findings],
        }


def _load_definitions(ver_or_path: str) -> Definitions:
    candidate = Path(ver_or_path)
    if candidate.is_dir() and (
        (candidate / "manifest.json").is_file()
        or (candidate / "scripts" / "entities.xml").is_file()
    ):
        return Definitions(str(candidate))
    norm = ver_or_path.strip().replace(".", "_")
    if is_version_supported(norm):
        return get_definitions(norm)
    raise FileNotFoundError(
        f"Cannot resolve entity definitions for version or directory: {ver_or_path!r}"
    )


def _collect_subscribed_symbols(version: str) -> tuple[set[tuple[str, str]], set[tuple[str, str]]]:
    """Collect (entity, prop) and (entity, method) symbols actively subscribed by WoWS parser."""
    norm = version.strip().replace(".", "_")
    cfg = ParseConfig(enable_a_mechanics=True, enable_b_mechanics=True, enable_shell_info=True)
    ver_key = norm if is_version_supported(norm) else "15_11_0"
    bc = BattleController(version=ver_key, parse_config=cfg)
    sub = bc._subscriptions

    sub_props: set[tuple[str, str]] = set()
    for key in sub.properties:
        ent, prop = key.split("_", 1)
        sub_props.add((ent, prop))
    for key in sub.nested_properties:
        ent, path = key.split("_", 1)
        sub_props.add((ent, path.split(".", 1)[0]))

    sub_methods: set[tuple[str, str]] = {("Avatar", "receive_CommonCMD")}
    for key in sub.methods:
        ent, meth = key.split("_", 1)
        sub_methods.add((ent, meth))
    return sub_props, sub_methods


def _extract_schema_ir(defs: Definitions) -> dict[str, Any]:
    """Extract canonical IR from a BigWorld Definitions instance."""
    entity_order = [
        defs._entity_defs_by_index[idx].get_name()
        for idx in sorted(defs._entity_defs_by_index)
    ]
    entities: dict[str, Any] = {}
    for ent_name in entity_order:
        ed = defs.get_entity_def_by_name(ent_name)
        exposed_prop_idx = {
            p.get_name(): idx for idx, p in enumerate(ed._client_properties)
        }
        props: dict[str, dict[str, Any]] = {}
        for p in ed.properties()._internal_index:
            props[p.get_name()] = {
                "type": repr(p._type),
                "flags": int(p._flags),
                "exposed_idx": exposed_prop_idx.get(p.get_name()),
            }

        exposed_meth_idx = {
            m.get_name(): idx for idx, m in enumerate(ed._client_methods_exposed)
        }
        methods: dict[str, dict[str, Any]] = {}
        for m in ed.client()._internal_index:
            args_sig = [(a.name or "", repr(a.type)) for a in m._arguments]
            methods[m.get_name()] = {
                "args": args_sig,
                "exposed_idx": exposed_meth_idx.get(m.get_name()),
            }

        entities[ent_name] = {"properties": props, "methods": methods}

    containers: dict[str, dict[str, str]] = {}
    for ent_name, prop_name in WATCHED_CONTAINERS:
        ed = defs._entity_defs_by_name.get(ent_name)
        if ed is None:
            continue
        prop = ed.properties()._props_by_name.get(prop_name)
        if prop is not None and isinstance(prop._type, FixedDict):
            containers[f"{ent_name}.{prop_name}"] = {
                k: repr(v) for k, v in prop._type.attributes.items()
            }

    return {
        "entity_order": entity_order,
        "entities": entities,
        "containers": containers,
    }


def run_diff(old_ver: str, new_ver: str) -> HealthReport:
    """Compare two BigWorld entity_defs versions and classify breaking/non-breaking changes."""
    report = HealthReport(mode="diff")
    old_defs = _load_definitions(old_ver)
    new_defs = _load_definitions(new_ver)

    old_ir = _extract_schema_ir(old_defs)
    new_ir = _extract_schema_ir(new_defs)
    sub_props, sub_methods = _collect_subscribed_symbols(old_ver)

    report.metrics["old_version"] = old_ver
    report.metrics["new_version"] = new_ver
    report.metrics["old_entity_count"] = len(old_ir["entity_order"])
    report.metrics["new_entity_count"] = len(new_ir["entity_order"])

    # 1. ClientServerEntities order / membership changes
    if old_ir["entity_order"] != new_ir["entity_order"]:
        removed = [e for e in old_ir["entity_order"] if e not in new_ir["entities"]]
        added = [e for e in new_ir["entity_order"] if e not in old_ir["entities"]]
        removed_sub = any(e in {p[0] for p in sub_props} for e in removed)
        report.findings.append(
            Finding(
                severity="CRITICAL" if removed_sub else "WARNING",
                category="ClientServerEntities",
                message=(
                    f"ClientServerEntities changed: added={added}, removed={removed}"
                ),
                detail={"added": added, "removed": removed},
            )
        )

    # 2. Watched FIXED_DICT containers (Vehicle.state, BattleLogic.state, etc.)
    watched_keys = sorted(set(old_ir["containers"]) | set(new_ir["containers"]))
    for ckey in watched_keys:
        old_fields = old_ir["containers"].get(ckey, {})
        new_fields = new_ir["containers"].get(ckey, {})
        added_f = sorted(set(new_fields) - set(old_fields))
        removed_f = sorted(set(old_fields) - set(new_fields))
        changed_f = sorted(
            k for k in (set(old_fields) & set(new_fields)) if old_fields[k] != new_fields[k]
        )
        if added_f or removed_f or changed_f:
            report.findings.append(
                Finding(
                    severity="WARNING",
                    category="FixedDict",
                    message=(
                        f"{ckey} subfields changed: "
                        f"+{len(added_f)} -{len(removed_f)} ~{len(changed_f)}"
                    ),
                    detail={
                        "container": ckey,
                        "added": added_f,
                        "removed": removed_f,
                        "changed": changed_f,
                    },
                )
            )

    # 3. Properties & ClientMethods per entity
    common_entities = [e for e in old_ir["entity_order"] if e in new_ir["entities"]]
    for ent_name in common_entities:
        old_ent = old_ir["entities"][ent_name]
        new_ent = new_ir["entities"][ent_name]

        # Properties
        old_props = old_ent["properties"]
        new_props = new_ent["properties"]
        for pname, old_p in old_props.items():
            is_sub = (ent_name, pname) in sub_props
            is_watched = (ent_name, pname) in WATCHED_CONTAINERS
            if pname not in new_props:
                if is_sub:
                    report.findings.append(
                        Finding(
                            severity="CRITICAL",
                            category="PropertyRemoved",
                            message=f"Subscribed property {ent_name}.{pname} removed in {new_ver}",
                        )
                    )
                continue
            new_p = new_props[pname]
            if is_sub:
                if old_p["flags"] != new_p["flags"]:
                    report.findings.append(
                        Finding(
                            severity="CRITICAL",
                            category="PropertyFlagsChanged",
                            message=(
                                f"Subscribed property {ent_name}.{pname} flags changed: "
                                f"{old_p['flags']} -> {new_p['flags']}"
                            ),
                        )
                    )
                if not is_watched and old_p["type"] != new_p["type"]:
                    report.findings.append(
                        Finding(
                            severity="CRITICAL",
                            category="PropertyTypeChanged",
                            message=f"Subscribed property {ent_name}.{pname} type changed",
                            detail={"old": old_p["type"][:160], "new": new_p["type"][:160]},
                        )
                    )

        for pname in sorted(set(new_props) - set(old_props)):
            report.findings.append(
                Finding(
                    severity="INFO",
                    category="PropertyAdded",
                    message=f"New property {ent_name}.{pname} in {new_ver}",
                )
            )

        # ClientMethods
        old_meths = old_ent["methods"]
        new_meths = new_ent["methods"]
        for mname, old_m in old_meths.items():
            is_sub = (ent_name, mname) in sub_methods
            if mname not in new_meths:
                if is_sub:
                    report.findings.append(
                        Finding(
                            severity="CRITICAL",
                            category="MethodRemoved",
                            message=f"Subscribed method {ent_name}.{mname} removed in {new_ver}",
                        )
                    )
                continue
            new_m = new_meths[mname]
            if is_sub and old_m["args"] != new_m["args"]:
                report.findings.append(
                    Finding(
                        severity="CRITICAL",
                        category="MethodSignatureChanged",
                        message=(
                            f"Subscribed method {ent_name}.{mname} signature changed "
                            f"(args {len(old_m['args'])} -> {len(new_m['args'])})"
                        ),
                        detail={"old_args": old_m["args"], "new_args": new_m["args"]},
                    )
                )

        for mname in sorted(set(new_meths) - set(old_meths)):
            report.findings.append(
                Finding(
                    severity="INFO",
                    category="MethodAdded",
                    message=f"New client method {ent_name}.{mname} in {new_ver}",
                )
            )

    return report


def run_audit(
    gameparams_path: str | Path | None = None,
    resources_dir: str | Path | None = None,
    version: str = "15_11_0",
) -> HealthReport:
    """Audit GameParams consumableType mappings, icon completeness, and spaces manifest."""
    from renderer_data.gameparams import GameParamsRepository
    from renderer_data.generators.abilities import ability_type_to_id

    report = HealthReport(mode="audit")
    res_root = (
        Path(resources_dir)
        if resources_dir is not None
        else REPO_ROOT / "src" / "renderer" / "resources"
    )

    # 1. GameParams.data Ability.consumableType completeness
    gp_file = (
        Path(gameparams_path)
        if gameparams_path
        else REPO_ROOT / "resources" / "GameParams.data"
    )
    if gp_file.is_file():
        repo = GameParamsRepository.from_path(gp_file)
        abilities = repo.get_by_type("Ability")
        ships = repo.get_by_type("Ship")
        ab_by_name = {a.name: a for a in abilities}

        equipped_types: set[str] = set()
        for ship in ships:
            sa_obj = getattr(ship, "ShipAbilities", None)
            if sa_obj is None:
                continue
            for slot_attr in dir(sa_obj):
                if "AbilitySlot" not in slot_attr:
                    continue
                slot = getattr(sa_obj, slot_attr)
                for ab_name, sub_name in getattr(slot, "abils", None) or ():
                    ab = ab_by_name.get(ab_name)
                    sub = getattr(ab, sub_name, None) if ab is not None else None
                    ct = getattr(sub, "consumableType", None)
                    if ct:
                        equipped_types.add(ct)

        all_types: set[str] = set()
        for ab in abilities:
            for v in vars(ab).values():
                ct = getattr(v, "consumableType", None)
                if ct:
                    all_types.add(ct)

        unmapped_equipped = sorted(ct for ct in equipped_types if ct not in ability_type_to_id)
        unmapped_event_only = sorted(
            ct for ct in (all_types - equipped_types) if ct not in ability_type_to_id
        )
        report.metrics["consumable_types_total"] = len(all_types)
        report.metrics["consumable_types_equipped"] = len(equipped_types)
        report.metrics["crews_count"] = len(repo.get_by_type("Crew"))

        for ct in unmapped_equipped:
            report.findings.append(
                Finding(
                    severity="ERROR",
                    category="ConsumableTypeMissing",
                    message=f"Ship-equipped consumableType {ct!r} missing from ability_type_to_id",
                )
            )
        for ct in unmapped_event_only:
            report.findings.append(
                Finding(
                    severity="WARNING",
                    category="ConsumableTypeEventOnly",
                    message=(
                        f"Event/unequipped consumableType {ct!r} "
                        "missing from ability_type_to_id"
                    ),
                )
            )
    else:
        report.findings.append(
            Finding(
                severity="INFO",
                category="GameParamsSkipped",
                message=f"GameParams.data not found at {gp_file}; skipped consumableType scan",
            )
        )

    # 2. DEATH_TYPES -> frag_icons/
    frag_dir = res_root / "frag_icons"
    frag_files = {p.name for p in frag_dir.iterdir()} if frag_dir.is_dir() else set()
    for did, meta in sorted(DEATH_TYPES.items()):
        icon_file = f"{meta['icon']}.png"
        if icon_file not in frag_files:
            sev = "WARNING" if meta["icon"] in KNOWN_FALLBACK_FRAG_ICONS else "ERROR"
            report.findings.append(
                Finding(
                    severity=sev,
                    category="FragIconMissing",
                    message=f"DEATH_TYPES[{did}] ({meta['name']}) icon missing: {icon_file}",
                )
            )

    # 3. RIBBON_SOLO_MAP -> ribbon_icons/
    rib_dir = res_root / "ribbon_icons"
    rib_files = {p.name for p in rib_dir.iterdir()} if rib_dir.is_dir() else set()
    for rid, rname in sorted(RIBBON_SOLO_MAP.items()):
        icon_file = f"ribbon_{rname}.png"
        if icon_file not in rib_files:
            report.findings.append(
                Finding(
                    severity="ERROR",
                    category="RibbonIconMissing",
                    message=f"RIBBON_SOLO_MAP[{rid}] icon missing: {icon_file}",
                )
            )

    # 4. Ship.species -> ship_icons/
    ship_dir = res_root / "ship_icons"
    ship_files = {p.name for p in ship_dir.iterdir()} if ship_dir.is_dir() else set()
    for sp in SPECIES_ORDER:
        for suffix in ("ally", "enemy", "dead", "hidden"):
            fname = f"{sp}_{suffix}.png"
            if fname not in ship_files:
                report.findings.append(
                    Finding(
                        severity="ERROR",
                        category="ShipIconMissing",
                        message=f"Ship species icon missing: ship_icons/{fname}",
                    )
                )

    # 5. Building species icons (informational warning for event-only species)
    bld_dir = res_root / "building_icons"
    bld_files = {p.name for p in bld_dir.iterdir()} if bld_dir.is_dir() else set()
    try:
        rm = ResourceManager(version)
        blds = rm.load_json("buildings.json")
        for sp in sorted({str(v) for v in blds.values()}):
            if f"ally_{sp}.png" not in bld_files:
                report.findings.append(
                    Finding(
                        severity="WARNING",
                        category="BuildingIconMissing",
                        message=(
                            f"Building species {sp!r} has no ally_{sp}.png "
                            "(falls back at render)"
                        ),
                    )
                )
    except Exception as exc:
        report.findings.append(
            Finding(
                severity="WARNING",
                category="BuildingsJsonLoad",
                message=f"Could not inspect buildings.json for {version}: {exc}",
            )
        )

    # 6. spaces/manifest.json boundary checks
    spaces_dir = res_root / "spaces"
    manifest_path = spaces_dir / "manifest.json"
    if not manifest_path.is_file():
        report.findings.append(
            Finding(
                severity="ERROR",
                category="SpacesManifestMissing",
                message=f"spaces/manifest.json missing at {manifest_path}",
            )
        )
    else:
        with open(manifest_path, encoding="utf-8") as f:
            manifest = json.load(f)
        report.metrics["spaces_manifest_count"] = len(manifest)
        for space_name, vals in manifest.items():
            if not (isinstance(vals, list) and len(vals) == 3):
                report.findings.append(
                    Finding(
                        severity="ERROR",
                        category="SpacesManifestEntry",
                        message=f"Malformed manifest entry for {space_name!r}: {vals!r}",
                    )
                )
                continue
            minimap_w, space_w, scale = vals
            if not all(
                isinstance(x, int | float) and math.isfinite(x) and x > 0
                for x in (minimap_w, space_w, scale)
            ):
                report.findings.append(
                    Finding(
                        severity="ERROR",
                        category="SpacesManifestBounds",
                        message=f"Invalid non-positive bounds for {space_name!r}: {vals!r}",
                    )
                )
            expected_scale = minimap_w / space_w
            if abs(scale - expected_scale) > 1e-4:
                report.findings.append(
                    Finding(
                        severity="WARNING",
                        category="SpacesManifestScale",
                        message=(
                            f"Scale mismatch for {space_name!r}: {scale} vs {expected_scale:.6f}"
                        ),
                    )
                )
            if not (spaces_dir / space_name / "minimap.png").is_file():
                report.findings.append(
                    Finding(
                        severity="WARNING",
                        category="SpacesMinimapMissing",
                        message=f"minimap.png missing for manifest space {space_name!r}",
                    )
                )

    return report


class _LogCaptureHandler(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.WARNING)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(record.getMessage())


def _decode_build_string(build_str: str) -> dict[str, Any]:
    raw = base64.b64decode(unquote(build_str))
    data = zlib.decompress(raw, -zlib.MAX_WBITS)
    return json.loads(data.decode("utf-8"))


def run_smoke(replay_paths: list[str]) -> HealthReport:
    """Run strict=True parse + protocol drift + ShipBuilder + QuickCommand smoke checks."""
    report = HealthReport(mode="smoke")
    expanded: list[str] = []
    for item in replay_paths:
        if any(ch in item for ch in "*?"):
            expanded.extend(sorted(glob.glob(item)))
        else:
            expanded.append(item)

    if not expanded:
        report.findings.append(
            Finding(severity="ERROR", category="NoReplays", message="No replay files supplied")
        )
        return report

    checked = 0
    for rpath in expanded:
        checked += 1
        rname = os.path.basename(rpath)
        capture = _LogCaptureHandler()
        wows_logger = logging.getLogger("replay_unpack.clients.wows.battle_controller")
        wows_logger.addHandler(capture)
        try:
            with open(rpath, "rb") as fp:
                info = ReplayParser(
                    fp,
                    strict=True,
                    parse_config=ParseConfig(enable_a_mechanics=True),
                ).get_info()
        except Exception as exc:
            report.findings.append(
                Finding(
                    severity="CRITICAL",
                    category="StrictParseError",
                    message=f"{rname}: strict=True failed with {type(exc).__name__}: {exc}",
                )
            )
            continue
        finally:
            wows_logger.removeHandler(capture)

        if info.get("error") is not None or info.get("hidden") is None:
            report.findings.append(
                Finding(
                    severity="CRITICAL",
                    category="ReplayError",
                    message=f"{rname}: error={info.get('error')!r}",
                )
            )
            continue

        unknown_deaths = [m for m in capture.messages if "Unknown death type" in m]
        if unknown_deaths:
            report.findings.append(
                Finding(
                    severity="ERROR",
                    category="UnknownDeathReason",
                    message=f"{rname}: {len(unknown_deaths)} unknown DeathReason warning(s)",
                    detail={"warnings": unknown_deaths[:5]},
                )
            )

        rd = info["hidden"]["replay_data"]
        if not rd.events:
            report.findings.append(
                Finding(
                    severity="CRITICAL",
                    category="EmptyEvents",
                    message=f"{rname}: 0 event frames parsed",
                )
            )
            continue

        # Abilities non-empty rate >= 80%
        total_players = len(rd.player_info)
        non_empty_abils = sum(
            1 for p in rd.player_info.values() if any(a > 0 for a in (p.abilities or ()))
        )
        abil_ratio = (non_empty_abils / total_players) if total_players else 0.0
        if total_players > 0 and abil_ratio < 0.80:
            report.findings.append(
                Finding(
                    severity="ERROR",
                    category="AbilitiesRateLow",
                    message=(
                        f"{rname}: abilities non-empty rate {abil_ratio:.1%} < 80% "
                        f"({non_empty_abils}/{total_players})"
                    ),
                )
            )

        # Load versioned resources for abilities & ShipBuilder checks
        resman = ResourceManager(rd.game_version)
        abilities_json = {}
        try:
            abilities_json = resman.load_json("abilities.json")
        except Exception as exc:
            report.findings.append(
                Finding(
                    severity="WARNING",
                    category="AbilitiesJsonMissing",
                    message=f"{rname}: cannot load abilities.json for {rd.game_version}: {exc}",
                )
            )

        # Check triggered consumables hit abilities.json (when ship is present)
        if abilities_json:
            ship_by_vid = {p.ship_id: p.ship_params_id for p in rd.player_info.values()}
            clan_map = abilities_json.get("clan", {})
            triggered_total = 0
            triggered_hits = 0
            for ev in rd.events.values():
                for vid, clist in ev.evt_consumable.items():
                    spid = ship_by_vid.get(vid)
                    ship_ab = abilities_json.get(spid) if spid is not None else None
                    id_map = ship_ab.get("id_to_index", {}) if isinstance(ship_ab, dict) else {}
                    for c in clist:
                        if not id_map:
                            continue
                        triggered_total += 1
                        cid = c.consumable_id
                        if (
                            cid in id_map
                            or str(cid) in id_map
                            or cid in clan_map
                            or str(cid) in clan_map
                        ):
                            triggered_hits += 1
            if triggered_total > 0 and (triggered_hits / triggered_total) < 0.5:
                report.findings.append(
                    Finding(
                        severity="WARNING",
                        category="ConsumableMismatch",
                        message=(
                            f"{rname}: consumable trigger hit rate low "
                            f"({triggered_hits}/{triggered_total})"
                        ),
                    )
                )

        # ShipBuilder check for owner
        owner = rd.player_info.get(rd.owner_id)
        if owner is not None:
            try:
                sb = ShipBuilder(resman)
                _ship_idx, build_str = sb.get_build(owner)
                decoded = _decode_build_string(build_str)
                bad_sigs = [
                    s
                    for s in decoded.get("Signals", [])
                    if not str(s).startswith(COMBAT_SIGNAL_PREFIX)
                ]
                if bad_sigs:
                    report.findings.append(
                        Finding(
                            severity="ERROR",
                            category="ShipBuilderInvalidSignals",
                            message=f"{rname}: non-Flags signals in build: {bad_sigs}",
                        )
                    )
                if sb._crews and owner.crew_params_id > 0:
                    expected_cap = sb._crews.get(owner.crew_params_id) or sb._crews.get(
                        str(owner.crew_params_id)
                    )
                    if expected_cap and expected_cap != DEFAULT_CAPTAIN_INDEX:
                        if decoded.get("Captain") == DEFAULT_CAPTAIN_INDEX:
                            report.findings.append(
                                Finding(
                                    severity="ERROR",
                                    category="ShipBuilderDefaultCaptain",
                                    message=(
                                        f"{rname}: owner captain fell back to "
                                        f"{DEFAULT_CAPTAIN_INDEX}"
                                    ),
                                )
                            )
            except KeyError as exc:
                # Acceptable only for removed event ships absent from ships.json
                report.findings.append(
                    Finding(
                        severity="WARNING",
                        category="ShipBuilderMissingShip",
                        message=f"{rname}: ShipBuilder skipped unknown ship: {exc}",
                    )
                )
            except Exception as exc:
                report.findings.append(
                    Finding(
                        severity="ERROR",
                        category="ShipBuilderFailed",
                        message=f"{rname}: ShipBuilder.get_build failed: {exc}",
                    )
                )

        # QuickCommand sanity check
        qcs = info["hidden"].get("quick_commands", ())
        for _t, _sender, payload in qcs:
            if isinstance(payload, bytes | bytearray):
                if len(payload) > 64:
                    report.findings.append(
                        Finding(
                            severity="ERROR",
                            category="QuickCommandOversize",
                            message=f"{rname}: quick command payload len={len(payload)} > 64",
                        )
                    )
            elif isinstance(payload, tuple):
                if len(payload) != 5 or payload[0] != "legacy5":
                    report.findings.append(
                        Finding(
                            severity="ERROR",
                            category="QuickCommandMalformed",
                            message=f"{rname}: malformed legacy quick command: {payload!r}",
                        )
                    )
            else:
                report.findings.append(
                    Finding(
                        severity="ERROR",
                        category="QuickCommandType",
                        message=(
                            f"{rname}: unexpected quick command payload type "
                            f"{type(payload).__name__}"
                        ),
                    )
                )

    report.metrics["replays_checked"] = checked
    return report


def _print_report(report: HealthReport, as_json: bool = False) -> None:
    if as_json:
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
        return
    d = report.to_dict()
    status = "PASS" if d["ok"] else "FAIL"
    print(
        f"[protocol_health:{report.mode}] {status} | "
        f"counts={d['counts']} | metrics={d['metrics']}"
    )
    for f in report.findings:
        print(f"  [{f.severity}] {f.category}: {f.message}")


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="WoWS protocol health checker (diff / audit / smoke)"
    )
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    sub = parser.add_subparsers(dest="command", required=True)

    p_diff = sub.add_parser("diff", help="Compare two entity_defs versions")
    p_diff.add_argument("old_ver", help="Old version (e.g. 15_10_0) or directory path")
    p_diff.add_argument("new_ver", help="New version (e.g. 15_11_0) or directory path")

    p_audit = sub.add_parser("audit", help="Audit GameParams, icons, and spaces manifest")
    p_audit.add_argument("--gameparams", default=None, help="Path to GameParams.data")
    p_audit.add_argument("--resources-dir", default=None, help="Path to renderer/resources")
    p_audit.add_argument("--version", default="15_11_0", help="Version for buildings.json check")

    p_smoke = sub.add_parser("smoke", help="Strict replay parse & drift smoke checks")
    p_smoke.add_argument(
        "--replay",
        action="append",
        required=True,
        help="Replay file path or glob (can be repeated)",
    )

    p_all = sub.add_parser("all", help="Run diff, audit, and optional smoke checks together")
    p_all.add_argument("--old-ver", default=None, help="Old version for schema diff")
    p_all.add_argument("--new-ver", default=None, help="New version for schema diff")
    p_all.add_argument("--gameparams", default=None, help="Path to GameParams.data")
    p_all.add_argument("--resources-dir", default=None, help="Path to renderer/resources")
    p_all.add_argument("--version", default="15_11_0", help="Version for buildings.json check")
    p_all.add_argument("--replay", action="append", default=[], help="Optional replay(s) for smoke")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    if args.command == "all":
        reports: list[HealthReport] = []
        if args.old_ver and args.new_ver:
            reports.append(run_diff(args.old_ver, args.new_ver))
        reports.append(
            run_audit(
                gameparams_path=args.gameparams,
                resources_dir=args.resources_dir,
                version=args.version,
            )
        )
        if args.replay:
            reports.append(run_smoke(args.replay))
        if args.json:
            print(json.dumps([r.to_dict() for r in reports], ensure_ascii=False, indent=2))
        else:
            for r in reports:
                _print_report(r, as_json=False)
        return 1 if any(r.has_critical_or_error for r in reports) else 0

    if args.command == "diff":
        report = run_diff(args.old_ver, args.new_ver)
    elif args.command == "audit":
        report = run_audit(
            gameparams_path=args.gameparams,
            resources_dir=args.resources_dir,
            version=args.version,
        )
    elif args.command == "smoke":
        report = run_smoke(args.replay)
    else:
        raise ValueError(f"Unknown command: {args.command}")

    _print_report(report, as_json=args.json)
    return 1 if report.has_critical_or_error else 0


if __name__ == "__main__":
    raise SystemExit(main())
