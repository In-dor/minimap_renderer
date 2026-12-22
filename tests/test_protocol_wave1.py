import concurrent.futures
import glob
import importlib
import io
import json
import logging
import os
import struct
import zlib

import pytest

from renderer.data import PlayerInfo, Skills, Units, Vehicle
from replay_parser import ReplayParser
from replay_unpack.clients.wows.battle_controller import BattleController, _pack_shot_id
from replay_unpack.clients.wows.constants import DEATH_TYPES
from replay_unpack.clients.wows.helper import (
    VERSIONS_DIR,
    get_controller,
    get_definitions,
)
from replay_unpack.clients.wows.network.packets import (
    PACKETS_MAPPING,
    PACKETS_MAPPING_12_6_0,
    EntityCreate,
    PlayerPosition,
    PostBattleResults,
)
from replay_unpack.clients.wows.player import ReplayPlayer
from replay_unpack.clients.wows.protocol_profiles import get_protocol_profile
from replay_unpack.core.entity import Entity, SubscriptionRegistry
from replay_unpack.core.entity_def.bit_reader import BitReader
from replay_unpack.core.entity_def.data_types.nested_types import PyFixedList
from replay_unpack.core.entity_def.data_types.numeric import UInt8
from replay_unpack.core.entity_def.data_types.other import Array, Blob, Python, String
from replay_unpack.core.network.net_packet import NetPacket
from replay_unpack.core.packets.NestedProperty import NestedProperty
from replay_unpack.replay_reader import (
    REPLAY_SIGNATURE,
    TYPE_TO_KEY,
    ReplayReader,
    decompress_replay_data,
)

try:
    from Cryptodome.Cipher import Blowfish
except ImportError:
    from Crypto.Cipher import Blowfish

REPLAY_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "replays"))


def _legacy_decrypt_reference(dirty_data: bytes, replay_type: str = "wowsreplay") -> bytes:
    """Reference block-by-block Blowfish-ECB + 64-bit XOR decryption."""
    blowfish = Blowfish.new(TYPE_TO_KEY[replay_type], Blowfish.MODE_ECB)
    out = io.BytesIO()
    prev = None
    for i in range(0, len(dirty_data), 8):
        if i == 0:
            continue
        chunk = dirty_data[i:i + 8]
        if len(chunk) < 8:
            break
        (block,) = struct.unpack("q", blowfish.decrypt(chunk))
        if prev:
            block ^= prev
        prev = block
        out.write(struct.pack("q", block))
    return out.getvalue()


def test_blowfish_batch_decrypt_matches_legacy_and_handles_truncation():
    replay_path = os.path.join(REPLAY_DIR, "1511.wowsreplay")
    reader = ReplayReader(replay_path)
    with open(replay_path, "rb") as f:
        assert f.read(4) == REPLAY_SIGNATURE
        (blocks_count,) = struct.unpack("<i", f.read(4))
        for _ in range(blocks_count):
            (bsize,) = struct.unpack("<i", f.read(4))
            f.read(bsize)
        raw_encrypted = f.read()

    expected = _legacy_decrypt_reference(raw_encrypted)
    actual = reader._decrypt_data(raw_encrypted)
    assert actual == expected

    # Unaligned trailing bytes (<8B) must be truncated cleanly instead of raising ValueError
    unaligned = raw_encrypted + b"\xaa\xbb\xcc"
    assert reader._decrypt_data(unaligned) == expected

    # Short inputs <= 8 bytes return empty bytes cleanly
    assert reader._decrypt_data(b"") == b""
    assert reader._decrypt_data(b"12345678") == b""
    assert reader._decrypt_data(b"123456789abc") == b""


def test_decompress_truncation_rescue_and_net_packet_truncation():
    payload = b"hello world! " * 200
    compressed = zlib.compress(payload)
    # Truncate the last 6 bytes (missing adler32 trailer + tail)
    truncated = compressed[:-6]
    salvaged = decompress_replay_data(truncated)
    assert salvaged
    assert payload.startswith(salvaged)

    # Truncated NetPacket header/payload must raise EOFError and be handled in non-strict mode
    with pytest.raises(EOFError):
        NetPacket(io.BytesIO(b"\x01\x02\x03"))
    with pytest.raises(EOFError):
        NetPacket(io.BytesIO(struct.pack("<IIf", 100, 0x0A, 1.0) + b"\x00" * 10))

    # Build a replay stream with one valid Version packet followed by a truncated header
    version_payload = struct.pack("<I", 7) + b"15,11,0"
    good_pkt = struct.pack("<IIf", len(version_payload), 0x16, 0.5) + version_payload
    truncated_stream = good_pkt + b"\x10\x00\x00"

    player = ReplayPlayer(["15", "11", "0"])
    player.play(truncated_stream, strict_mode=False)
    assert player._battle_controller._version == "15,11,0"

    player_strict = ReplayPlayer(["15", "11", "0"])
    with pytest.raises(EOFError):
        player_strict.play(truncated_stream, strict_mode=True)


