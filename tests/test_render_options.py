from unittest.mock import patch

import pytest
from PIL import Image

from renderer.cli import build_parser, resolve_cli_resolution
from renderer.layout import LayoutMetrics, minimap_only_size_for_height
from renderer.render import (
    AsyncFrameWriter,
    RenderDual,
    Renderer,
    RendererBase,
    _LAST_PROBE_ERRORS,
    _encoder_params,
    _get_available_ffmpeg_encoders,
    _probe_video_encoder,
    select_video_encoder,
)


def make_renderer():
    renderer = RendererBase.__new__(RendererBase)
    renderer.minimap_bg = Image.new("RGBA", (1360, 850))
    renderer.logs = True
    renderer.render_scale = 1
    renderer.output_size = (1360, 850)
    return renderer


@patch("renderer.render.write_frames")
@patch("renderer.render._probe_video_encoder", return_value=True)
def test_writer_encodes_directly_at_render_resolution(probe, write_frames):
    renderer = make_renderer()
    renderer.minimap_bg = Image.new("RGBA", (1920, 1200))

    renderer.get_writer(
        "output.mp4",
        fps=60,
        quality=8,
        speed=15,
        resolution=(1920, 1200),
        interpolation="native",
        encoder="cpu",
    )

    kwargs = write_frames.call_args.kwargs
    assert kwargs["fps"] == 60
    assert kwargs["size"] == (1920, 1200)
    assert kwargs["pix_fmt_in"] == "rgb24"
    assert "-vf" not in kwargs["output_params"]


@patch("renderer.render.write_frames")
@patch("renderer.render._probe_video_encoder", return_value=True)
@pytest.mark.parametrize(
    ("interpolation", "expected_filter"),
    [
        ("native", None),
        ("blend", "framerate=fps=60"),
        ("motion", "minterpolate=fps=60"),
        ("duplicate", "fps=60"),
    ],
)
def test_writer_supports_interpolation_modes(
    probe, write_frames, interpolation, expected_filter
):
    renderer = make_renderer()

    renderer.get_writer(
        "output.mp4",
        fps=60,
        quality=8,
        speed=15,
        interpolation=interpolation,
        encoder="cpu",
    )

    kwargs = write_frames.call_args.kwargs
    if expected_filter is None:
        assert kwargs["fps"] == 60
        assert "-vf" not in kwargs["output_params"]
    else:
        filter_value = kwargs["output_params"][
            kwargs["output_params"].index("-vf") + 1
        ]
        assert expected_filter in filter_value


@patch("renderer.render.write_frames")
@patch("renderer.render._probe_video_encoder", return_value=True)
def test_writer_keeps_legacy_behavior_without_speed(probe, write_frames):
    renderer = make_renderer()

    renderer.get_writer("output.mp4", fps=20, quality=7, encoder="cpu")

    kwargs = write_frames.call_args.kwargs
    assert kwargs["fps"] == 20
    assert "-vf" not in kwargs["output_params"]


def test_resolution_configures_native_canvas_scale():
    renderer = make_renderer()
    renderer.resman = type(
        "Resources", (), {"set_render_scale": lambda _, scale: None}
    )()

    renderer._configure_resolution((1920, 1200))

    assert renderer.render_scale == pytest.approx(24 / 17)
    assert renderer.output_size == (1920, 1200)
    assert renderer.map_origin == (56, 127)


def test_resolution_rejects_non_native_aspect_ratio():
    renderer = make_renderer()
    renderer.resman = type(
        "Resources", (), {"set_render_scale": lambda _, scale: None}
    )()

    for bad_size in ((1024, 1024), (1200, 900), (2560, 800)):
        with pytest.raises(ValueError, match="aspect ratio"):
            renderer._configure_resolution(bad_size)

    with pytest.raises(ValueError, match="even"):
        renderer._configure_resolution((1921, 1080))

    renderer.logs = False
    for bad_no_hud in ((1920, 1080), (1024, 1024)):
        with pytest.raises(ValueError, match="aspect ratio"):
            renderer._configure_resolution(bad_no_hud)


