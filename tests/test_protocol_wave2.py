import copy
import glob
import gzip
import io
import json
import logging
import os
import struct
import subprocess
import time
import warnings
from pathlib import Path

import pytest

from create_data import generate_all
from renderer.data import (
    AirDrop,
    BattleResult,
    DropZone,
    Events,
    Minefield,
    Missile,
    OilLeak,
    OwnerTactical,
    ParseConfig,
    PlayerInfo,
    PullTarget,
    ReplayData,
    ShellHitDetail,
    SonarPing,
    UniqueTrigger,
    Vehicle,
    WeatherSnapshot,
)
from renderer.resman import ResourceManager, _apply_json_patch_inplace
from renderer.shipbuilder import ShipBuilder
from renderer_data.gameparams import GameParamsRepository, clear_cache
from renderer_data.generators.abilities import ability_type_to_id
from renderer_data.generators.exterior import get_flag_exteriors
from renderer_data.generators.i18n_strings import create_i18n_strings_data
from replay_parser import ReplayParser
from replay_unpack.core.entity import Entity
from replay_unpack.core.entity_def.data_types.math import Vector3
from replay_unpack.core.entity_def.data_types.other import Blob, UserType
from replay_unpack.core.entity_def.definitions import Definitions
from tools import protocol_health, update_game_data

REPO_ROOT = Path(__file__).resolve().parent.parent
REPLAY_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "replays"))


def _locate_local_resource(filename: str) -> Path | None:
    """Resolve optional local resources/<filename> in repo root or parent main worktree."""
    direct = REPO_ROOT / "resources" / filename
    if direct.is_file():
        return direct
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "--git-common-dir"],
            cwd=str(REPO_ROOT),
            text=True,
        ).strip()
        common_git = Path(out)
        if not common_git.is_absolute():
            common_git = (REPO_ROOT / common_git).resolve()
        candidate = common_git.parent / "resources" / filename
        if candidate.is_file():
            return candidate
    except Exception:
        pass
    return None


def _parse_replay(name: str, cfg: ParseConfig | None = None):
    path = os.path.join(REPLAY_DIR, name)
    with open(path, "rb") as fp:
        return ReplayParser(fp, strict=True, parse_config=cfg).get_info()


def test_user_type_nullable_zero_length_and_non_null_vector3():
    ut = UserType(Vector3(), header_size=1)

    # Zero-length header encodes None with 0 payload bytes (e.g. NULLABLE_VECTOR3)
    assert ut.create_from_stream(io.BytesIO(b"\x00")) is None

    # Non-zero length header decodes Vector3 payload cleanly
    vec_bytes = struct.pack("<Bfff", 12, 1.5, -2.25, 3.75)
    vec = ut.create_from_stream(io.BytesIO(vec_bytes))
    assert vec == pytest.approx((1.5, -2.25, 3.75))

    # Blob-backed UserType delegates directly to Blob varlen reader
    ut_blob = UserType(Blob(), header_size=1)
    assert ut_blob.create_from_stream(io.BytesIO(b"\x00")) == b""
    assert ut_blob.create_from_stream(io.BytesIO(b"\x03abc")) == b"abc"

    # Empty stream raises EOFError cleanly
    with pytest.raises(EOFError):
        ut.create_from_stream(io.BytesIO(b""))