def test_bit_reader_and_bw_varlen_and_array_allow_none():
    # BitReader.bits_required accuracy including huge powers of 2
    assert BitReader.bits_required(0) == 0
    assert BitReader.bits_required(1) == 0
    assert BitReader.bits_required(2) == 1
    assert BitReader.bits_required(3) == 2
    assert BitReader.bits_required(4) == 2
    assert BitReader.bits_required(5) == 3
    assert BitReader.bits_required(256) == 8
    assert BitReader.bits_required(257) == 9
    assert BitReader.bits_required(1 << 53) == 53

    # Multi-byte bit extraction and get_rest()
    br = BitReader(bytes([0b10110010, 0b11001101, 0x7F]))
    assert br.get(1) == 1
    assert br.get(3) == 0b011
    assert br.get(6) == 0b001011
    assert br.bytes_read == 2
    assert br.get_rest() == b"\x7f"

    with pytest.raises(EOFError):
        BitReader(b"").get(1)

    # BigWorld 24-bit length (>65535 bytes) shared across Blob, String, Python
    big_len = 70000
    big_bytes = b"A" * big_len
    encoded = bytes([0xFF]) + big_len.to_bytes(3, "little") + big_bytes
    assert Blob().create_from_stream(io.BytesIO(encoded)) == big_bytes
    assert String().create_from_stream(io.BytesIO(encoded)) == "A" * big_len
    assert Python().create_from_stream(io.BytesIO(encoded)) == big_bytes

    # Fixed-size Array with allow_none=True
    arr_nullable = Array(UInt8(), array_size=2, allow_none=True)
    assert arr_nullable.create_from_stream(io.BytesIO(b"\x00")) is None
    assert list(arr_nullable.create_from_stream(io.BytesIO(b"\x01\x0a\x0b"))) == [10, 11]


def test_nested_property_4byte_payload_and_empty_slice_notification():
    # 1. Payload >= 256 bytes uses full 4-byte uint32 payload_size
    large_payload = b"\x00" * 300
    raw = struct.pack("<IBI", 12345, 0, len(large_payload)) + large_payload
    pkt = NestedProperty(io.BytesIO(raw))
    assert pkt.entity_id == 12345
    assert pkt.is_slice is False
    assert pkt.payload_size == 300
    assert len(pkt.payload) == 300

    # 2. Empty-slice deletion must still notify set_client_nested_property
    defs = get_definitions("15_11_0")
    reg = SubscriptionRegistry()
    received = []
    reg.subscribe_nested_property_change(
        "SmokeScreen", "points", lambda ent, obj: received.append(list(obj))
    )
    smoke_ent = Entity(999, defs.get_entity_def_by_name("SmokeScreen"), subscriptions=reg)
    points_prop_idx = next(
        i for i, p in enumerate(smoke_ent.client_properties) if p.get_name() == "points"
    )
    smoke_list = PyFixedList(UInt8(), [(1.0, 0.0, 2.0), (3.0, 0.0, 4.0)])
    smoke_ent.properties["client"]["points"] = smoke_list

    # Build NestedProperty bit payload for slice deletion [0:1] on SmokeScreen.points
    prop_bits = BitReader.bits_required(len(smoke_ent.client_properties))
    slice_bits = BitReader.bits_required(len(smoke_list) + 1)
    bits = []
    bits.append(1)  # continue walking from entity
    for b in range(prop_bits - 1, -1, -1):
        bits.append((points_prop_idx >> b) & 1)
    bits.append(0)  # stop walking (arrived at PyFixedList)
    for idx_val in (0, 1):
        for b in range(slice_bits - 1, -1, -1):
            bits.append((idx_val >> b) & 1)
    while len(bits) % 8 != 0:
        bits.append(0)
    payload_bytes = bytes(
        sum(bits[i + j] << (7 - j) for j in range(8)) for i in range(0, len(bits), 8)
    )
    del_pkt = NestedProperty(
        io.BytesIO(struct.pack("<IBI", 999, 1, len(payload_bytes)) + payload_bytes)
    )
    del_pkt.read_and_apply(smoke_ent)
    assert len(smoke_list) == 1
    assert received == [[(3.0, 0.0, 4.0)]]


