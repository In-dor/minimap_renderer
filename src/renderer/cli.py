from __future__ import annotations

import argparse
import glob
import importlib.metadata
import inspect
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from renderer import i18n
from renderer.data import ParseConfig
from renderer.layout import (
    ASPECT_MODES,
    DEFAULT_RESOLUTION_8_5,
    DEFAULT_RESOLUTION_16_9,
    LOGICAL_HEIGHT,
    LOGICAL_LEFT_PANE_W,
    minimap_only_size_for_height,
)
from renderer.render import (
    ENCODER_MODES,
    INTERPOLATION_MODES,
    VIDEO_CODECS,
    RenderDual,
    Renderer,
)
from renderer.report import ReportOptions, generate_battle_report
from renderer.utils import LOGGER
from replay_parser import ReplayParser

_SINGLE_FILE_SUFFIXES = frozenset({".mp4", ".mkv", ".mov", ".webm", ".png", ".jpg", ".jpeg"})


class _ResolutionAction(argparse.Action):
    """Stores parsed resolution while recording whether ``--resolution`` was explicit."""

    def __call__(self, parser, namespace, values, option_string=None):
        setattr(namespace, self.dest, values)
        setattr(namespace, "_resolution_explicit", True)


class _ExplicitInterpolationAction(argparse.Action):
    """Stores interpolation mode while recording whether ``--interpolation`` was explicit."""

    def __call__(self, parser, namespace, values, option_string=None):
        setattr(namespace, self.dest, values)
        setattr(namespace, "_interpolation_explicit", True)


def get_package_version() -> str:
    """Returns installed package version or falls back to ``'1.0.0'``."""
    try:
        return importlib.metadata.version("minimap-renderer")
    except importlib.metadata.PackageNotFoundError:
        return "1.0.0"


def resolution(value: str) -> tuple[int, int]:
    try:
        width, height = map(int, value.lower().split("x", maxsplit=1))
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            "resolution must use WIDTHxHEIGHT, for example 1920x1080"
        ) from exc

    if width <= 0 or height <= 0 or width % 2 or height % 2:
        raise argparse.ArgumentTypeError(
            "resolution width and height must be positive even numbers"
        )
    return width, height


def parse_timestamp(value: str) -> int:
    """Parses a clip timestamp in seconds (``90``), ``MM:SS``, or ``HH:MM:SS``."""
    raw = value.strip()
    if not raw:
        raise argparse.ArgumentTypeError(
            "timestamp must be non-negative seconds or MM:SS (for example 01:30 or 90)"
        )

    parts = raw.split(":")
    if len(parts) == 1:
        if not parts[0].isdigit():
            raise argparse.ArgumentTypeError(
                f"invalid timestamp '{value}': expected non-negative seconds or MM:SS"
            )
        return int(parts[0])

    if len(parts) == 2:
        mins_s, secs_s = parts
        if not (mins_s.isdigit() and secs_s.isdigit()):
            raise argparse.ArgumentTypeError(
                f"invalid timestamp '{value}': expected MM:SS with non-negative integers"
            )
        mins, secs = int(mins_s), int(secs_s)
        if secs >= 60:
            raise argparse.ArgumentTypeError(
                f"invalid timestamp '{value}': seconds must be between 00 and 59"
            )
        return mins * 60 + secs

    if len(parts) == 3:
        hrs_s, mins_s, secs_s = parts
        if not (hrs_s.isdigit() and mins_s.isdigit() and secs_s.isdigit()):
            raise argparse.ArgumentTypeError(
                f"invalid timestamp '{value}': expected HH:MM:SS with non-negative integers"
            )
        hrs, mins, secs = int(hrs_s), int(mins_s), int(secs_s)
        if mins >= 60 or secs >= 60:
            raise argparse.ArgumentTypeError(
                f"invalid timestamp '{value}': minutes and seconds must be between 00 and 59"
            )
        return hrs * 3600 + mins * 60 + secs

    raise argparse.ArgumentTypeError(
        f"invalid timestamp '{value}': expected seconds, MM:SS, or HH:MM:SS"
    )


