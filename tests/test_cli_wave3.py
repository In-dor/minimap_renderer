from __future__ import annotations

import argparse
import importlib.metadata
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

import render as render_shim
from renderer import cli
from renderer.data import ParseConfig
from renderer.render import Renderer
from renderer.report import ReportOptions


def _make_fake_replay_info(version: str = "15.11.0", tag: str = "g") -> dict:
    return {
        "open": {"clientVersionFromExe": version, "gameType": "RandomBattle"},
        "hidden": {
            "replay_data": SimpleNamespace(tag=tag, game_version="15_11_0"),
            "quick_commands": [(12.0, 1, b"\x01\x02")],
            "battle_start_time": 5.0,
        },
    }


@pytest.mark.unit
def test_version_flag_uses_metadata_and_fallback(capsys):
    with patch("renderer.cli.importlib.metadata.version", return_value="2.3.4"):
        assert cli.get_package_version() == "2.3.4"
        parser = cli.build_parser()
        with pytest.raises(SystemExit) as exc:
            parser.parse_args(["--version"])
        assert exc.value.code == 0
        out = capsys.readouterr().out
        assert "2.3.4" in out

    with patch(
        "renderer.cli.importlib.metadata.version",
        side_effect=importlib.metadata.PackageNotFoundError("minimap-renderer"),
    ):
        assert cli.get_package_version() == "1.0.0"
        parser = cli.build_parser()
        with pytest.raises(SystemExit) as exc:
            parser.parse_args(["--version"])
        assert exc.value.code == 0
        out = capsys.readouterr().out
        assert "1.0.0" in out


@pytest.mark.unit
@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("0", 0),
        ("45", 45),
        (" 90 ", 90),
        ("00:00", 0),
        ("01:30", 90),
        ("12:05", 725),
        ("0:05:30", 330),
        ("1:02:03", 3723),
    ],
)
def test_parse_timestamp_valid(raw, expected):
    assert cli.parse_timestamp(raw) == expected
    assert render_shim.parse_timestamp(raw) == expected


@pytest.mark.unit
@pytest.mark.parametrize(
    "bad",
    [
        "",
        "   ",
        "-5",
        "-01:10",
        "abc",
        "12.5",
        "01:60",
        "01:99",
        "1:60:00",
        ":30",
        "1:",
        "1:2:3:4",
    ],
)
def test_parse_timestamp_invalid(bad):
    with pytest.raises(argparse.ArgumentTypeError):
        cli.parse_timestamp(bad)


@pytest.mark.unit
def test_mutually_exclusive_report_flags_and_range_validation():
    parser = cli.build_parser()

    with pytest.raises(SystemExit) as exc:
        parser.parse_args(["--replay", "a.wowsreplay", "--no-report", "--report-only"])
    assert exc.value.code == 2

    with pytest.raises(SystemExit) as exc:
        cli.main(["--replay", "a.wowsreplay", "--start", "05:00", "--end", "05:00"])
    assert exc.value.code == 2

    with pytest.raises(SystemExit) as exc:
        cli.main(["--replay", "a.wowsreplay", "--start", "06:00", "--end", "03:00"])
    assert exc.value.code == 2

    with pytest.raises(SystemExit) as exc:
        cli.main(["--replay", "a.wowsreplay", "--trail-seconds", "-1"])
    assert exc.value.code == 2

    with pytest.raises(SystemExit) as exc:
        cli.main(["--replay", "a.wowsreplay", "--slowmo-factor", "0"])
    assert exc.value.code == 2

    with pytest.raises(SystemExit) as exc:
        cli.main(["--replay", "a.wowsreplay", "--slowmo-factor", "1.5"])
    assert exc.value.code == 2

    with pytest.raises(SystemExit) as exc:
        cli.main(
            [
                "--replay",
                "a.wowsreplay",
                "--replay-red",
                "b.wowsreplay",
                "--report-only",
            ]
        )
    assert exc.value.code == 2

    with pytest.raises(SystemExit) as exc:
        cli.main(
            [
                "--replay",
                "a.wowsreplay",
                "--replay-red",
                "b.wowsreplay",
                "--interpolation",
                "native",
            ]
        )
    assert exc.value.code == 2