def test_wave2_data_contract_backward_compatibility_and_defaults():
    cfg = ParseConfig()
    assert cfg.enable_a_mechanics is True
    assert cfg.enable_b_mechanics is False
    assert cfg.enable_shell_info is False

    # Positional construction of Vehicle / Events / ReplayData remains 100% backward compatible
    v = Vehicle(1, 100, 10000, True, 0, 0, 0.0, 0, True, False, 1, 0, {})
    assert v.buoyancy_state == 0
    assert v.is_rage_mode is False
    assert v.oil_leak_state == 0
    assert v.fire_penalty_end == 0.0
    assert v.battery_energy == -1.0
    assert v.shield_hp == -1

    ev = Events(
        1000, {}, {}, {}, {}, {}, [], {}, [], {}, {}, {}, {}, [], {}, {}, None, [], {}
    )
    assert ev.evt_squadron_hp is None
    assert ev.evt_sonar_pings == ()
    assert ev.evt_oil_leaks == ()
    assert ev.evt_air_drops == ()
    assert ev.evt_missiles == ()
    assert ev.evt_minefields is None
    assert ev.evt_weather is None
    assert ev.evt_drops == ()
    assert ev.evt_airships == ()
    assert ev.evt_owner_tactical is None
    assert ev.evt_unique_triggers == ()
    assert ev.evt_consumable_ends == ()

    rd = ReplayData(1, "15_11_0", "00_CO_ocean", 0, 1000, BattleResult(0, 0), 1, 2, 3, {}, {}, {})
    assert rd.extra_blocks == ()
    assert rd.airship_paths == ()
    assert rd.tasks_final == ()
    assert rd.schema_version == 2

    # Ensure all new NamedTuple types are constructible
    assert isinstance(SonarPing(1, 0.0, 0.0, 0.0), SonarPing)
    assert isinstance(OilLeak(1, 0.0, 0.0), OilLeak)
    assert isinstance(AirDrop(1, "bomb", 10, 0.0, 0.0), AirDrop)
    assert isinstance(Missile(1, 2, 0, 3, 0.0, 0.0, 0.0), Missile)
    assert isinstance(Minefield(1, 2, 0, 3, 0.0, 0.0), Minefield)
    assert isinstance(WeatherSnapshot(), WeatherSnapshot)
    assert isinstance(DropZone(1, 2, 3, 0.0, 0.0, 10.0), DropZone)
    assert isinstance(PullTarget(1, 0.0, 0, 0, 0, 0.0), PullTarget)
    assert isinstance(OwnerTactical(), OwnerTactical)
    assert isinstance(UniqueTrigger(1), UniqueTrigger)
    assert isinstance(ShellHitDetail(1.0, 2, 3, 4, 5), ShellHitDetail)