@pytest.mark.parametrize(
    (
        "size",
        "logs",
        "expected_hdr",
        "expected_origin",
        "expected_map",
        "expected_lp",
        "expected_card",
        "expected_div",
        "expected_cols",
    ),
    [
        ((1360, 850), True, 60, (40, 90), 760, 800, (806, 1350), (284, 260), (4, 6)),
        ((1920, 1200), True, 85, (56, 127), 1073, 1129, (1137, 1906), (401, 368), (4, 6)),
        ((1280, 720), True, 51, (34, 76), 644, 678, (683, 1272), (283, 306), (5, 8)),
        ((1920, 1080), True, 76, (51, 114), 966, 1017, (1025, 1907), (423, 459), (5, 8)),
        ((2560, 1440), True, 102, (68, 152), 1288, 1356, (1366, 2543), (565, 612), (5, 8)),
        ((3840, 2160), True, 152, (102, 229), 1931, 2033, (2048, 3815), (848, 919), (5, 8)),
        ((800, 850), False, 60, (40, 90), 760, 800, (0, 0), (0, 0), (0, 0)),
        ((1016, 1080), False, 76, (50, 114), 966, 1016, (0, 0), (0, 0), (0, 0)),
        ((1130, 1200), False, 85, (56, 127), 1073, 1129, (0, 0), (0, 0), (0, 0)),
    ],
)
def test_layout_metrics_pixel_exact_across_resolutions(
    size,
    logs,
    expected_hdr,
    expected_origin,
    expected_map,
    expected_lp,
    expected_card,
    expected_div,
    expected_cols,
):
    layout = LayoutMetrics.from_size(size[0], size[1], logs=logs)
    assert layout.header_h == expected_hdr
    assert layout.map_origin == expected_origin
    assert layout.minimap_size == expected_map
    assert layout.left_pane_w == expected_lp
    assert layout.map_y + layout.minimap_size <= layout.usable_h
    assert layout.legend_y + layout.left_pane_w <= layout.usable_h
    assert layout.left_pane_w <= layout.width
    assert (layout.card_x0, layout.card_x1) == expected_card
    assert (layout.health_pane_w, layout.counter_pane_w) == expected_div
    assert (layout.ribbon_cols, layout.achievement_cols) == expected_cols


def test_layout_metrics_reserves_bottom_bar_height():
    layout = LayoutMetrics.from_size(1920, 1080, logs=True, bottom_bar_h=22)
    assert layout.usable_h == 1058
    assert layout.bottom_bar_y0 == 1058
    assert layout.bottom_bar_y1 == 1080
    assert layout.map_y + layout.minimap_size == 1058
    assert layout.card3_y1 < layout.bottom_bar_y0


def test_cli_defaults_1920x1080_aspect_and_no_hud_linkage():
    parser = build_parser()

    ns_default = parser.parse_args(["--replay", "sample.wowsreplay"])
    assert ns_default.resolution == (1920, 1080)
    assert ns_default.aspect == "auto"
    assert ns_default.no_hud is False
    assert resolve_cli_resolution(
        ns_default.resolution,
        aspect=ns_default.aspect,
        no_hud=ns_default.no_hud,
        resolution_explicit=getattr(ns_default, "_resolution_explicit", False),
    ) == (1920, 1080)

    ns_85 = parser.parse_args(["--replay", "sample.wowsreplay", "--aspect", "8:5"])
    assert resolve_cli_resolution(
        ns_85.resolution,
        aspect=ns_85.aspect,
        no_hud=ns_85.no_hud,
        resolution_explicit=getattr(ns_85, "_resolution_explicit", False),
    ) == (1920, 1200)

    ns_no_hud = parser.parse_args(["--replay", "sample.wowsreplay", "--no-hud"])
    assert resolve_cli_resolution(
        ns_no_hud.resolution,
        aspect=ns_no_hud.aspect,
        no_hud=ns_no_hud.no_hud,
        resolution_explicit=getattr(ns_no_hud, "_resolution_explicit", False),
    ) == (1016, 1080)

    ns_no_hud_85 = parser.parse_args(
        ["--replay", "sample.wowsreplay", "--no-hud", "--aspect", "8:5"]
    )
    assert resolve_cli_resolution(
        ns_no_hud_85.resolution,
        aspect=ns_no_hud_85.aspect,
        no_hud=ns_no_hud_85.no_hud,
        resolution_explicit=getattr(ns_no_hud_85, "_resolution_explicit", False),
    ) == (1130, 1200)

    ns_explicit = parser.parse_args(
        ["--replay", "sample.wowsreplay", "--resolution", "2560x1440", "--aspect", "8:5"]
    )
    assert resolve_cli_resolution(
        ns_explicit.resolution,
        aspect=ns_explicit.aspect,
        no_hud=ns_explicit.no_hud,
        resolution_explicit=getattr(ns_explicit, "_resolution_explicit", False),
    ) == (2560, 1440)
    assert minimap_only_size_for_height(850) == (800, 850)