@pytest.mark.unit
def test_full_cli_argument_passthrough_contract(tmp_path):
    replay = tmp_path / "battle.wowsreplay"
    replay.write_bytes(b"stub")
    out_video = tmp_path / "custom" / "clip.mp4"
    out_report = tmp_path / "reports" / "custom_report.png"

    fake_info = _make_fake_replay_info()
    parser_calls: list[dict] = []
    renderer_init_calls: list[tuple[tuple, dict]] = []
    renderer_start_calls: list[tuple[tuple, dict]] = []
    report_calls: list[tuple[tuple, dict]] = []

    class SpyParser:
        def __init__(self, fp, **kwargs):
            parser_calls.append(kwargs)

        def get_info(self):
            return fake_info

    class SpyRenderer:
        def __init__(self, replay_data, **kwargs):
            renderer_init_calls.append(((replay_data,), kwargs))

        def get_player_build(self):
            return [{"name": "Player 1", "build_url": "https://app.wowssb.com/"}]

        def start(self, path, **kwargs):
            renderer_start_calls.append(((path,), kwargs))

    def spy_report(*args, **kwargs):
        report_calls.append((args, kwargs))
        return str(out_report)

    with (
        patch("renderer.cli.ReplayParser", SpyParser),
        patch("renderer.cli.Renderer", SpyRenderer),
        patch("renderer.cli.generate_battle_report", spy_report),
    ):
        rc = cli.main(
            [
                "--replay",
                str(replay),
                "-o",
                str(out_video),
                "--report-path",
                str(out_report),
                "--fps",
                "30",
                "--speed",
                "10",
                "--resolution",
                "2560x1440",
                "--quality",
                "9",
                "--interpolation",
                "native",
                "--codec",
                "h265",
                "--encoder",
                "cpu",
                "--start",
                "01:30",
                "--end",
                "05:45",
                "--slowmo-kills",
                "--slowmo-factor",
                "0.25",
                "--ending",
                "--timeline",
                "--trail-seconds",
                "60",
                "--hide-smoke",
                "--hide-shots",
                "--hide-labels",
                "--hide-ribbons",
                "--hide-trails",
                "--hide-ranges",
                "--hide-mechanics",
                "--no-chat",
                "--no-quick-cmd",
                "--team-tracers",
                "--no-progress",
                "--enable-b-mechanics",
                "--lang",
                "ja",
                "--anon",
                "--anon-keep-self",
                "--compact-ops",
            ]
        )

    assert rc == 0

    assert len(parser_calls) == 1
    assert parser_calls[0]["strict"] is True
    assert parser_calls[0]["raw_data_output"] is False
    assert parser_calls[0]["parse_config"] == ParseConfig(
        enable_a_mechanics=True, enable_b_mechanics=True
    )

    assert len(renderer_init_calls) == 1
    init_args, init_kw = renderer_init_calls[0]
    assert init_args[0] is fake_info["hidden"]["replay_data"]
    assert init_kw == {
        "logs": True,
        "enable_chat": False,
        "anon": True,
        "anon_keep_self": True,
        "use_tqdm": False,
        "team_tracers": True,
        "lang": "ja",
        "enable_quick_cmd": False,
        "hide_smoke": True,
        "hide_shots": True,
        "hide_labels": True,
        "hide_ribbons": True,
        "hide_trails": True,
        "hide_ranges": True,
        "hide_mechanics": True,
        "trail_seconds": 60,
        "show_timeline": True,
        "open_meta": fake_info["open"],
        "quick_commands": fake_info["hidden"]["quick_commands"],
        "battle_start_time": 5.0,
    }

    assert len(renderer_start_calls) == 1
    start_args, start_kw = renderer_start_calls[0]
    assert start_args[0] == str(out_video)
    assert start_kw == {
        "fps": 30,
        "speed": 10.0,
        "resolution": (2560, 1440),
        "quality": 9,
        "interpolation": "native",
        "encoder": "cpu",
        "video_codec": "h265",
        "start_time": 90,
        "end_time": 345,
        "slowmo_kills": True,
        "slowmo_factor": 0.25,
        "ending": True,
    }

    builds_file = out_video.with_name("clip-builds.json")
    assert builds_file.is_file()
    assert json.loads(builds_file.read_text(encoding="utf-8"))[0]["name"] == "Player 1"

    assert len(report_calls) == 1
    rep_args, rep_kw = report_calls[0]
    assert rep_args == (str(replay), str(out_report))
    assert rep_kw["replay_info"] is fake_info
    assert rep_kw["options"] == ReportOptions(
        lang="ja",
        anon=True,
        anon_keep_self=True,
        compact_ops=True,
        no_chat=True,
    )