def resolve_cli_resolution(
    parsed_resolution: tuple[int, int] | None,
    *,
    aspect: str = "auto",
    no_hud: bool = False,
    resolution_explicit: bool = False,
) -> tuple[int, int]:
    """Resolves final output resolution from ``--resolution``, ``--aspect``, and ``--no-hud``."""
    if resolution_explicit and parsed_resolution is not None:
        return parsed_resolution

    if aspect == "8:5":
        base_res = DEFAULT_RESOLUTION_8_5
    elif aspect == "16:9":
        base_res = DEFAULT_RESOLUTION_16_9
    else:
        base_res = parsed_resolution or DEFAULT_RESOLUTION_16_9

    if no_hud:
        return minimap_only_size_for_height(base_res[1])
    return base_res


def resolve_languages(lang: str | None) -> tuple[str, str]:
    """Resolves ``(video_lang, report_lang)`` from CLI ``--lang``.

    When omitted, video HUD defaults to ``"en"`` and 2.4K battle reports default
    to ``"zh"``. When explicitly provided, both use the selected language.
    """
    if lang is None:
        return ("en", "zh")
    normalized = i18n.normalize_lang(lang)
    return (normalized, normalized)


def discover_replays(inputs: Sequence[str]) -> tuple[list[Path], list[str]]:
    """Expands file paths, directories, and glob patterns into ordered unique replay paths.

    Returns ``(discovered_paths, unmatched_inputs)``. Existing paths are checked before
    glob expansion so Windows paths containing brackets (e.g. ``[tools]``) work cleanly.
    """
    discovered: list[Path] = []
    unmatched: list[str] = []
    seen: set[Path] = set()

    def _add(path: Path) -> None:
        resolved = path.resolve()
        if resolved not in seen:
            seen.add(resolved)
            discovered.append(path)

    for raw in inputs:
        candidate = Path(raw)
        if candidate.is_file():
            _add(candidate)
            continue
        if candidate.is_dir():
            matches = sorted(
                p
                for p in candidate.iterdir()
                if p.is_file() and p.suffix.lower() == ".wowsreplay"
            )
            if not matches:
                unmatched.append(raw)
            else:
                for match in matches:
                    _add(match)
            continue
        if glob.has_magic(raw):
            raw_matches = sorted(Path(m) for m in glob.glob(raw, recursive=True))
            file_matches = [m for m in raw_matches if m.is_file()]
            wows_matches = [m for m in file_matches if m.suffix.lower() == ".wowsreplay"]
            selected = wows_matches if wows_matches else file_matches
            if not selected:
                unmatched.append(raw)
            else:
                for match in selected:
                    _add(match)
            continue
        unmatched.append(raw)

    return discovered, unmatched