@pytest.mark.parametrize(
    ("res", "logs"),
    [
        ((1280, 720), True),
        ((1920, 1080), True),
        ((2560, 1440), True),
        ((1920, 1200), True),
        ((1360, 850), True),
        ((1016, 1080), False),
        ((800, 850), False),
    ],
)
def test_load_map_matches_exact_layout_canvas_and_minimap_size(res, logs):
    from renderer.data import BattleResult, ReplayData

    rd = ReplayData(
        game_arena_id=1,
        game_version="15_9_0",
        game_map="16_OC_bees_to_honey",
        game_battle_type=1249,
        game_win_score=1000,
        game_result=BattleResult(0, 0),
        owner_avatar_id=1,
        owner_vehicle_id=1001,
        owner_id=1,
        player_info={},
        building_info={},
        events={},
    )
    renderer = Renderer(rd, logs=logs)
    renderer._configure_resolution(res)
    renderer._load_map()
    assert renderer.minimap_bg.size == res
    assert renderer.minimap_fg.size == (
        renderer.layout.minimap_size,
        renderer.layout.minimap_size,
    )
    assert renderer.map_origin == renderer.layout.map_origin


def test_dual_render_rejects_unimplemented_native_mode():
    renderer = RenderDual.__new__(RenderDual)

    with pytest.raises(ValueError, match="dual renders"):
        renderer.start("output.mp4", interpolation="native")


@pytest.mark.parametrize(
    ("option", "value"),
    [
        ("fps", 0),
        ("speed", 0),
        ("resolution", (1920, 0)),
        ("interpolation", "invalid"),
        ("video_codec", "invalid"),
    ],
)
def test_writer_rejects_invalid_video_options(option, value):
    renderer = make_renderer()
    options = {
        "fps": 60,
        "quality": 8,
        "speed": 15,
        "resolution": (1920, 1200),
        "interpolation": "blend",
        "encoder": "cpu",
    }
    options[option] = value

    with pytest.raises(ValueError):
        renderer.get_writer("output.mp4", **options)


@patch("renderer.render._get_available_ffmpeg_encoders", return_value=None)
@patch("renderer.render._probe_video_encoder")
def test_auto_encoder_selects_first_working_hardware(probe, _avail):
    probe.side_effect = [False, True]

    assert select_video_encoder("auto", "h264") == (
        "h264_qsv",
        "Intel Quick Sync (h264_qsv)",
    )
    assert [call.args for call in probe.call_args_list] == [
        ("h264_nvenc", "h264", (1920, 1080)),
        ("h264_qsv", "h264", (1920, 1080)),
    ]


@patch("renderer.render.sys.platform", "linux")
@patch("renderer.render._get_available_ffmpeg_encoders", return_value=None)
@patch(
    "renderer.render._probe_video_encoder",
    side_effect=[False, False, False, False, True],
)
def test_auto_encoder_falls_back_to_cpu(probe, _avail):
    assert select_video_encoder("auto", "h264") == (
        "libx264",
        "CPU fallback (libx264)",
    )
    assert probe.call_count == 5


@patch("renderer.render.sys.platform", "win32")
@patch("renderer.render._get_available_ffmpeg_encoders", return_value=None)
@patch("renderer.render._probe_video_encoder")
def test_auto_encoder_skips_vaapi_on_windows(probe, _avail):
    probe.side_effect = [False, False, False, True]

    assert select_video_encoder("auto", "h264") == (
        "libx264",
        "CPU fallback (libx264)",
    )
    probed_codecs = [call.args[0] for call in probe.call_args_list]
    assert probed_codecs == ["h264_nvenc", "h264_qsv", "h264_amf", "libx264"]
    assert "h264_vaapi" not in probed_codecs