@pytest.mark.unit
def test_default_language_split_and_anon_keep_self_implication(tmp_path):
    replay = tmp_path / "sample.wowsreplay"
    replay.write_bytes(b"stub")
    fake_info = _make_fake_replay_info()

    init_kw_list: list[dict] = []
    report_opts_list: list[ReportOptions] = []

    class SpyParser:
        def __init__(self, fp, **kwargs):
            pass

        def get_info(self):
            return fake_info

    class SpyRenderer:
        def __init__(self, replay_data, **kwargs):
            init_kw_list.append(kwargs)

        def get_player_build(self):
            return []

        def start(self, path, **kwargs):
            pass

    def spy_report(*args, **kwargs):
        report_opts_list.append(kwargs["options"])
        return args[1]

    with (
        patch("renderer.cli.ReplayParser", SpyParser),
        patch("renderer.cli.Renderer", SpyRenderer),
        patch("renderer.cli.generate_battle_report", spy_report),
    ):
        # Omitted --lang -> video defaults to "en", report defaults to "zh"
        assert cli.main(["--replay", str(replay), "--no-builds"]) == 0
        assert init_kw_list[-1]["lang"] == "en"
        assert report_opts_list[-1].lang == "zh"
        assert not (tmp_path / "sample-builds.json").exists()

        # Explicit --lang en -> both video and report use "en"
        assert cli.main(["--replay", str(replay), "--lang", "en", "--no-builds"]) == 0
        assert init_kw_list[-1]["lang"] == "en"
        assert report_opts_list[-1].lang == "en"

        # --anon-keep-self alone enables effective anon=True and anon_keep_self=True
        assert (
            cli.main(
                [
                    "--replay",
                    str(replay),
                    "--lang",
                    "ko",
                    "--anon-keep-self",
                    "--compact-ops",
                    "--no-builds",
                ]
            )
            == 0
        )
        assert init_kw_list[-1]["lang"] == "ko"
        assert init_kw_list[-1]["anon"] is True
        assert init_kw_list[-1]["anon_keep_self"] is True
        assert report_opts_list[-1] == ReportOptions(
            lang="ko",
            anon=True,
            anon_keep_self=True,
            compact_ops=True,
            no_chat=False,
        )


@pytest.mark.unit
def test_report_only_mode_and_output_routing(tmp_path):
    replay = tmp_path / "ops.wowsreplay"
    replay.write_bytes(b"stub")
    custom_png = tmp_path / "out" / "ops_card.png"

    calls: list[tuple[tuple, dict]] = []

    def spy_report(*args, **kwargs):
        calls.append((args, kwargs))
        return args[1]

    with (
        patch("renderer.cli.Renderer", side_effect=AssertionError("must not render video")),
        patch("renderer.cli.generate_battle_report", spy_report),
    ):
        rc = cli.main(
            [
                "--replay",
                str(replay),
                "--report-only",
                "-o",
                str(custom_png),
                "--lang",
                "en",
                "--anon",
                "--compact-ops",
            ]
        )

    assert rc == 0
    assert len(calls) == 1
    args, kwargs = calls[0]
    assert args == (str(replay), str(custom_png))
    assert kwargs["options"] == ReportOptions(
        lang="en",
        anon=True,
        anon_keep_self=False,
        compact_ops=True,
        no_chat=False,
    )