def _filter_call_kwargs(
    func: Any,
    kwargs: dict[str, Any],
    *,
    aliases: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Filters kwargs against ``func``'s signature when it does not accept ``**kwargs``."""
    try:
        sig = inspect.signature(func)
    except (TypeError, ValueError):
        return dict(kwargs)

    params = sig.parameters
    if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
        return dict(kwargs)

    filtered: dict[str, Any] = {}
    alias_map = aliases or {}
    for key, value in kwargs.items():
        if key in params:
            filtered[key] = value
        elif key in alias_map and alias_map[key] in params:
            filtered[alias_map[key]] = value
    return filtered


def _looks_like_directory(raw: str, *, batch: bool) -> bool:
    path = Path(raw)
    if path.exists():
        return path.is_dir()
    if raw.endswith(("/", "\\")):
        return True
    if batch:
        return path.suffix.lower() not in _SINGLE_FILE_SUFFIXES
    return False


def _is_minimap_only_resolution(res: tuple[int, int]) -> bool:
    width, height = res
    expected_w = height * LOGICAL_LEFT_PANE_W / LOGICAL_HEIGHT
    return abs(width - expected_w) <= 2.0


def _resolve_single_output_paths(
    replay_path: Path,
    *,
    output: str | None,
    report_path: str | None,
    report_only: bool,
    batch: bool,
) -> tuple[Path, Path, Path]:
    """Returns ``(video_path, builds_path, report_output_path)`` for one replay."""
    stem = replay_path.stem
    if output is not None:
        if _looks_like_directory(output, batch=batch):
            out_dir = Path(output)
            video_path = out_dir / f"{stem}.mp4"
            builds_path = out_dir / f"{stem}-builds.json"
            default_report = out_dir / f"{stem}-report.png"
        elif report_only and report_path is None:
            out_file = Path(output)
            video_path = out_file.with_suffix(".mp4")
            builds_path = out_file.with_name(f"{out_file.stem}-builds.json")
            default_report = out_file
        else:
            video_path = Path(output)
            builds_path = video_path.with_name(f"{video_path.stem}-builds.json")
            default_report = video_path.with_name(f"{video_path.stem}-report.png")
    else:
        video_path = replay_path.parent / f"{stem}.mp4"
        builds_path = replay_path.parent / f"{stem}-builds.json"
        default_report = replay_path.parent / f"{stem}-report.png"

    if report_path is not None:
        if _looks_like_directory(report_path, batch=batch):
            final_report = Path(report_path) / f"{stem}-report.png"
        else:
            final_report = Path(report_path)
    else:
        final_report = default_report

    return video_path, builds_path, final_report


def _resolve_dual_output_path(green_path: Path, output: str | None) -> Path:
    if output is None:
        return green_path.parent / f"{green_path.stem}-dual.mp4"
    if _looks_like_directory(output, batch=False):
        return Path(output) / f"{green_path.stem}-dual.mp4"
    return Path(output)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Render World of Warships .wowsreplay files into 60 FPS tactical minimap videos "
            "and 2.4K post-battle review infographics."
        )
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {get_package_version()}",
    )

    io_group = parser.add_argument_group("Input, Batch & Output")
    io_group.add_argument(
        "--replay",
        action="extend",
        nargs="+",
        required=True,
        metavar="PATH",
        help="path(s) to .wowsreplay file(s), wildcard pattern(s), or directory(ies)",
    )
    io_group.add_argument(
        "--replay-red",
        type=str,
        default=None,
        metavar="REPLAY2",
        help="opposing team .wowsreplay file for dual-perspective god's-eye rendering",
    )
    io_group.add_argument(
        "--green-tag",
        type=str,
        default="",
        metavar="TAG",
        help="green team tag label in dual-perspective mode",
    )
    io_group.add_argument(
        "--red-tag",
        type=str,
        default="",
        metavar="TAG",
        help="red team tag label in dual-perspective mode",
    )
    io_group.add_argument(
        "-o",
        "--output",
        type=str,
        default=None,
        metavar="PATH",
        help="custom output video/report file path (single) or output directory (batch)",
    )
    io_group.add_argument(
        "--skip-existing",
        action="store_true",
        help="skip rendering replays whose target output file already exists",
    )
    io_group.add_argument(
        "--no-builds",
        action="store_true",
        help="skip exporting allied ShipBuilder loadout JSON (*-builds.json)",
    )
    io_group.add_argument(
        "--report-path",
        type=str,
        default=None,
        metavar="PATH",
        help="custom output path (single) or directory (batch) for 2.4K battle report PNG",
    )

    report_mode_group = io_group.add_mutually_exclusive_group()
    report_mode_group.add_argument(
        "--no-report",
        action="store_true",
        help="disable automatic battle report infographic generation",
    )
    report_mode_group.add_argument(
        "--report-only",
        action="store_true",
        help="generate 2.4K battle report infographic only (skips video and builds JSON)",
    )

    video_group = parser.add_argument_group("Video & Canvas")
    video_group.add_argument(
        "--fps",
        type=int,
        default=60,
        help="output frame rate (default: 60)",
    )
    video_group.add_argument(
        "--speed",
        type=float,
        default=15,
        help="timelapse playback speed (default: 15x)",
    )
    video_group.add_argument(
        "--resolution",
        type=resolution,
        action=_ResolutionAction,
        default=DEFAULT_RESOLUTION_16_9,
        metavar="WIDTHxHEIGHT",
        help="output resolution (default: 1920x1080)",
    )
    video_group.add_argument(
        "--aspect",
        choices=ASPECT_MODES,
        default="auto",
        help=(
            "preset aspect ratio when --resolution is omitted: auto, 16:9 (1920x1080), "
            "or 8:5 (1920x1200) (default: auto)"
        ),
    )
    video_group.add_argument(
        "--no-hud",
        action="store_true",
        help="render minimap only without right-side HUD panel",
    )
    video_group.add_argument(
        "--quality",
        type=int,
        choices=range(1, 11),
        default=8,
        metavar="1-10",
        help="encoding quality (default: 8)",
    )
    video_group.add_argument(
        "--interpolation",
        choices=INTERPOLATION_MODES,
        action=_ExplicitInterpolationAction,
        default="native",
        help="frame interpolation mode (default: native; dual mode defaults to blend)",
    )
    video_group.add_argument(
        "--codec",
        choices=VIDEO_CODECS,
        default="h264",
        help="video codec (default: h264)",
    )
    video_group.add_argument(
        "--encoder",
        choices=ENCODER_MODES,
        default="auto",
        help="video encoder; auto probes hardware and falls back to CPU (default: auto)",
    )

    tactical_group = parser.add_argument_group("Slicing, Pacing & Layers")
    tactical_group.add_argument(
        "--start",
        type=parse_timestamp,
        default=None,
        metavar="MM:SS",
        help="clip start battle time in MM:SS or seconds (fast-forwards state without rendering)",
    )
    tactical_group.add_argument(
        "--end",
        type=parse_timestamp,
        default=None,
        metavar="MM:SS",
        help="clip end battle time in MM:SS or seconds (must be greater than --start)",
    )
    tactical_group.add_argument(
        "--slowmo-kills",
        action="store_true",
        help="automatically slow down playback around ship kills",
    )
    tactical_group.add_argument(
        "--slowmo-factor",
        type=float,
        default=0.33,
        metavar="FACTOR",
        help="playback speed multiplier during kill slow-motion (default: 0.33)",
    )
    tactical_group.add_argument(
        "--ending",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="force-show (--ending) or skip (--no-ending) the VICTORY/DEFEAT/DRAW banner",
    )
    tactical_group.add_argument(
        "--timeline",
        action="store_true",
        help="show bottom event progress timeline bar with kill and cap markers",
    )
    tactical_group.add_argument(
        "--trail-seconds",
        type=int,
        default=45,
        metavar="N",
        help="fading ship wake trail duration in battle seconds; 0 disables (default: 45)",
    )
    tactical_group.add_argument(
        "--hide-smoke",
        action="store_true",
        help="hide smoke screen layer",
    )
    tactical_group.add_argument(
        "--hide-shots",
        action="store_true",
        help="hide artillery shell tracer layer",
    )
    tactical_group.add_argument(
        "--hide-labels",
        action="store_true",
        help="hide ship name and HP bar labels on the minimap",
    )
    tactical_group.add_argument(
        "--hide-ribbons",
        action="store_true",
        help="hide ribbons and achievement medals in the right HUD panel",
    )
    tactical_group.add_argument(
        "--hide-trails",
        action="store_true",
        help="hide fading ship trails",
    )
    tactical_group.add_argument(
        "--hide-ranges",
        action="store_true",
        help="hide owner main-battery range, concealment, and RPF rings",
    )
    tactical_group.add_argument(
        "--hide-mechanics",
        action="store_true",
        help="hide special game-mode mechanics layer (storms, airships, buffs, missiles, mines)",
    )
    tactical_group.add_argument(
        "--no-chat",
        action="store_true",
        help="disable chat panel in both video HUD and 2.4K battle report",
    )
    tactical_group.add_argument(
        "--no-quick-cmd",
        action="store_true",
        help="exclude tactical quick radio commands from the video chat log",
    )
    tactical_group.add_argument(
        "--team-tracers",
        action="store_true",
        help="color artillery tracers by team instead of shell type (AP/HE/SAP)",
    )
    tactical_group.add_argument(
        "--no-progress",
        action="store_true",
        help="disable tqdm console progress bar",
    )
    tactical_group.add_argument(
        "--enable-b-mechanics",
        action="store_true",
        help="enable optional B-tier tactical protocol extraction (RPF, talents, shell details)",
    )

    locale_group = parser.add_argument_group("Localization, Privacy & Report")
    locale_group.add_argument(
        "--lang",
        choices=i18n.SUPPORTED_LANGS,
        default=None,
        help="UI language (zh|en|ja|ko); omitted defaults to en for video and zh for report",
    )
    locale_group.add_argument(
        "--anon",
        action="store_true",
        help="anonymize player nicknames, clan tags, and account/clan IDs",
    )
    locale_group.add_argument(
        "--anon-keep-self",
        action="store_true",
        help="anonymize all other players while keeping the recorder's own identity",
    )
    locale_group.add_argument(
        "--compact-ops",
        action="store_true",
        help="fold low-impact AI reinforcement waves in Operations battle reports",
    )
    return parser