@patch("renderer.render.sys.platform", "linux")
@patch(
    "renderer.render._get_available_ffmpeg_encoders",
    return_value=frozenset(
        {
            "hevc_nvenc", "hevc_qsv", "hevc_vaapi", "hevc_amf", "libx265",
            "av1_nvenc", "av1_qsv", "av1_vaapi", "av1_amf", "libaom-av1",
        }
    ),
)
@patch(
    "renderer.render._probe_video_encoder",
    side_effect=[False, False, False, False, True],
)
@pytest.mark.parametrize(
    ("video_codec", "expected"),
    [("h265", "libx265"), ("av1", "libaom-av1")],
)
def test_new_codecs_fall_back_to_cpu(probe, _avail, video_codec, expected):
    codec, label = select_video_encoder("auto", video_codec)

    assert codec == expected
    assert label == f"CPU fallback ({expected})"


@patch(
    "renderer.render._get_available_ffmpeg_encoders",
    return_value=frozenset({"libsvtav1", "libaom-av1"}),
)
@patch("renderer.render._probe_video_encoder", return_value=True)
def test_cpu_av1_prefers_libsvtav1_when_compiled(probe, _avail):
    assert select_video_encoder("cpu", "av1") == ("libsvtav1", "CPU (libsvtav1)")
    params = _encoder_params("libsvtav1", "av1", 8)
    assert "-preset" in params and "8" in params
    assert "-crf" in params


@patch("renderer.render.get_ffmpeg_exe", return_value="fake-ffmpeg")
@patch("renderer.render.subprocess.run")
def test_available_ffmpeg_encoders_cached_and_skips_uncompiled(run, _ffmpeg):
    _get_available_ffmpeg_encoders.cache_clear()
    run.return_value.returncode = 0
    run.return_value.stdout = (
        b"Encoders:\n"
        b" V....D libx264              H.264 encoder\n"
        b" V....D h264_nvenc           NVENC H.264\n"
        b" A....D aac                  AAC audio\n"
    )
    avail = _get_available_ffmpeg_encoders("fake-ffmpeg")
    assert avail == frozenset({"libx264", "h264_nvenc"})
    # Second call hits cache with zero extra subprocess invocations
    assert _get_available_ffmpeg_encoders("fake-ffmpeg") == avail
    assert run.call_count == 1

    with patch("renderer.render._probe_video_encoder", return_value=True) as probe:
        # qsv is not in compiled list -> skipped with zero probe calls
        codec, _ = select_video_encoder("cpu", "h264")
        assert codec == "libx264"
        assert probe.call_count == 1

        probe.reset_mock()
        with pytest.raises(RuntimeError, match="not compiled in FFmpeg"):
            select_video_encoder("qsv", "h264")
        assert probe.call_count == 0


@patch("renderer.render.get_ffmpeg_exe", return_value="ffmpeg")
@patch("renderer.render.subprocess.run")
def test_probe_captures_stderr_and_surfaces_diagnostics(run, _ffmpeg, caplog):
    _probe_video_encoder.cache_clear()
    _LAST_PROBE_ERRORS.clear()
    run.return_value.returncode = 1
    run.return_value.stderr = b"line1\nDriver does not support NVENC API version\n"

    with caplog.at_level("DEBUG", logger="renderer"):
        ok = _probe_video_encoder("h264_nvenc", "h264", (1920, 1080))
    assert ok is False
    assert any("NVENC API version" in r.message for r in caplog.records)

    with patch("renderer.render._get_available_ffmpeg_encoders", return_value=None):
        with pytest.raises(RuntimeError, match="NVENC API version"):
            select_video_encoder("nvenc", "h264", (1920, 1080))


@patch("renderer.render._get_available_ffmpeg_encoders", return_value=None)
@patch("renderer.render._probe_video_encoder", return_value=False)
def test_explicit_unavailable_hardware_encoder_fails(probe, _avail):
    with pytest.raises(RuntimeError, match="not available"):
        select_video_encoder("qsv", "h265")