@pytest.mark.unit
def test_batch_discovery_directory_glob_skip_existing_and_error_isolation(tmp_path):
    sub = tmp_path / "batch"
    sub.mkdir()
    r1 = sub / "01_first.wowsreplay"
    r2 = sub / "02_bad.wowsreplay"
    r3 = sub / "03_third.wowsreplay"
    (sub / "readme.txt").write_text("ignore me", encoding="utf-8")
    for p in (r1, r2, r3):
        p.write_bytes(b"stub")

    # Discovery via directory, glob, and bracketed path
    dir_paths, dir_unmatched = cli.discover_replays([str(sub)])
    assert [p.name for p in dir_paths] == [
        "01_first.wowsreplay",
        "02_bad.wowsreplay",
        "03_third.wowsreplay",
    ]
    assert dir_unmatched == []

    glob_paths, glob_unmatched = cli.discover_replays([str(sub / "*.wowsreplay")])
    assert [p.name for p in glob_paths] == [
        "01_first.wowsreplay",
        "02_bad.wowsreplay",
        "03_third.wowsreplay",
    ]
    assert glob_unmatched == []

    bracket_dir = tmp_path / "[tools]"
    bracket_dir.mkdir()
    bracket_file = bracket_dir / "match.wowsreplay"
    bracket_file.write_bytes(b"stub")
    br_paths, br_unmatched = cli.discover_replays([str(bracket_file)])
    assert br_paths == [bracket_file]
    assert br_unmatched == []

    # Pre-create 01_first.mp4 in output dir to verify --skip-existing
    out_dir = tmp_path / "rendered"
    out_dir.mkdir()
    (out_dir / "01_first.mp4").write_bytes(b"already rendered")

    rendered_videos: list[str] = []

    class SpyParser:
        def __init__(self, fp, **kwargs):
            self._name = Path(fp.name).name

        def get_info(self):
            if self._name == "02_bad.wowsreplay":
                raise RuntimeError("corrupt replay stream")
            return _make_fake_replay_info(tag=self._name)

    class SpyRenderer:
        def __init__(self, replay_data, **kwargs):
            self._tag = replay_data.tag

        def get_player_build(self):
            return []

        def start(self, path, **kwargs):
            rendered_videos.append(Path(path).name)
            Path(path).write_bytes(b"mp4")

    with (
        patch("renderer.cli.ReplayParser", SpyParser),
        patch("renderer.cli.Renderer", SpyRenderer),
        patch("renderer.cli.generate_battle_report", MagicMock()),
    ):
        rc = cli.main(
            [
                "--replay",
                str(sub),
                "-o",
                str(out_dir),
                "--skip-existing",
                "--no-builds",
                "--no-report",
            ]
        )

    # 01 skipped, 02 failed (isolated), 03 rendered -> summary exit code 1
    assert rc == 1
    assert rendered_videos == ["03_third.mp4"]
    assert (out_dir / "03_third.mp4").is_file()

    # Batch output cannot be a single .mp4 file
    with pytest.raises(SystemExit) as exc:
        cli.main(["--replay", str(sub), "-o", str(tmp_path / "single.mp4")])
    assert exc.value.code == 2