def _validate_args(parser: argparse.ArgumentParser, namespace: argparse.Namespace) -> None:
    if namespace.fps <= 0:
        parser.error("--fps must be greater than 0")
    if namespace.speed <= 0:
        parser.error("--speed must be greater than 0")
    if namespace.trail_seconds < 0:
        parser.error("--trail-seconds must be greater than or equal to 0")
    if not (0.0 < namespace.slowmo_factor <= 1.0):
        parser.error("--slowmo-factor must be within (0, 1]")
    if (
        namespace.start is not None
        and namespace.end is not None
        and namespace.start >= namespace.end
    ):
        parser.error("--start must be strictly less than --end")
    if namespace.replay_red is not None:
        if namespace.report_only:
            parser.error("--replay-red cannot be combined with --report-only")
        if (
            getattr(namespace, "_interpolation_explicit", False)
            and namespace.interpolation == "native"
        ):
            parser.error(
                "--replay-red does not support --interpolation native; use blend or duplicate"
            )


def _parse_replay_file(
    replay_path: Path,
    *,
    strict: bool,
    parse_config: ParseConfig,
) -> dict[str, Any]:
    with open(replay_path, "rb") as fp:
        parser_kwargs = _filter_call_kwargs(
            ReplayParser,
            {
                "strict": strict,
                "raw_data_output": False,
                "parse_config": parse_config,
            },
        )
        return ReplayParser(fp, **parser_kwargs).get_info()