def test_a1_a7_mechanics_on_real_replays():
    # 1. 129 & 149: submarine buoyancy {0, 1, 4}, battery, oil leaks, sonar pings & launch markers
    for rname in ("129.wowsreplay", "149.wowsreplay"):
        info = _parse_replay(rname)
        rd = info["hidden"]["replay_data"]
        assert rd.schema_version == 2
        buoys = {v.buoyancy_state for ev in rd.events.values() for v in ev.evt_vehicle.values()}
        assert {0, 1, 4}.issubset(buoys), f"Expected depth states {{0,1,4}} in {rname}, got {buoys}"
        assert any(
            v.battery_energy >= 0.0 for ev in rd.events.values() for v in ev.evt_vehicle.values()
        )
        pings = [p for ev in rd.events.values() for p in ev.evt_sonar_pings]
        assert len(pings) >= 10
        assert any(p.is_launch_marker for p in pings)
        assert any(not p.is_launch_marker for p in pings)
        leaks = [o for ev in rd.events.values() for o in ev.evt_oil_leaks]
        assert len(leaks) >= 1
        air_drops = [d for ev in rd.events.values() for d in ev.evt_air_drops]
        assert any(d.kind == "depth_charge" for d in air_drops)
        if rname == "149.wowsreplay":
            cends = [c for ev in rd.events.values() for c in ev.evt_consumable_ends]
            assert len(cends) >= 1

    # 2. 1511: A3 squadron HP, A4 rage mode, A5 owner concealment & spotting
    info_1511 = _parse_replay("1511.wowsreplay")
    rd_1511 = info_1511["hidden"]["replay_data"]
    assert any(ev.evt_squadron_hp for ev in rd_1511.events.values())
    assert any(
        v.is_rage_mode for ev in rd_1511.events.values() for v in ev.evt_vehicle.values()
    )
    tacs = [ev.evt_owner_tactical for ev in rd_1511.events.values() if ev.evt_owner_tactical]
    assert len(tacs) > 100
    assert any(t.vis_ship > 0 and t.vis_plane > 0 and t.vis_smoke > 0 for t in tacs)
    assert any(len(t.spotted_ids) > 0 for t in tacs)
    # B-mechanics are OFF by default
    assert all(
        v.fire_penalty_end == 0.0
        for ev in rd_1511.events.values()
        for v in ev.evt_vehicle.values()
    )
    assert all(ev.evt_unique_triggers == () for ev in rd_1511.events.values())
    assert info_1511["hidden"]["shell_info"] == ()

    # 3. 119: A6 moving storm localWeather circle + A7 consumable interrupted
    info_119 = _parse_replay("119.wowsreplay")
    rd_119 = info_119["hidden"]["replay_data"]
    storm_frames = [
        ev.evt_weather
        for ev in rd_119.events.values()
        if ev.evt_weather and ev.evt_weather.local_zones
    ]
    assert len(storm_frames) > 500
    assert storm_frames[0].local_zones[0][3] == pytest.approx(350.0)
    assert any(ev.evt_consumable_ends for ev in rd_119.events.values())

    # 4. 120 & 136: A6 airship static paths & per-second PullTarget states
    for rname in ("120.wowsreplay", "136.wowsreplay"):
        rd = _parse_replay(rname)["hidden"]["replay_data"]
        assert len(rd.airship_paths) >= 2
        assert all(len(pts) >= 5 for _, pts in rd.airship_paths)
        airship_frames = [ev.evt_airships for ev in rd.events.values() if ev.evt_airships]
        assert len(airship_frames) > 300
        assert any(pt.progress > 0 for frame in airship_frames for pt in frame)

    # 5. 123: A6 Arms Race DropZones with resolved InteractiveZone positions & vehicle buffs
    info_123 = _parse_replay("123.wowsreplay")
    rd_123 = info_123["hidden"]["replay_data"]
    drop_frames = [ev.evt_drops for ev in rd_123.events.values() if ev.evt_drops]
    assert len(drop_frames) > 100
    assert any(dz.radius > 0 and (dz.x != 0 or dz.y != 0) for f in drop_frames for dz in f)
    assert len(info_123["hidden"]["vehicle_buffs"]) > 0

    # 6. 142: A6 Operation tasks_final & attention_markers
    info_142 = _parse_replay("142.wowsreplay")
    rd_142 = info_142["hidden"]["replay_data"]
    assert len(rd_142.tasks_final) >= 5
    assert any(t["id"] for t in rd_142.tasks_final)
    assert len(info_142["hidden"]["attention_markers"]) >= 1