@patch("renderer.render.sys.platform", "linux")
@patch("renderer.render._get_available_ffmpeg_encoders", return_value=None)
@patch.dict(
    "os.environ", {"VAAPI_DEVICE": "/dev/dri/renderD129"}, clear=False
)
@patch("renderer.render._probe_video_encoder")
def test_auto_encoder_tries_vaapi_after_qsv(probe, _avail):
    probe.side_effect = [False, False, True]

    assert select_video_encoder("auto", "h264") == (
        "h264_vaapi",
        "VAAPI (h264_vaapi)",
    )
    assert probe.call_args_list[-1].args == (
        "h264_vaapi",
        "h264",
        (1920, 1080),
        "/dev/dri/renderD129",
    )


@patch("renderer.render._probe_video_encoder", return_value=True)
@patch("renderer.render.write_frames")
def test_writer_configures_hardware_encoder(write_frames, probe):
    renderer = make_renderer()

    renderer.get_writer(
        "output.mp4", fps=60, quality=8, encoder="qsv"
    )

    kwargs = write_frames.call_args.kwargs
    assert kwargs["codec"] == "h264_qsv"
    assert kwargs["quality"] is None
    assert "-global_quality" in kwargs["output_params"]
    assert "-tune" not in kwargs["output_params"]


@patch.dict(
    "os.environ", {"VAAPI_DEVICE": "/dev/dri/renderD129"}, clear=False
)
@patch(
    "renderer.render.select_video_encoder",
    return_value=("h264_vaapi", "VAAPI (h264_vaapi)"),
)
@patch("renderer.render.write_frames")
def test_writer_configures_vaapi(write_frames, select_encoder):
    renderer = make_renderer()

    renderer.get_writer(
        "output.mp4", fps=60, quality=8, encoder="vaapi"
    )

    kwargs = write_frames.call_args.kwargs
    assert kwargs["codec"] == "h264_vaapi"
    assert kwargs["quality"] is None
    assert kwargs["pix_fmt_out"] == "vaapi"
    assert kwargs["input_params"] == [
        "-vaapi_device",
        "/dev/dri/renderD129",
    ]
    filter_value = kwargs["output_params"][
        kwargs["output_params"].index("-vf") + 1
    ]
    assert filter_value == "format=nv12,hwupload"
    assert "-qp" in kwargs["output_params"]


@patch(
    "renderer.render.select_video_encoder",
    return_value=("h264_vaapi", "VAAPI (h264_vaapi)"),
)
@patch("renderer.render.write_frames")
def test_writer_applies_interpolation_before_vaapi_upload(
    write_frames, select_encoder
):
    renderer = make_renderer()

    renderer.get_writer(
        "output.mp4",
        fps=60,
        quality=8,
        speed=15,
        interpolation="blend",
        encoder="vaapi",
    )

    output_params = write_frames.call_args.kwargs["output_params"]
    filter_value = output_params[output_params.index("-vf") + 1]
    assert filter_value == "framerate=fps=60,format=nv12,hwupload"


@patch("renderer.render.get_ffmpeg_exe", return_value="ffmpeg")
@patch("renderer.render.subprocess.run")
def test_vaapi_probe_binds_device_and_uploads_frames(run, _ffmpeg):
    from renderer.render import _probe_video_encoder

    _probe_video_encoder.cache_clear()
    run.return_value.returncode = 0

    assert _probe_video_encoder(
        "h264_vaapi", "h264", (1920, 1200), "/dev/dri/renderD129"
    )

    command = run.call_args.args[0]
    assert command[command.index("-vaapi_device") + 1] == (
        "/dev/dri/renderD129"
    )
    assert command[command.index("-vf") + 1] == "format=nv12,hwupload"