def _render_dual_replays(
    green_path: Path,
    red_path: Path,
    namespace: argparse.Namespace,
    *,
    target_resolution: tuple[int, int],
    video_lang: str,
    effective_anon: bool,
    parse_config: ParseConfig,
) -> int:
    if not red_path.is_file():
        LOGGER.error("Red-team replay file not found: %s", red_path)
        return 1

    video_path = _resolve_dual_output_path(green_path, namespace.output)
    if namespace.skip_existing and video_path.exists():
        LOGGER.info("Skipping existing dual video: %s", video_path)
        return 0

    dual_interpolation = (
        namespace.interpolation
        if getattr(namespace, "_interpolation_explicit", False)
        else "blend"
    )
    if not getattr(namespace, "_interpolation_explicit", False):
        LOGGER.info("Dual-perspective mode uses 'blend' interpolation by default.")

    dual_logs = (
        False
        if namespace.no_hud or _is_minimap_only_resolution(target_resolution)
        else True
    )

    LOGGER.info("Parsing green replay: %s", green_path)
    g_info = _parse_replay_file(green_path, strict=True, parse_config=parse_config)
    LOGGER.info("Parsing red replay: %s", red_path)
    r_info = _parse_replay_file(red_path, strict=True, parse_config=parse_config)

    dual_init_kwargs = _filter_call_kwargs(
        RenderDual,
        {
            "green_tag": namespace.green_tag,
            "red_tag": namespace.red_tag,
            "logs": dual_logs,
            "team_tracers": namespace.team_tracers,
            "use_tqdm": not namespace.no_progress,
            "lang": video_lang,
            "anon": effective_anon,
            "anon_keep_self": namespace.anon_keep_self,
        },
    )
    dual_renderer = RenderDual(
        g_info["hidden"]["replay_data"],
        r_info["hidden"]["replay_data"],
        **dual_init_kwargs,
    )

    video_path.parent.mkdir(parents=True, exist_ok=True)
    dual_start_kwargs = _filter_call_kwargs(
        dual_renderer.start,
        {
            "fps": namespace.fps,
            "speed": namespace.speed,
            "resolution": target_resolution,
            "quality": namespace.quality,
            "interpolation": dual_interpolation,
            "encoder": namespace.encoder,
            "video_codec": namespace.codec,
            "start_time": namespace.start,
            "end_time": namespace.end,
        },
        aliases={"video_codec": "codec"},
    )
    LOGGER.info("Rendering dual-perspective replay video...")
    dual_renderer.start(str(video_path), **dual_start_kwargs)
    LOGGER.info("The dual video file is at: %s", video_path)
    LOGGER.info("Done.")
    return 0