def test_common_cmd_5arg_and_modern_contract_no_oom():
    player = ReplayPlayer(["12", "6", "0"])
    player._current_packet_time = 42.5
    # Legacy 5-arg call where args[1] is a huge 805M player_id — must NOT call bytes(int)!
    player._on_common_cmd(None, 0, 805979729, 18, 564, 730)
    assert player.quick_commands == [
        (42.5, 805979729, ("legacy5", False, 18, 564, 730))
    ]

    # Modern 12.7+ bytes payload with length cap at 64 bytes
    player2 = ReplayPlayer(["15", "11", "0"])
    player2._current_packet_time = 10.0
    player2._on_common_cmd(None, playerId=12345, command=b"\x10\x00\x00")
    player2._on_common_cmd(None, playerId=12345, command=b"\x12" * 200)
    # Invalid non-bytes payload is safely ignored (no OOM)
    player2._on_common_cmd(None, playerId=12345, command=999_999_999)
    assert len(player2.quick_commands) == 2
    assert player2.quick_commands[0] == (10.0, 12345, b"\x10\x00\x00")
    assert player2.quick_commands[1] == (10.0, 12345, b"\x12" * 64)


def test_player_position_fix_and_packets_mapping_0x22():
    assert PACKETS_MAPPING[0x22] is NestedProperty
    assert PACKETS_MAPPING_12_6_0[0x22] is PostBattleResults
    assert PACKETS_MAPPING_12_6_0[0x23] is NestedProperty

    player = ReplayPlayer(["15", "11", "0"])
    defs = get_definitions("15_11_0")
    veh = Entity(101, defs.get_entity_def_by_name("Vehicle"), subscriptions=player.subscriptions)
    av = Entity(202, defs.get_entity_def_by_name("Avatar"), subscriptions=player.subscriptions)
    player._battle_controller.create_entity(veh)
    player._battle_controller.create_entity(av)

    # Regular update for entityId1 when entityId2 == 0 (previously dropped by `!= (0,)`)
    pkt_self = PlayerPosition(
        io.BytesIO(struct.pack("<iiffffff", 101, 0, 12.5, 0.0, -34.5, 1.25, 0.1, 0.2))
    )
    player._process_packet(pkt_self, 5.0)
    assert (veh.position.x, veh.position.z) == pytest.approx((12.5, -34.5))
    assert veh.yaw == pytest.approx(1.25)

    # Linked update when entityId2 != 0 copies master position to slave
    pkt_link = PlayerPosition(
        io.BytesIO(struct.pack("<iiffffff", 202, 101, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0))
    )
    player._process_packet(pkt_link, 5.5)
    assert (av.position.x, av.position.z) == pytest.approx((12.5, -34.5))
    assert av.yaw == pytest.approx(1.25)

    # PostBattleResults 0x22 parsing
    pb_bytes = json.dumps({"winner": 1}).encode("utf-8")
    pb_pkt = PostBattleResults(io.BytesIO(struct.pack("<I", len(pb_bytes)) + pb_bytes))
    player._process_packet(pb_pkt, 600.0)
    assert player.post_battle == {"winner": 1}