@patch("renderer.render._probe_video_encoder", return_value=True)
@patch("renderer.render.write_frames")
@pytest.mark.parametrize(
    ("video_codec", "available_encoders", "codec", "tag"),
    [
        ("h265", frozenset({"libx265"}), "libx265", "hvc1"),
        ("av1", frozenset({"libsvtav1", "libaom-av1"}), "libsvtav1", "av01"),
        ("av1", frozenset({"libaom-av1"}), "libaom-av1", "av01"),
    ],
)
def test_writer_configures_new_cpu_codecs(
    write_frames, probe, video_codec, available_encoders, codec, tag
):
    renderer = make_renderer()

    with patch(
        "renderer.render._get_available_ffmpeg_encoders",
        return_value=available_encoders,
    ):
        renderer.get_writer(
            "output.mp4",
            fps=60,
            quality=8,
            encoder="cpu",
            video_codec=video_codec,
        )

    kwargs = write_frames.call_args.kwargs
    assert kwargs["codec"] == codec
    assert kwargs["quality"] is None
    tag_index = kwargs["output_params"].index("-tag:v")
    assert kwargs["output_params"][tag_index + 1] == tag


def test_async_writer_preserves_frame_order_and_closes():
    received = []

    class Writer:
        def send(self, frame):
            received.append(frame)

        def close(self):
            received.append("closed")

    writer = AsyncFrameWriter(Writer(), queue_size=1)
    writer.send(None)
    writer.send(b"first")
    writer.send(b"second")
    writer.close()

    assert received == [None, b"first", b"second", "closed"]


def test_async_writer_propagates_worker_errors():
    class Writer:
        def send(self, frame):
            if frame is not None:
                raise OSError("write failed")

        def close(self):
            pass

    writer = AsyncFrameWriter(Writer(), queue_size=1)
    writer.send(None)
    writer.send(b"frame")

    with pytest.raises(OSError, match="write failed"):
        writer.close()


def test_async_writer_snapshots_images_before_enqueue():
    received = []

    class Writer:
        def send(self, frame):
            if frame is not None:
                received.append(frame)

        def close(self):
            pass

    image = Image.new("RGBA", (1, 1), (10, 20, 30, 255))
    writer = AsyncFrameWriter(Writer(), queue_size=1)
    writer.send(None)
    writer.send_image(image)
    image.putpixel((0, 0), (200, 210, 220, 255))
    writer.close()

    assert received == [bytes((10, 20, 30))]


def test_async_writer_close_joins_worker_and_drains_pool_on_error():
    import threading
    import time

    writer_closed = threading.Event()

    class FailingWriter:
        def send(self, frame):
            if frame is not None:
                raise OSError("ffmpeg broken pipe")

        def close(self):
            time.sleep(0.05)
            writer_closed.set()

    writer = AsyncFrameWriter(FailingWriter(), queue_size=1)
    writer.send(None)
    buf = writer.get_buffer((4, 4))
    assert buf.mode == "RGB"
    assert buf.size == (4, 4)
    writer._pool.put(Image.new("RGBA", (4, 4)))
    # Mismatched mode buffer must be skipped in favor of fresh RGB buffer
    buf2 = writer.get_buffer((4, 4))
    assert buf2.mode == "RGB"

    writer.send_pooled(buf)
    # Give worker a moment to hit the error while close() is called
    time.sleep(0.02)

    with pytest.raises(OSError, match="ffmpeg broken pipe"):
        writer.close()

    assert writer_closed.is_set()
    assert not writer._thread.is_alive()
    assert writer._pool.empty()


def test_dual_render_logs_option_and_opposing_team_validation():
    from renderer.data import BattleResult, PlayerInfo, ReplayData

    def make_rd(owner_id: int, team_id: int) -> ReplayData:
        owner = PlayerInfo(
            account_db_id=owner_id,
            id=owner_id,
            clan_color=0,
            clan_id=0,
            clan_tag="",
            max_health=10000,
            name=f"P{owner_id}",
            realm="ASIA",
            ship_id=1000 + owner_id,
            team_id=team_id,
            is_bot=False,
            ship_params_id=4181604144,
            relation=-1,
            hull=None,
            abilities=(),
            modernization=(),
            ship_components={"artillery": "", "fireControl": ""},
        )
        return ReplayData(
            game_arena_id=1,
            game_version="15_9_0",
            game_map="16_OC_bees_to_honey",
            game_battle_type=1249,
            game_win_score=1000,
            game_result=BattleResult(0, 0),
            owner_avatar_id=owner_id,
            owner_vehicle_id=1000 + owner_id,
            owner_id=owner_id,
            player_info={owner_id: owner},
            building_info={},
            events={},
        )

    rd_team0_a = make_rd(1, 0)
    rd_team0_b = make_rd(2, 0)
    rd_team1 = make_rd(2, 1)

    with pytest.raises(ValueError, match="opposing teams"):
        RenderDual(rd_team0_a, rd_team0_b)

    # Default logs=False preserves legacy 800:850 aspect ratio
    dual_default = RenderDual(rd_team0_a, rd_team1)
    assert dual_default.logs is False
    dual_default._configure_resolution((800, 850))
    assert dual_default.output_size == (800, 850)

    # logs=True accepts 1920x1200 (1360:850) cleanly
    dual_logs = RenderDual(rd_team0_a, rd_team1, logs=True)
    assert dual_logs.logs is True
    dual_logs._configure_resolution((1920, 1200))
    assert dual_logs.output_size == (1920, 1200)