@pytest.mark.unit
def test_dual_perspective_cli_routing(tmp_path):
    green = tmp_path / "alpha.wowsreplay"
    red = tmp_path / "bravo.wowsreplay"
    green.write_bytes(b"g")
    red.write_bytes(b"r")

    dual_init_calls: list[tuple[tuple, dict]] = []
    dual_start_calls: list[tuple[tuple, dict]] = []

    class SpyParser:
        def __init__(self, fp, **kwargs):
            self._name = Path(fp.name).stem

        def get_info(self):
            return _make_fake_replay_info(tag=self._name)

    class SpyDual:
        def __init__(self, g_rd, r_rd, **kwargs):
            dual_init_calls.append(((g_rd, r_rd), kwargs))

        def start(self, path, **kwargs):
            dual_start_calls.append(((path,), kwargs))

    with (
        patch("renderer.cli.ReplayParser", SpyParser),
        patch("renderer.cli.RenderDual", SpyDual),
    ):
        rc = cli.main(
            [
                "--replay",
                str(green),
                "--replay-red",
                str(red),
                "--green-tag",
                "Alpha",
                "--red-tag",
                "Bravo",
                "--lang",
                "zh",
                "--anon",
                "--anon-keep-self",
                "--no-progress",
                "--team-tracers",
            ]
        )

    assert rc == 0
    assert len(dual_init_calls) == 1
    (g_rd, r_rd), init_kw = dual_init_calls[0]
    assert g_rd.tag == "alpha"
    assert r_rd.tag == "bravo"
    assert init_kw == {
        "green_tag": "Alpha",
        "red_tag": "Bravo",
        "logs": True,
        "team_tracers": True,
        "use_tqdm": False,
        "lang": "zh",
        "anon": True,
        "anon_keep_self": True,
    }

    assert len(dual_start_calls) == 1
    (out_path,), start_kw = dual_start_calls[0]
    assert Path(out_path) == tmp_path / "alpha-dual.mp4"
    assert start_kw["interpolation"] == "blend"
    assert start_kw["resolution"] == (1920, 1080)
    assert start_kw["video_codec"] == "h264"

    # --no-hud in dual mode routes logs=False and minimap-only resolution 1016x1080
    dual_init_calls.clear()
    dual_start_calls.clear()
    with (
        patch("renderer.cli.ReplayParser", SpyParser),
        patch("renderer.cli.RenderDual", SpyDual),
    ):
        rc2 = cli.main(
            [
                "--replay",
                str(green),
                "--replay-red",
                str(red),
                "--no-hud",
                "--interpolation",
                "duplicate",
            ]
        )

    assert rc2 == 0
    assert dual_init_calls[0][1]["logs"] is False
    assert dual_start_calls[0][1]["resolution"] == (1016, 1080)
    assert dual_start_calls[0][1]["interpolation"] == "duplicate"


@pytest.mark.unit
def test_filter_call_kwargs_gracefully_adapts_to_real_renderer_and_codec_alias():
    sample = {
        "logs": True,
        "enable_chat": True,
        "anon": True,
        "anon_keep_self": True,
        "lang": "zh",
        "hide_smoke": True,
        "show_timeline": True,
        "trail_seconds": 30,
        "open_meta": {},
    }
    filtered = cli._filter_call_kwargs(Renderer, sample)
    assert filtered["logs"] is True
    assert filtered["enable_chat"] is True
    assert filtered["anon"] is True

    def codec_only_start(path, *, fps=60, codec="h264"):
        return (path, fps, codec)

    mapped = cli._filter_call_kwargs(
        codec_only_start,
        {"fps": 30, "video_codec": "h265", "slowmo_kills": True},
        aliases={"video_codec": "codec"},
    )
    assert mapped == {"fps": 30, "codec": "h265"}


@pytest.mark.unit
def test_missing_replay_returns_nonzero_exit_code(tmp_path):
    missing = tmp_path / "does_not_exist.wowsreplay"
    assert cli.main(["--replay", str(missing)]) == 1