def test_b1_b6_mechanics_and_version_graceful_degradation():
    cfg_b = ParseConfig(enable_a_mechanics=True, enable_b_mechanics=True, enable_shell_info=True)

    # 1410_operation: B4 missiles + privateVehicleState.missiles
    info_op = _parse_replay("1410_operation.wowsreplay", cfg=cfg_b)
    rd_op = info_op["hidden"]["replay_data"]
    missiles = [m for ev in rd_op.events.values() for m in ev.evt_missiles]
    assert len(missiles) >= 200
    assert any(
        ev.evt_owner_tactical and ev.evt_owner_tactical.missile_tubes_ready >= 0
        for ev in rd_op.events.values()
    )
    assert len(info_op["hidden"]["shell_info"]) > 100

    # Verify B4 OFF leaves evt_missiles empty
    info_op_default = _parse_replay("1410_operation.wowsreplay")
    op_default_events = info_op_default["hidden"]["replay_data"].events.values()
    assert all(ev.evt_missiles == () for ev in op_default_events)

    # 1310: B4 Vehicle.state.shield
    info_1310 = _parse_replay("1310.wowsreplay", cfg=cfg_b)
    rd_1310 = info_1310["hidden"]["replay_data"]
    assert any(
        v.shield_hp >= 0 for ev in rd_1310.events.values() for v in ev.evt_vehicle.values()
    )

    # 147: B4 Minefields (31B addMinefield + receiveMines)
    info_147 = _parse_replay("147.wowsreplay", cfg=cfg_b)
    rd_147 = info_147["hidden"]["replay_data"]
    mf_frames = [ev.evt_minefields for ev in rd_147.events.values() if ev.evt_minefields]
    assert len(mf_frames) > 50
    sample_mf = next(iter(mf_frames[-1].values()))
    assert sample_mf.owner_id > 0
    assert len(sample_mf.mines) > 0

    # 142: B3 RPF sector
    info_142 = _parse_replay("142.wowsreplay", cfg=cfg_b)
    assert any(
        ev.evt_owner_tactical and ev.evt_owner_tactical.rpf_sector >= 0
        for ev in info_142["hidden"]["replay_data"].events.values()
    )

    # 1511: B1 fire_penalty_end (>=15.2.0), B2 UniqueTrigger (>=15.6.0), B5 torp sync, B6 shell_info
    info_1511 = _parse_replay("1511.wowsreplay", cfg=cfg_b)
    rd_1511 = info_1511["hidden"]["replay_data"]
    assert any(
        v.fire_penalty_end > 0.0 for ev in rd_1511.events.values() for v in ev.evt_vehicle.values()
    )
    utrigs = [u for ev in rd_1511.events.values() for u in ev.evt_unique_triggers]
    assert any(u.skill_id == "UniqueSkillTriggerHealth1" for u in utrigs)
    assert len(info_1511["hidden"]["shell_info"]) >= 100
    assert any(ev.evt_acoustic_torpedo for ev in rd_1511.events.values())

    # Legacy replay (0.11.6) with enable_b_mechanics=True degrades gracefully with 0 errors
    info_116 = _parse_replay("116.wowsreplay", cfg=cfg_b)
    assert info_116["error"] is None
    assert len(info_116["hidden"]["replay_data"].events) > 0


def test_all_52_replays_strict_mode_with_a_mechanics_enabled(caplog):
    replays = sorted(glob.glob(os.path.join(glob.escape(REPLAY_DIR), "*.wowsreplay")))
    assert len(replays) == 52

    cfg = ParseConfig(enable_a_mechanics=True)
    with caplog.at_level(logging.WARNING):
        for rp in replays:
            with open(rp, "rb") as fp:
                info = ReplayParser(fp, strict=True, parse_config=cfg).get_info()
            assert info["error"] is None, f"Error in {rp}: {info['error']}"
            rd = info["hidden"]["replay_data"]
            assert rd.schema_version == 2
            assert len(rd.events) > 0
            assert len(rd.player_info) > 0

    unknown_deaths = [
        rec.getMessage() for rec in caplog.records if "Unknown death type" in rec.getMessage()
    ]
    assert unknown_deaths == []


def test_protocol_health_diff_audit_and_smoke():
    # 1. diff 15_10_0 -> 15_11_0 passes with 0 CRITICAL
    rep_10_11 = protocol_health.run_diff("15_10_0", "15_11_0")
    assert not rep_10_11.has_critical_or_error
    assert protocol_health.main(["diff", "15_10_0", "15_11_0"]) == 0

    # 2. diff 15_5_0 -> 15_6_0 catches breaking uniqueTriggerActivated signature as CRITICAL
    rep_5_6 = protocol_health.run_diff("15_5_0", "15_6_0")
    assert rep_5_6.has_critical_or_error
    assert any(
        f.severity == "CRITICAL" and "uniqueTriggerActivated" in f.message
        for f in rep_5_6.findings
    )
    assert protocol_health.main(["diff", "15_5_0", "15_6_0"]) == 1

    # 3. audit passes with 0 ERROR/CRITICAL (uses local GameParams.data when present)
    gp_path = _locate_local_resource("GameParams.data")
    rep_audit = protocol_health.run_audit(gameparams_path=gp_path)
    assert not rep_audit.has_critical_or_error
    if gp_path is not None:
        assert rep_audit.metrics["crews_count"] >= 600
    assert rep_audit.metrics["spaces_manifest_count"] >= 50

    # 4. smoke on 1511, 1590, 126 passes cleanly
    rep_smoke = protocol_health.run_smoke(
        [
            os.path.join(REPLAY_DIR, "1511.wowsreplay"),
            os.path.join(REPLAY_DIR, "1590.wowsreplay"),
            os.path.join(REPLAY_DIR, "126.wowsreplay"),
        ]
    )
    assert not rep_smoke.has_critical_or_error
    assert rep_smoke.metrics["replays_checked"] == 3