def test_renderer_and_dual_start_always_close_writer_on_error():
    from renderer.data import BattleResult, Events, PlayerInfo, ReplayData, Score
    from renderer.render import Renderer

    def make_player(pid: int, team_id: int, relation: int) -> PlayerInfo:
        return PlayerInfo(
            account_db_id=pid,
            id=pid,
            clan_color=0,
            clan_id=0,
            clan_tag="",
            max_health=10000,
            name=f"P{pid}",
            realm="ASIA",
            ship_id=1000 + pid,
            team_id=team_id,
            is_bot=False,
            ship_params_id=4181604144,
            relation=relation,
            hull=None,
            abilities=(),
            modernization=(),
            ship_components={"artillery": "", "fireControl": ""},
        )

    evt = Events(
        time_left=1000,
        evt_vehicle={},
        evt_building={},
        evt_plane={},
        evt_ward={},
        evt_smoke={},
        evt_shot=[],
        evt_torpedo={},
        evt_hits=[],
        evt_consumable={},
        evt_control={},
        evt_score={0: Score(0, 0), 1: Score(1, 0)},
        evt_damage_maps={"Enemy": {}, "Agro": {}, "Spot": {}},
        evt_frag=[],
        evt_ribbon={},
        evt_achievement={},
        evt_times_to_win=None,
        evt_chat=[],
        evt_acoustic_torpedo={},
    )
    p1 = make_player(1, 0, -1)
    p2 = make_player(2, 1, 1)
    rd_g = ReplayData(
        game_arena_id=1,
        game_version="15_9_0",
        game_map="16_OC_bees_to_honey",
        game_battle_type=1249,
        game_win_score=1000,
        game_result=BattleResult(0, 0),
        owner_avatar_id=1,
        owner_vehicle_id=1001,
        owner_id=1,
        player_info={1: p1, 2: p2},
        building_info={},
        events={0: evt},
    )
    rd_r = ReplayData(
        game_arena_id=1,
        game_version="15_9_0",
        game_map="16_OC_bees_to_honey",
        game_battle_type=1249,
        game_win_score=1000,
        game_result=BattleResult(0, 0),
        owner_avatar_id=2,
        owner_vehicle_id=1002,
        owner_id=2,
        player_info={1: p1._replace(relation=1), 2: p2._replace(relation=-1)},
        building_info={},
        events={0: evt},
    )

    class TrackingWriter:
        def __init__(self):
            self.closed = False

        def send(self, frame):
            if frame is not None:
                raise RuntimeError("simulated frame failure")

        def close(self):
            self.closed = True

    # Non-native Renderer.start closes writer in finally
    w1 = TrackingWriter()
    r1 = Renderer(rd_g, logs=False)
    with patch.object(r1, "get_writer", return_value=w1):
        with pytest.raises(RuntimeError, match="simulated frame failure"):
            r1.start("out.mp4", fps=2, interpolation="duplicate")
    assert w1.closed is True

    # RenderDual.start closes writer in finally
    w2 = TrackingWriter()
    dual = RenderDual(rd_g, rd_r, use_tqdm=False, logs=False)
    with patch.object(dual, "get_writer", return_value=w2):
        with pytest.raises(RuntimeError, match="simulated frame failure"):
            dual.start("out.mp4", fps=2, interpolation="duplicate")
    assert w2.closed is True