def test_entity_create_defers_callbacks_until_after_create_entity():
    events_order = []

    def hooks(reg: SubscriptionRegistry):
        reg.subscribe_property_change(
            "Building",
            "isAlive",
            lambda ent, val: events_order.append(("isAlive", ent.id, bool(val))),
        )
        reg.subscribe_property_change(
            "Building",
            "isSuppressed",
            lambda ent, val: events_order.append(("isSuppressed", ent.id, bool(val))),
        )

    player = ReplayPlayer(["15", "11", "0"], hooks=hooks)
    defs = get_definitions("15_11_0")
    b_spec = defs.get_entity_def_by_name("Building")
    b_type_idx = next(
        idx + 1
        for idx, ed in defs._entity_defs_by_index.items()
        if ed.get_name() == "Building"
    )
    prop_idx = {p.get_name(): i for i, p in enumerate(b_spec._client_properties)}

    orig_create = player._battle_controller.create_entity

    def spy_create(ent):
        # All initial properties must already be decoded before create_entity runs
        assert "isAlive" in ent.properties["client"]
        assert "isSuppressed" in ent.properties["client"]
        assert "paramsId" in ent.properties["client"]
        events_order.append(("create_entity", ent.id))
        orig_create(ent)

    player._battle_controller.create_entity = spy_create

    # Encode 3 initial properties in order: isAlive=1, isSuppressed=1, paramsId=4266949552
    state_buf = bytearray()
    state_buf.append(3)  # count
    state_buf += struct.pack("<BB", prop_idx["isAlive"], 1)
    state_buf += struct.pack("<BB", prop_idx["isSuppressed"], 1)
    state_buf += struct.pack("<BI", prop_idx["paramsId"], 4266949552)

    pkt_stream = io.BytesIO(
        struct.pack("<ihii", 777001, b_type_idx, 0, 1)
        + struct.pack("<ffffff", 10.0, 0.0, 20.0, 0.0, 0.0, 0.0)
        + struct.pack("<I", len(state_buf))
        + bytes(state_buf)
    )
    pkt = EntityCreate(pkt_stream)
    player._process_packet(pkt, 1.0)

    assert events_order == [
        ("create_entity", 777001),
        ("isAlive", 777001, True),
        ("isSuppressed", 777001, True),
    ]
    assert 777001 in player._battle_controller.entities
    assert player._battle_controller._dict_building[777001].is_suppressed is True


def test_data_models_units_overflow_skills_immutable_vehicle_order_and_shot_id():
    # Skills default values are immutable tuples
    s1 = Skills()
    s2 = Skills()
    for field in Skills._fields:
        assert isinstance(getattr(s1, field), tuple)
        assert getattr(s1, field) == ()
        assert s1.by_species(field) == ()
    assert s1 == s2

    # Vehicle.__lt__ is a strict weak ordering
    combos = [
        Vehicle(i, i, 100, alive, 0, 0, 0.0, 0, vis, False, 0, 0, {})
        for i, (alive, vis) in enumerate(
            [(False, False), (False, True), (True, False), (True, True)]
        )
    ]
    for a in combos:
        assert not (a < a)  # irreflexivity
        for b in combos:
            if a < b:
                assert not (b < a)  # asymmetry
                for c in combos:
                    if b < c:
                        assert a < c  # transitivity
    assert sorted(reversed(combos)) == combos

    # shot_id packing prevents string-concatenation collisions like (12, 345) vs (123, 45)
    assert _pack_shot_id(12, 345) != _pack_shot_id(123, 45)
    assert _pack_shot_id(12, 345) == (12 << 16) | 345

    # Units overflow stored in PlayerInfo.extra_units (e.g. hypothetical 17-slot shipConfig)
    bc = BattleController(version="15_11_0")
    bc._vehicle_to_id[777] = 1
    bc._dict_info[1] = PlayerInfo(
        account_db_id=1,
        id=1,
        clan_color=0,
        clan_id=0,
        clan_tag="",
        max_health=10000,
        name="Test",
        realm="eu",
        ship_id=777,
        team_id=0,
        is_bot=False,
        ship_params_id=100,
        relation=-1,
        hull=None,
        abilities=(),
        modernization=(),
        ship_components={},
    )
    units_17 = tuple(range(100, 117))
    cfg = bytearray()
    cfg += struct.pack("<LLLL", 1, 100, 50, len(units_17))
    cfg += struct.pack(f"<{len(units_17)}L", *units_17)
    cfg += struct.pack("<L", 0)  # ext (>=13.2)
    cfg += struct.pack("<L", 0)  # modernizations
    cfg += struct.pack("<L", 0)  # signals
    cfg += struct.pack("<LL", 0, 0)  # supply, camo_len
    cfg += struct.pack("<L", 0)  # post_camo (>=15.9)
    cfg += struct.pack("<LL", 1, 99999)  # abilities
    parsed = bc._parse_ship_config(bytes(cfg))
    assert parsed["units"] == Units(*units_17[: len(Units._fields)])
    assert parsed["extra_units"] == (115, 116)
    assert parsed["abilities"] == (99999,)