def test_gameparams_repository_and_all_generators_into_tmp_path(tmp_path):
    gp_path = _locate_local_resource("GameParams.data")
    mo_path = _locate_local_resource("global.mo")
    if gp_path is None or mo_path is None:
        pytest.skip("Optional unpacked resources/GameParams.data or global.mo not present in CI")

    clear_cache()
    t0 = time.perf_counter()
    res = generate_all(gp_path=gp_path, output_dir=tmp_path, mo_path=mo_path)
    cold_sec = time.perf_counter() - t0
    assert cold_sec < 15.0, f"Single-load generate_all took unexpectedly long: {cold_sec:.2f}s"

    # Cached repository lookup is near-instant and returns the exact same instance
    t1 = time.perf_counter()
    repo1 = GameParamsRepository.from_path(gp_path)
    repo2 = GameParamsRepository.from_path(gp_path)
    assert repo1 is repo2
    assert (time.perf_counter() - t1) < 0.05

    # Verify all 10 JSON datasets written and non-empty
    expected_files = (
        "ships.json",
        "planes.json",
        "projectiles.json",
        "achievements.json",
        "abilities.json",
        "modernizations.json",
        "buildings.json",
        "units.json",
        "exteriors.json",
        "crews.json",
    )
    for fname in expected_files:
        p = tmp_path / fname
        assert p.is_file() and p.stat().st_size > 100

    # abilities.json: hydrophoneWaveRadius extracted & all 9 missing consumableTypes mapped
    for ct in (
        "activeManeuvering",
        "allyShieldRegeneration",
        "planeBuff",
        "planeTacticalFighters",
        "rlsEvent",
        "shieldRegeneration",
        "smokeGeneratorHeal",
        "smokePlaneHeal",
        "tacticalFireExtinguishing",
    ):
        assert ct in ability_type_to_id
    hydro_entries = [
        av["hydrophoneWaveRadius"]
        for d in res["abilities"].values()
        if isinstance(d, dict)
        for av in d.values()
        if isinstance(av, dict) and "hydrophoneWaveRadius" in av
    ]
    assert len(hydro_entries) >= 20

    # crews.json: 676 commanders + ShipBuilder resolves real captain
    assert len(res["crews"]) >= 600
    sample_crew_id, sample_crew_idx = next(
        (cid, idx) for cid, idx in res["crews"].items() if idx != "PCW001"
    )
    rm = ResourceManager("15_11_0")
    sb = ShipBuilder(rm)
    sb._crews = res["crews"]
    p_fake = PlayerInfo(
        account_db_id=1,
        id=1,
        clan_color=0,
        clan_id=0,
        clan_tag="",
        max_health=50000,
        name="Tester",
        realm="eu",
        ship_id=100,
        team_id=0,
        is_bot=False,
        ship_params_id=next(iter(res["ships"])),
        relation=-1,
        hull=None,
        abilities=(),
        modernization=(),
        ship_components={},
        crew_params_id=sample_crew_id,
    )
    assert sb._resolve_captain(p_fake) == sample_crew_idx

    # exteriors.json: all 15 Flags (species == "Flags") present
    flags = get_flag_exteriors(repo1)
    assert len(flags) == 15
    assert all(fid in res["exteriors"] and name.startswith("PCEF") for fid, name in flags.items())

    # projectiles.json: includes Artillery, Torpedo, AND extra species (Missile, Bomb, ...)
    extra_species_seen = {
        v["species"] for v in res["projectiles"].values() if isinstance(v, dict)
    }
    for sp in ("Missile", "DepthCharge", "Bomb", "Rocket", "SkipBomb", "Mine", "PlaneSeaMine"):
        assert sp in extra_species_seen

    # i18n_strings.py: generates compact game_en.json and ships_en.json
    game_cat, ships_cat = create_i18n_strings_data(mo_path, "en", repo=repo1, output_dir=tmp_path)
    assert (tmp_path / "game_en.json").is_file()
    assert (tmp_path / "ships_en.json").is_file()
    assert len(game_cat["maps"]) >= 50
    assert len(game_cat["tasks"]) >= 100
    assert ships_cat.get("PJSB018") == "Yamato"