@pytest.mark.unit
def test_report_only_skip_existing_and_enable_b_mechanics(tmp_path):
    replay = tmp_path / "bmech.wowsreplay"
    replay.write_bytes(b"stub")
    out_png = tmp_path / "bmech-report.png"

    fake_info = _make_fake_replay_info()
    parser_configs: list[ParseConfig] = []
    report_calls: list[dict] = []

    class SpyParser:
        def __init__(self, fp, **kwargs):
            parser_configs.append(kwargs["parse_config"])

        def get_info(self):
            return fake_info

    def spy_report(*args, **kwargs):
        report_calls.append({"args": args, "kwargs": kwargs})
        Path(args[1]).write_bytes(b"PNG")
        return args[1]

    with (
        patch("renderer.cli.ReplayParser", SpyParser),
        patch("renderer.cli.generate_battle_report", spy_report),
    ):
        rc1 = cli.main(
            ["--replay", str(replay), "--report-only", "--enable-b-mechanics"]
        )
        assert rc1 == 0
        assert out_png.is_file()
        assert parser_configs == [
            ParseConfig(enable_a_mechanics=True, enable_b_mechanics=True)
        ]
        assert len(report_calls) == 1
        assert report_calls[0]["kwargs"]["replay_info"] is fake_info

        # Second run with --skip-existing skips existing report completely
        rc2 = cli.main(
            [
                "--replay",
                str(replay),
                "--report-only",
                "--skip-existing",
                "--enable-b-mechanics",
            ]
        )
        assert rc2 == 0
        assert len(report_calls) == 1


@pytest.mark.unit
def test_multiple_explicit_replays_extend_and_unmatched_isolation(tmp_path):
    r1 = tmp_path / "r1.wowsreplay"
    r2 = tmp_path / "r2.wowsreplay"
    missing = tmp_path / "missing.wowsreplay"
    r1.write_bytes(b"1")
    r2.write_bytes(b"2")

    seen_reports: list[str] = []

    def spy_report(replay_path, out_path, **kwargs):
        seen_reports.append(Path(replay_path).name)
        return out_path

    with patch("renderer.cli.generate_battle_report", spy_report):
        # Multiple values via nargs="+" and repeated --replay via action="extend"
        rc = cli.main(
            [
                "--replay",
                str(r1),
                str(missing),
                "--replay",
                str(r2),
                "--report-only",
            ]
        )

    assert rc == 1
    assert seen_reports == ["r1.wowsreplay", "r2.wowsreplay"]


@pytest.mark.unit
def test_dual_mode_error_cases_and_minimap_only_resolution(tmp_path):
    g1 = tmp_path / "g1.wowsreplay"
    g2 = tmp_path / "g2.wowsreplay"
    red = tmp_path / "red.wowsreplay"
    g1.write_bytes(b"g1")
    g2.write_bytes(b"g2")
    red.write_bytes(b"r")

    # Multiple green replays rejected in dual mode
    with pytest.raises(SystemExit) as exc:
        cli.main(["--replay", str(g1), str(g2), "--replay-red", str(red)])
    assert exc.value.code == 2

    # Missing red replay returns exit code 1
    assert cli.main(["--replay", str(g1), "--replay-red", str(tmp_path / "nope.wowsreplay")]) == 1

    # Explicit 800x850 resolution auto-disables logs in dual mode
    captured_logs: list[bool] = []

    class SpyParser:
        def __init__(self, fp, **kwargs):
            pass

        def get_info(self):
            return _make_fake_replay_info()

    class SpyDual:
        def __init__(self, g_rd, r_rd, **kwargs):
            captured_logs.append(kwargs["logs"])

        def start(self, path, **kwargs):
            pass

    with (
        patch("renderer.cli.ReplayParser", SpyParser),
        patch("renderer.cli.RenderDual", SpyDual),
    ):
        rc = cli.main(
            [
                "--replay",
                str(g1),
                "--replay-red",
                str(red),
                "--resolution",
                "800x850",
            ]
        )

    assert rc == 0
    assert captured_logs == [False]