def test_controller_defensive_guards_and_no_duplicate_subscriptions():
    bc = BattleController(version="15_11_0")
    # Duplicate receive_addMinimapSquadron subscription must be gone
    assert len(bc._subscriptions.methods["Avatar_receive_addMinimapSquadron"]) == 1

    # Empty _durations and observer/empty _owner must not crash get_info()
    info = bc.get_info()
    rd = info["replay_data"]
    assert rd.owner_vehicle_id == 0
    assert rd.owner_id == 0

    # captureLogic is None must not crash _set_caps
    defs = get_definitions("15_11_0")
    iz = Entity(
        500, defs.get_entity_def_by_name("InteractiveZone"), subscriptions=bc._subscriptions
    )
    bc._set_caps(iz, {"controlPoint": {"index": 0, "type": 1}, "captureLogic": None})
    assert bc._dict_control == {}

    # Multi-faction / uninitialized _dict_score must not raise KeyError
    bc._set_score(None, {"teamId": 0, "score": 150})
    bc._set_score(None, {"teamId": 2, "score": 300})
    assert bc._dict_score[0].score == 150
    assert bc._dict_score[1].score == 300

    # SmokeScreen update in create_entity writes back _replace result
    smoke = Entity(888, defs.get_entity_def_by_name("SmokeScreen"), subscriptions=bc._subscriptions)
    smoke.properties["client"]["radius"] = 10.0
    smoke.properties["client"]["points"] = [(1.0, 0.0, 2.0)]
    bc.create_entity(smoke)
    assert bc._dict_smoke[888].radius == 10.0
    smoke.properties["client"]["radius"] = 15.0
    smoke.properties["client"]["points"] = [(1.0, 0.0, 2.0), (3.0, 0.0, 4.0)]
    bc.create_entity(smoke)
    assert bc._dict_smoke[888].radius == 15.0
    assert len(bc._dict_smoke[888].points) == 2

    # Authoritative DEATH_TYPES covers 29, 34, 35
    assert DEATH_TYPES[29]["name"] == "DBOMB_MINE"
    assert DEATH_TYPES[34]["name"] == "PHOTON_TORPEDO"
    assert DEATH_TYPES[35]["name"] == "MISSILE"
    assert DEATH_TYPES[35]["icon"] == "icon_frag_missile"


def test_58_versions_dedup_definitions_profiles_and_legacy_compat():
    versions = sorted(
        d
        for d in os.listdir(VERSIONS_DIR)
        if os.path.isdir(os.path.join(VERSIONS_DIR, d)) and d != "__pycache__"
    )
    assert len(versions) == 58

    for v in versions:
        defs = get_definitions(v)
        # Cached hit returns identical object
        assert get_definitions(v) is defs
        assert defs.get_entity_def_by_index(1) is not None
        assert defs.get_entity_def_by_name("Avatar").get_name() == "Avatar"
        ctrl = get_controller(v)
        assert isinstance(ctrl, BattleController)

    # Profile boundary checks
    p_116 = get_protocol_profile("0_11_6")
    assert p_116.ribbon_mode == "avatar_method"
    assert p_116.cap_mode == "battle_logic_state"
    assert p_116.common_cmd_5arg is True
    assert p_116.packets_12_6 is False
    assert p_116.player_map_rev == "0_11_6"

    p_159 = get_protocol_profile("15_9_0")
    assert p_159.consumable_mode == "usage_params"
    assert p_159.ship_cfg_post_camo is True
    assert p_159.ship_cfg_nested_mod is False
    assert p_159.player_map_rev == "15_9_0"

    p_1510 = get_protocol_profile("15_10_0")
    assert p_1510.ship_cfg_post_camo is True
    assert p_1510.ship_cfg_nested_mod is True
    assert p_1510.player_map_rev == "15_10_0"

    # Legacy import compatibility shim
    mod_1511 = importlib.import_module("replay_unpack.clients.wows.versions.15_11_0")
    assert hasattr(mod_1511, "BattleController")
    const_1511 = importlib.import_module(
        "replay_unpack.clients.wows.versions.15_11_0.constants"
    )
    assert const_1511.DEATH_TYPES[35]["name"] == "MISSILE"
    const_116 = importlib.import_module(
        "replay_unpack.clients.wows.versions.0_11_6.constants"
    )
    assert 36 in const_116.id_property_map and 37 not in const_116.id_property_map

    with pytest.raises(ModuleNotFoundError):
        importlib.import_module("replay_unpack.clients.wows.versions.99_99_0")
    with pytest.raises(RuntimeError):
        get_controller("99_99_0")