def test_update_game_data_s3_delta_defs_store_dry_run_and_wrappers(tmp_path):
    # 1. JSON delta patch round-trip against resman._apply_json_patch_inplace
    base = {
        "100": {"name": "OLD", "stats": {"hp": 100, "old_key": 1}},
        "200": {"name": "REMOVED"},
        "300": {"nested": {"a": 1}},
        "400": "plain_str",
    }
    target = {
        "100": {"name": "NEW", "stats": {"hp": 120, "new_key": 2}},
        "300": {"nested": {}},
        "400": {"switched": True},
        "500": {"__del__": True},  # edge case: literal sentinel dict as payload
    }
    patch = update_game_data.compute_json_patch(base, target)
    reconstructed = _apply_json_patch_inplace(copy.deepcopy(base), patch)
    assert reconstructed == target

    # 2. defs_store ingest ignores component_defs/user_data_object_defs and yields valid Definitions
    fake_scripts = tmp_path / "extract" / "scripts"
    (fake_scripts / "entity_defs" / "interfaces").mkdir(parents=True)
    (fake_scripts / "component_defs").mkdir(parents=True)
    (fake_scripts / "component_defs" / "Unused.def").write_text("<root/>", encoding="utf-8")

    # Copy real 15_11_0 definitions out of defs_store into fake_scripts
    real_defs = Definitions(
        str(REPO_ROOT / "src" / "replay_unpack" / "clients" / "wows" / "versions" / "15_11_0")
    )
    for rel in real_defs._store._manifest:
        dst = tmp_path / "extract" / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(real_defs._store.read_bytes(rel))

    mock_wows_client = tmp_path / "wows_client"
    ingest_res = update_game_data.ingest_defs_to_store(
        fake_scripts, "15_12_0", mock_wows_client, dry_run=False
    )
    assert ingest_res["total_files"] == len(real_defs._store._manifest)
    assert "scripts/component_defs/Unused.def" not in ingest_res["manifest"]["files"]
    reloaded = Definitions(str(mock_wows_client / "versions" / "15_12_0"))
    assert reloaded.get_entity_def_by_name("Avatar").get_name() == "Avatar"

    # 3. S3 keyframe + delta writing
    gen_dir = tmp_path / "gen"
    gen_dir.mkdir()
    (gen_dir / "buildings.json").write_text(json.dumps({"1": "AirBase"}), encoding="utf-8")
    rvers = tmp_path / "rvers"
    written_kf = update_game_data.write_s3_version_resources(
        gen_dir, "16_0_0", rvers, use_s3_delta=True
    )
    assert "buildings.json.gz" in written_kf
    kf_path = rvers / "16_0_0" / "resources" / "buildings.json.gz"
    with gzip.open(kf_path, "rt", encoding="utf-8") as gf:
        assert json.load(gf) == {"1": "AirBase"}

    # Forward delta referencing 15_11_0 (real packaged base)
    rvers_delta = tmp_path / "rvers_delta"
    (rvers_delta / "15_11_0" / "resources").mkdir(parents=True)
    written_delta = update_game_data.write_s3_version_resources(
        gen_dir, "15_12_0", rvers_delta, use_s3_delta=True
    )
    assert "buildings.delta.json.gz" in written_delta
    delta_path = rvers_delta / "15_12_0" / "resources" / "buildings.delta.json.gz"
    with gzip.open(delta_path, "rt", encoding="utf-8") as df:
        env = json.load(df)
    assert env["__base__"] == "15_11_0"
    base_1511 = ResourceManager("15_11_0")._load_raw_json_for_version(
        "15_11_0", "buildings.json", None, set()
    )
    assert _apply_json_patch_inplace(copy.deepcopy(base_1511), env["__patch__"]) == {
        "1": "AirBase"
    }

    # 4. Dry-run never mutates mock WoWS installation directory
    mock_game = tmp_path / "WoWS"
    (mock_game / "bin" / "123456" / "idx").mkdir(parents=True)
    (mock_game / "res_packages").mkdir(parents=True)
    mock_repo = tmp_path / "repo"
    mock_repo.mkdir()
    (mock_repo / "wowsunpack.exe").write_bytes(b"stub")
    before_tree = sorted(str(p.relative_to(mock_game)) for p in mock_game.rglob("*"))
    rc = update_game_data.main(
        [
            "--wows-path",
            str(mock_game),
            "--version",
            "15.12.0",
            "--dry-run",
            "--repo-root",
            str(mock_repo),
        ]
    )
    assert rc == 0
    after_tree = sorted(str(p.relative_to(mock_game)) for p in mock_game.rglob("*"))
    assert before_tree == after_tree

    # 5. update_zh.py & update_en.py emit DeprecationWarning and forward cleanly
    import update_en
    import update_zh

    for mod in (update_zh, update_en):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always", DeprecationWarning)
            rc_wrap = mod.main(
                [
                    "--wows-path",
                    str(mock_game),
                    "--version",
                    "15.12.0",
                    "--dry-run",
                    "--repo-root",
                    str(mock_repo),
                ]
            )
        assert rc_wrap == 0
        assert any(issubclass(w.category, DeprecationWarning) for w in caught)