def _render_single_replay(
    replay_path: Path,
    namespace: argparse.Namespace,
    *,
    target_resolution: tuple[int, int],
    video_lang: str,
    effective_anon: bool,
    parse_config: ParseConfig,
    report_options: ReportOptions,
    batch: bool,
) -> str:
    """Processes one replay file and returns ``'rendered'`` or ``'skipped'``."""
    video_path, builds_path, report_output_path = _resolve_single_output_paths(
        replay_path,
        output=namespace.output,
        report_path=namespace.report_path,
        report_only=namespace.report_only,
        batch=batch,
    )

    if namespace.report_only:
        if namespace.skip_existing and report_output_path.exists():
            LOGGER.info("Skipping existing battle report: %s", report_output_path)
            return "skipped"

        report_output_path.parent.mkdir(parents=True, exist_ok=True)
        LOGGER.info("Generating 2.4K Ultra-HD battle report (--report-only)...")
        if namespace.enable_b_mechanics:
            replay_info = _parse_replay_file(
                replay_path, strict=False, parse_config=parse_config
            )
            generate_battle_report(
                str(replay_path),
                str(report_output_path),
                replay_info=replay_info,
                options=report_options,
            )
        else:
            generate_battle_report(
                str(replay_path),
                str(report_output_path),
                options=report_options,
            )
        LOGGER.info("Battle report saved to: %s", report_output_path)
        return "rendered"

    if namespace.skip_existing and video_path.exists():
        LOGGER.info("Skipping existing output video: %s", video_path)
        return "skipped"

    LOGGER.info("Parsing the replay file: %s", replay_path)
    replay_info = _parse_replay_file(
        replay_path, strict=True, parse_config=parse_config
    )
    LOGGER.info(
        "Replay has version %s",
        replay_info["open"].get("clientVersionFromExe", "unknown"),
    )
    LOGGER.info("Rendering the replay file...")
    hidden = replay_info["hidden"]
    renderer_init_kwargs = _filter_call_kwargs(
        Renderer,
        {
            "logs": not namespace.no_hud,
            "enable_chat": not namespace.no_chat,
            "anon": effective_anon,
            "anon_keep_self": namespace.anon_keep_self,
            "use_tqdm": not namespace.no_progress,
            "team_tracers": namespace.team_tracers,
            "lang": video_lang,
            "enable_quick_cmd": not namespace.no_quick_cmd,
            "hide_smoke": namespace.hide_smoke,
            "hide_shots": namespace.hide_shots,
            "hide_labels": namespace.hide_labels,
            "hide_ribbons": namespace.hide_ribbons,
            "hide_trails": namespace.hide_trails,
            "hide_ranges": namespace.hide_ranges,
            "hide_mechanics": namespace.hide_mechanics,
            "trail_seconds": namespace.trail_seconds,
            "show_timeline": namespace.timeline,
            "open_meta": replay_info.get("open"),
            "quick_commands": hidden.get("quick_commands"),
            "battle_start_time": hidden.get("battle_start_time"),
        },
    )
    renderer = Renderer(
        hidden["replay_data"],
        **renderer_init_kwargs,
    )

    video_path.parent.mkdir(parents=True, exist_ok=True)
    if not namespace.no_builds:
        builds_path.parent.mkdir(parents=True, exist_ok=True)
        with open(builds_path, "w", encoding="utf-8") as fp:
            json.dump(renderer.get_player_build(), fp, indent=4, ensure_ascii=False)

    start_kwargs = _filter_call_kwargs(
        renderer.start,
        {
            "fps": namespace.fps,
            "speed": namespace.speed,
            "resolution": target_resolution,
            "quality": namespace.quality,
            "interpolation": namespace.interpolation,
            "encoder": namespace.encoder,
            "video_codec": namespace.codec,
            "start_time": namespace.start,
            "end_time": namespace.end,
            "slowmo_kills": namespace.slowmo_kills,
            "slowmo_factor": namespace.slowmo_factor,
            "ending": namespace.ending,
        },
        aliases={"video_codec": "codec"},
    )
    renderer.start(str(video_path), **start_kwargs)
    LOGGER.info("The video file is at: %s", video_path)

    if not namespace.no_report:
        if namespace.skip_existing and report_output_path.exists():
            LOGGER.info("Skipping existing battle report: %s", report_output_path)
        else:
            LOGGER.info("Generating 2.4K Ultra-HD battle report...")
            try:
                report_output_path.parent.mkdir(parents=True, exist_ok=True)
                generate_battle_report(
                    str(replay_path),
                    str(report_output_path),
                    replay_info=replay_info,
                    options=report_options,
                )
                LOGGER.info("Battle report saved to: %s", report_output_path)
            except Exception as exc:
                LOGGER.warning("Failed to generate battle report: %s", exc)

    return "rendered"


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    namespace = parser.parse_args(argv)
    _validate_args(parser, namespace)

    target_resolution = resolve_cli_resolution(
        namespace.resolution,
        aspect=namespace.aspect,
        no_hud=namespace.no_hud,
        resolution_explicit=getattr(namespace, "_resolution_explicit", False),
    )
    video_lang, report_lang = resolve_languages(namespace.lang)
    effective_anon = bool(namespace.anon or namespace.anon_keep_self)
    parse_config = ParseConfig(
        enable_a_mechanics=True,
        enable_b_mechanics=bool(namespace.enable_b_mechanics),
    )
    report_options = ReportOptions(
        lang=report_lang,
        anon=effective_anon,
        anon_keep_self=bool(namespace.anon_keep_self),
        compact_ops=bool(namespace.compact_ops),
        no_chat=bool(namespace.no_chat),
    )

    replays, unmatched = discover_replays(namespace.replay)

    if namespace.replay_red is not None:
        if len(namespace.replay) > 1 or len(replays) > 1:
            parser.error("--replay-red requires exactly one green --replay file")
        if unmatched or not replays:
            for item in unmatched or namespace.replay:
                LOGGER.error("Replay input not found: %s", item)
            return 1
        try:
            return _render_dual_replays(
                replays[0],
                Path(namespace.replay_red),
                namespace,
                target_resolution=target_resolution,
                video_lang=video_lang,
                effective_anon=effective_anon,
                parse_config=parse_config,
            )
        except Exception as exc:
            LOGGER.error("Failed to render dual replay: %s", exc, exc_info=True)
            return 1

    batch = len(replays) > 1
    if batch:
        if namespace.output is not None and not _looks_like_directory(
            namespace.output, batch=True
        ):
            parser.error("-o/--output must be a directory when rendering multiple replays")
        if namespace.report_path is not None and not _looks_like_directory(
            namespace.report_path, batch=True
        ):
            parser.error("--report-path must be a directory when rendering multiple replays")

    failures: list[tuple[str, Exception]] = []
    for item in unmatched:
        err = FileNotFoundError(
            f"Replay input not found or matched no .wowsreplay files: {item}"
        )
        LOGGER.error("%s", err)
        failures.append((item, err))

    succeeded = 0
    skipped = 0
    for replay_path in replays:
        try:
            status = _render_single_replay(
                replay_path,
                namespace,
                target_resolution=target_resolution,
                video_lang=video_lang,
                effective_anon=effective_anon,
                parse_config=parse_config,
                report_options=report_options,
                batch=batch,
            )
            if status == "skipped":
                skipped += 1
            else:
                succeeded += 1
        except Exception as exc:
            LOGGER.error("Failed to process replay %s: %s", replay_path, exc, exc_info=True)
            failures.append((str(replay_path), exc))

    total = len(replays) + len(unmatched)
    if total > 1 or failures:
        LOGGER.info(
            "Batch summary: %d succeeded, %d skipped, %d failed (total %d).",
            succeeded,
            skipped,
            len(failures),
            total,
        )
    else:
        LOGGER.info("Done.")

    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