def test_1590_abilities_22_of_22_and_126_legacy_common_cmd_and_1410_operation():
    # 1. 1590.wowsreplay: 22/22 abilities non-empty, crew_params_id populated
    with open(os.path.join(REPLAY_DIR, "1590.wowsreplay"), "rb") as fp:
        info_1590 = ReplayParser(fp, strict=True).get_info()
    rd_1590 = info_1590["hidden"]["replay_data"]
    assert len(rd_1590.player_info) == 22
    assert all(len(p.abilities) > 0 for p in rd_1590.player_info.values())
    assert sum(1 for p in rd_1590.player_info.values() if p.crew_params_id > 0) >= 20

    # 2. 126.wowsreplay: legacy 5-arg CommonCMD decoded cleanly without OOM
    with open(os.path.join(REPLAY_DIR, "126.wowsreplay"), "rb") as fp:
        info_126 = ReplayParser(fp, strict=True).get_info()
    qcs_126 = info_126["hidden"]["quick_commands"]
    assert len(qcs_126) == 21
    for t_sec, sender_id, payload in qcs_126:
        assert isinstance(t_sec, float)
        assert isinstance(sender_id, int)
        assert isinstance(payload, tuple) and len(payload) == 5
        assert payload[0] == "legacy5"
        assert isinstance(payload[1], bool)
        assert all(isinstance(v, int) for v in payload[2:])
    # Verify grid ping (cid=18) coordinates preserved
    assert any(p[2] == 18 and p[3] == 564 and p[4] == 730 for _, _, p in qcs_126)

    # 3. 1410_operation.wowsreplay: strict=True, spawned buildings captured, missile kills mapped
    with open(os.path.join(REPLAY_DIR, "1410_operation.wowsreplay"), "rb") as fp:
        info_op = ReplayParser(fp, strict=True).get_info()
    rd_op = info_op["hidden"]["replay_data"]
    assert len(rd_op.building_info) == 4
    death_info = info_op["hidden"]["death_info"]
    assert any(d["name"] == "MISSILE" for d in death_info.values())


def test_concurrent_multithreaded_parsing_isolation_and_hooks():
    sample_names = [
        "116.wowsreplay",
        "126.wowsreplay",
        "1410_operation.wowsreplay",
        "1580.wowsreplay",
        "1590.wowsreplay",
        "1511.wowsreplay",
    ]
    Entity.clear_subscriptions()

    def _parse_one(fname: str):
        path = os.path.join(REPLAY_DIR, fname)
        death_calls = []

        def register_hooks(reg: SubscriptionRegistry):
            reg.subscribe_method_call(
                "Avatar",
                "receiveVehicleDeath",
                lambda ent, k, f, d: death_calls.append((k, f, d)),
            )

        with open(path, "rb") as fp:
            info = ReplayParser(fp, strict=True, hooks=register_hooks).get_info()
        rd = info["hidden"]["replay_data"]
        return (
            fname,
            rd.game_arena_id,
            len(rd.player_info),
            len(rd.events),
            info["hidden"]["death_map"],
            death_calls,
            len(info["hidden"]["quick_commands"]),
        )

    # Baseline sequential results
    seq_results = {r[0]: r for r in (_parse_one(n) for n in sample_names)}

    # Run all 6 concurrently across threads
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        par_list = list(pool.map(_parse_one, sample_names))
    par_results = {r[0]: r for r in par_list}

    assert par_results == seq_results
    for fname, res in par_results.items():
        # Hook must have captured the EXACT same deaths as its own replay, with zero cross-talk
        assert res[5] == res[4], f"Hook isolation mismatch in {fname}"
    # Global Entity default registry must remain completely untouched
    assert not Entity._methods_subscriptions
    assert not Entity._properties_subscriptions
    assert not Entity._nested_properties_subscription


def test_all_52_replays_strict_mode_zero_errors_and_zero_unknown_deaths(caplog):
    replays = sorted(glob.glob(os.path.join(glob.escape(REPLAY_DIR), "*.wowsreplay")))
    assert len(replays) == 52

    with caplog.at_level(logging.WARNING):
        for rp in replays:
            with open(rp, "rb") as fp:
                info = ReplayParser(fp, strict=True).get_info()
            assert info["error"] is None, f"Error in {rp}: {info['error']}"
            assert info["hidden"] is not None, f"hidden is None in {rp}"
            rd = info["hidden"]["replay_data"]
            assert len(rd.events) > 0, f"No events parsed in {rp}"
            assert len(rd.player_info) > 0, f"No players parsed in {rp}"

    unknown_death_warnings = [
        rec.getMessage()
        for rec in caplog.records
        if "Unknown death type" in rec.getMessage()
    ]
    assert unknown_death_warnings == []