def test_refactored_tools_scripts_have_no_hardcoded_paths_and_use_instance_hooks():
    tool_scripts = [
        "analyze_breakdown.py",
        "analyze_burn_intervals.py",
        "analyze_cases.py",
        "analyze_drops.py",
        "analyze_replay_damage.py",
        "calc_all_players.py",
        "final_reconstruction.py",
        "test_attribution.py",
    ]
    for name in tool_scripts:
        text = (REPO_ROOT / "tools" / name).read_text(encoding="utf-8")
        assert "20260907_123622" not in text, f"Hardcoded replay remains in tools/{name}"
        assert "F:\\[工具]" not in text, f"Hardcoded drive path remains in tools/{name}"
        assert (
            "Entity.subscribe_" not in text
        ), f"Class-global subscribe remains in tools/{name}"
        assert (
            "ReplayPlayer._process_packet =" not in text
        ), f"Global monkeypatch remains in tools/{name}"
        assert "argparse" in text

    # Run representative scripts and verify non-zero hook callbacks & clean global registry
    from tools import analyze_breakdown, analyze_drops, calc_all_players

    Entity.clear_subscriptions()
    sample = os.path.join(REPLAY_DIR, "1511.wowsreplay")
    res_bd = analyze_breakdown.analyze_breakdown(sample)
    assert res_bd["history_count"] > 100
    res_dr = analyze_drops.analyze_drops(sample, limit=5)
    assert res_dr["total_drops"] > 20
    res_calc = calc_all_players.calc_all_players(sample)
    assert res_calc["events_count"] > 100
    assert not Entity._methods_subscriptions
    assert not Entity._properties_subscriptions
    assert not Entity._nested_properties_subscription
