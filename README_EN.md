<div align="center">

# Minimap Renderer

**Turn World of Warships replays into native 16:9 `1920×1080` 60 FPS tactical minimap videos and 4-language 2.4K post-battle review infographics**

[简体中文](README.md) · [Report an Issue](https://github.com/In-dor/minimap_renderer/issues) · [Contributing](.github/CONTRIBUTING.md) · [Original Project](https://github.com/WoWs-Builder-Team/minimap_renderer)

[![Tests](https://github.com/In-dor/minimap_renderer/actions/workflows/tests.yml/badge.svg)](https://github.com/In-dor/minimap_renderer/actions/workflows/tests.yml)
[![Python 3.10–3.13](https://img.shields.io/badge/Python-3.10%E2%80%933.13-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Game Version](https://img.shields.io/badge/WoWS-≤%2015.11.0-00B4D8)](https://github.com/In-dor/minimap_renderer)
[![License: AGPL-3.0](https://img.shields.io/badge/License-AGPL--3.0-2E7D32.svg)](LICENSE)
[![Maintained](https://img.shields.io/badge/status-maintained-00A86B.svg)](https://github.com/In-dor/minimap_renderer)

<img src="images/minimap.gif" alt="Minimap Renderer tactical video demo" width="920">

</div>

> [!IMPORTANT]
> The upstream [WoWs-Builder-Team/minimap_renderer](https://github.com/WoWs-Builder-Team/minimap_renderer) repository has been archived and is no longer maintained. **[In-dor/minimap_renderer](https://github.com/In-dor/minimap_renderer)** is the actively maintained fork featuring native 16:9 widescreen rendering, advanced tactical/mechanics layers, a 4-language 2.4K battle report engine, and a unified batch-capable CLI. Please install updates and report issues here.

`Minimap Renderer` is a tactical visualization and post-battle analysis toolkit for *World of Warships* `.wowsreplay` files. From a single replay pass, it produces a **native 16:9 `1920×1080` ghost-free 60 FPS minimap timelapse video**, a **4-language 2.4K post-battle tactical review infographic** backed by official server settlement data, and **ShipBuilder loadout links**, with built-in CLI support for **directory batch rendering** and **dual-perspective tournament renders**.

---

## Key Features

### 1. Native 16:9 Widescreen Minimap Video & Modernized HUD (`*.mp4`)

- **Native `1920×1080` (`16:9`) Height-Anchored Layout**: Driven by an immutable `LayoutMetrics` geometry engine that renders directly at target resolution—defaulting to widescreen `1920×1080` while natively supporting `1280×720`, `2560×1440`, `3840×2160`, classic `8:5` (`1920×1200` / `1360×850`), and `--no-hud` minimap-only outputs (`1016×1080` / `1130×1200`). In 16:9 mode, the right tactical sidebar expands naturally (`5×8` ribbons/achievements vs. `4×6` in 8:5, with wider kill feed and chat rows).
- **Native State Interpolation (`native` 60 FPS)**: Computes continuous intermediate positions and headings for ships, squadrons, shells, and torpedoes using real per-interval `dt` pacing—eliminating frame-blending ghosting and timestamp-jump teleports.
- **Highlight Slicing, Kill Slow-Mo & Event Timeline**:
  - **`--start MM:SS` / `--end MM:SS` Clip Slicing**: Fast-forwards replay state before `--start` with zero image allocations so dead ships, wake trails, consumables, kill feed, chat, shells, and torpedoes stay 100% accurate at any clip boundary;
  - **`--slowmo-kills` Automatic Kill Slow-Motion**: Detects and merges kill windows with smooth cosine ease-in/out pacing (default `--slowmo-factor 0.33`) and synchronized `frame_delta` motion;
  - **`--timeline` Bottom Event Bar**: Reserves a clean bottom bar outside the minimap displaying match progress, green/red kill diamonds, gold cap-flip/medal ticks, and slow-mo highlights;
  - **Fine-Grained Layer Toggles**: Toggle layers on demand via `--hide-smoke`, `--hide-shots`, `--hide-labels`, `--hide-ribbons`, `--hide-trails`, `--hide-ranges`, `--hide-mechanics`, `--no-chat`, and `--no-quick-cmd`.
- **Advanced Tactical Overlays & New Mechanics Visualization**:
  - **Fading Ship Wake Trails (`--trail-seconds`)**: Draws 4-step fading trails (default 45s), cleanly segmented across unspotted gaps and fading out after sinking;
  - **Range, Real-Time Concealment & RPF Rings**: Overlays the recorder's main-battery range (including Spotter Plane boost), server-accurate dynamic concealment radius (reacting live to gun bloom, smoke, and cyclones), and optional 16-sector RPF directional arcs (`--enable-b-mechanics`);
  - **Squadron Heading Chevrons & HP Bars**: Keeps squadron class icons upright and crisp while adding quantized directional chevrons, short wake trails, and squadron HP bars;
  - **Submarines & Special Mode Mechanics**: Renders low-clutter, Z-ordered overlays for submarine 3px depth bars, sonar ping arcs, oil leaks, Submarine Surveillance double-dashed rings, expanding Hydrophone pulse waves, moving storm/weather zones, Airship Escort paths & progress icons, Arms Race buff drops, ASW air drops, missiles, minefields, and combat-instruction gold outlines—plus instant consumable-interruption sync;
  - **Radio Commands in Video Chat**: Decodes `Avatar.receive_CommonCMD` using the control-point snapshot at event time and renders cyan `[CMD]` lines in the HUD chat card (with 3s per-player deduplication).
- **4-Language HUD & Unified Privacy Redaction**: Supports `--lang en|zh|ja|ko` with bundled CJK/Latin/Cyrillic fonts and shared `--anon` / `--anon-keep-self` anonymization across HUD headers, kill feed, and chat.
- **High-Throughput Async Pipeline**: Combines RGB frame-buffer pooling, connected-cluster supersampled smoke caching, 1 Hz static base/dead-ship separation, cached FFmpeg encoder detection, and background GPU encoding.

### 2. 4-Language 2.4K Post-Battle Review Infographic (`*-report.png`)

<div align="center">
  <img src="images/battle_report_en.png" alt="2.4K Post-Battle Review Infographic Preview" width="920">
</div>

- **Offline 4-Language Support (`zh` / `en` / `ja` / `ko`)**: Bundled lightweight offline UI & game catalogs (zero external `global.mo` required) with overflow-safe typography across all cards.
- **Zero-Overhead Single-Pass Extraction**: Reuses in-memory parsed replay data when paired with video rendering, extracting official `Packet 0x22` (`playersPublicInfo`) settlement stats and binary radio commands in one pass—or standalone in ~1 second via `--report-only`.
- **Enhanced Personal Spotlight Hero Card**: Displays ship tier/class/nation, survival/killer attribution, gold division badge, **weapon-category damage breakdown**, 4-way combat stats, **distance traveled / cap & defense points / main-battery hit rate pill bar**, **main-battery shell penetration ratio bar**, **sunk targets list**, adaptive achievement medals, and full ribbon grid.
- **Operations Star-Rating Header & `--compact-ops` Folding**: Automatically detects PvE Operations to render a 5-star rating header and dual-column primary/secondary objectives checklist; `--compact-ops` folds low-impact AI reinforcement waves into a concise summary row (cutting tall Operations report heights by ~50%).
- **Mode-Adaptive Dual Team Scoreboards**: Adds a **dual-team ship-class survival silhouette bar** (switching to `CV/BB/CA/DD/SS` counters in large Operations), normalized damage Data Bars, damage dealt, spotting damage, damage taken, potential damage, Base XP (with automatic Raw XP fallback in Training/Clan rooms), and per-player medal badges.
- **Dual-Layer Battle Pacing Chart & Embedded `760×760` Tactical Minimap**:
  - **Top Subplot**: Live team HP advantage envelope + secondary-axis team score lines (or Operation task completion markers) + anti-overlap event markers (First Blood, cap flips, owner medals, and legendary commander talent triggers);
  - **Bottom Subplot**: Recorder cumulative damage gradient curve + 60-second segmented DPM bars highlighting peak output intervals;
  - Paired with the `760×760` static trajectory minimap on the left and single-pass dual-column chat/radio comms log on the bottom right.
- **Full-Surface `--anon` / `--anon-keep-self` Privacy Redaction**: Anonymizes players, clan tags, division mates, killers, and chat mentions, zeroes `account_db_id`/`clan_id`, and never echoes the raw replay filename in the footer.

### 3. Batch Rendering, Build Export & Dual-Team Tournament View

- **Directory & Glob Batch Rendering**: Pass multiple files, wildcards, or directories to `--replay` with `-o OUTPUT_DIR`, `--skip-existing`, per-replay error isolation with summary exit codes, and in-process cache reuse.
- **Automatic Build Export (`*-builds.json`)**: Extracts allied upgrades, consumables, signals, and commander skills into [WoWs ShipBuilder](https://app.wowssb.com/) URLs (disable with `--no-builds`).
- **Dual-Perspective Tournament Render (`--replay-red` / `RenderDual`)**: Merge opposing-team replays from the same match directly from the CLI via `--replay-red` into a single fog-free tactical video.

---

## Installation

### Requirements

- Python `3.10` – `3.13`
- Windows or Linux
- A valid *World of Warships* `.wowsreplay` file

FFmpeg is bundled automatically via `imageio-ffmpeg`, so no separate system FFmpeg installation is normally required.

> [!TIP]
> Pre-built `.whl` packages are also published on [GitHub Releases](https://github.com/In-dor/minimap_renderer/releases) and can be installed directly via `pip install minimap_renderer-*.whl`.

### Windows

```bat
py -3.10 -m venv .venv
.venv\Scripts\activate
python -m pip install --upgrade pip
pip install --upgrade git+https://github.com/In-dor/minimap_renderer.git
```

### Linux

```bash
python3.10 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install --upgrade git+https://github.com/In-dor/minimap_renderer.git
```

Installation provides three equivalent CLI entry points:
- `minimap-renderer` (recommended)
- `wows-minimap` (short alias)
- `python -m render` (backward-compatible module entry)

---

## Quick Start

Render a replay with the recommended defaults (native 16:9 `1920×1080`, 60 FPS, 15× speed, producing the MP4 video, ShipBuilder JSON, and 2.4K battle report):

```bash
minimap-renderer --replay "path/to/battle.wowsreplay"
```

Windows example (`wows-minimap` and `python -m render` accept the exact same flags):

```bat
minimap-renderer --replay "F:\Replays\20260713_165525_PRSB510-Slava_54_Faroe.wowsreplay"
```

By default, output files are saved next to the replay (customize with `-o` / `--report-path`):

```text
battle.mp4            # 1920x1080 (16:9) 60 FPS tactical minimap timelapse video
battle-builds.json    # Allied player WoWs ShipBuilder loadout links
battle-report.png     # 2.4K Ultra-HD post-battle review infographic
```

### Common Recipes

**Generate only the 2.4K battle report (~1s, localized & compact Operations):**

```bash
minimap-renderer --replay "battle.wowsreplay" --report-only --lang en --compact-ops
```

**Render a highlight clip with kill slow-motion and bottom event timeline:**

```bash
minimap-renderer --replay "battle.wowsreplay" \
  --start 04:00 --end 09:30 --slowmo-kills --timeline
```

**Classic 8:5 (`1920×1200`), 1440p (`2560×1440`), or minimap-only (`--no-hud`):**

```bash
minimap-renderer --replay "battle.wowsreplay" --aspect 8:5
minimap-renderer --replay "battle.wowsreplay" --resolution 2560x1440
minimap-renderer --replay "battle.wowsreplay" --no-hud
```

**Privacy-safe sharing (or keep only your own name with `--anon-keep-self`):**

```bash
minimap-renderer --replay "battle.wowsreplay" --anon --lang en
minimap-renderer --replay "battle.wowsreplay" --anon-keep-self
```

**Batch-render a directory (skipping existing outputs with per-replay error isolation):**

```bash
minimap-renderer --replay "replays/" -o "outputs/" --skip-existing
```

---

## Command-Line Options

```text
minimap-renderer --replay PATH [PATH ...]
                 [--replay-red REPLAY2] [--green-tag TAG] [--red-tag TAG]
                 [-o PATH] [--skip-existing] [--no-builds]
                 [--no-report | --report-only] [--report-path PATH]
                 [--fps FPS] [--speed SPEED] [--resolution WIDTHxHEIGHT]
                 [--aspect {auto,16:9,8:5}] [--no-hud] [--quality 1-10]
                 [--interpolation {native,blend,motion,duplicate}]
                 [--codec {h264,h265,av1}] [--encoder {auto,cpu,nvenc,qsv,vaapi,amf}]
                 [--start MM:SS] [--end MM:SS] [--slowmo-kills] [--slowmo-factor FACTOR]
                 [--ending | --no-ending] [--timeline] [--trail-seconds N]
                 [--hide-smoke] [--hide-shots] [--hide-labels] [--hide-ribbons]
                 [--hide-trails] [--hide-ranges] [--hide-mechanics]
                 [--no-chat] [--no-quick-cmd] [--team-tracers] [--no-progress]
                 [--enable-b-mechanics]
                 [--lang {zh,en,ja,ko}] [--anon] [--anon-keep-self] [--compact-ops]
                 [--version]
```

### Input, Batch & Output Controls

| Option | Default | Description |
| --- | ---: | --- |
| `--replay` | required | One or more `.wowsreplay` file paths, glob patterns (e.g. `replays/*.wowsreplay`), or directories |
| `-o`, `--output` | `None` | Custom output file or directory (single mode), or output directory (batch mode) |
| `--skip-existing` | `False` | Skip replays whose primary target output already exists |
| `--no-builds` | `False` | Skip exporting allied ShipBuilder JSON (`*-builds.json`) |
| `--no-report` | `False` | Skip automatic 2.4K battle report generation (mutually exclusive with `--report-only`) |
| `--report-only` | `False` | Generate only the 2.4K battle report infographic (mutually exclusive with `--no-report`) |
| `--report-path` | `None` | Custom output file (single) or directory (batch) for the battle report PNG |
| `--replay-red` | `None` | Opposing-team replay for dual-perspective rendering (cannot combine with `--report-only`) |
| `--green-tag` / `--red-tag` | `""` | Custom green / red team labels in dual-perspective mode |
| `--version` | — | Print installed `minimap-renderer` version and exit |

### Video Encoding & Canvas Layout

| Option | Default | Description |
| --- | ---: | --- |
| `--fps` | `60` | Output video frame rate (`> 0`; `native` mode requires `--fps >= --speed`) |
| `--speed` | `15` | Timelapse playback multiplier (e.g. `15` condenses the battle by ~15×) |
| `--resolution` | `1920x1080` | Native canvas size (positive even integers; HUD mode accepts aspect `1.55–2.40`, e.g. `1920x1080`, `2560x1440`, `1920x1200`) |
| `--aspect` | `auto` | Preset aspect when `--resolution` is omitted: `auto`, `16:9` (`1920x1080`), or `8:5` (`1920x1200`) |
| `--no-hud` | `False` | Render minimap only without right-side HUD; auto-derives `1016x1080` / `1130x1200` when `--resolution` is omitted |
| `--quality` | `8` | Encoding quality (`1-10`); `8` maps to CRF/CQ `20` for sharp UI typography and compact size |
| `--interpolation` | `native` | Frame mode: `native` (single-replay default), `blend` (dual-mode default), `motion`, or `duplicate` |
| `--codec` | `h264` | Video codec: `h264` (best compatibility), `h265` (higher compression), or `av1` |
| `--encoder` | `auto` | Backend: `auto` probes available GPU encoders and falls back to CPU, or select `cpu`/`nvenc`/`qsv`/`vaapi`/`amf` |

### Slicing, Pacing & Layer Controls

| Option | Default | Description |
| --- | ---: | --- |
| `--start` / `--end` | `None` | Clip start/end battle time in `MM:SS`, `HH:MM:SS`, or seconds (requires `start < end`) |
| `--slowmo-kills` | `False` | Automatically slow down playback around ship kills |
| `--slowmo-factor` | `0.33` | Speed multiplier during kill slow-motion windows `(0, 1]` |
| `--ending` / `--no-ending` | auto | Force-show or skip the `VICTORY/DEFEAT/DRAW` banner (auto-skipped on truncated clips) |
| `--timeline` | `False` | Show the dedicated bottom event progress bar with kill, cap, and slow-mo markers |
| `--trail-seconds` | `45` | Fading ship wake trail duration in battle seconds (`0` disables) |
| `--hide-smoke` / `--hide-shots` | `False` | Hide smoke screens / artillery shell tracers |
| `--hide-labels` / `--hide-ribbons` | `False` | Hide ship name & HP labels / right-panel ribbons & achievements |
| `--hide-trails` / `--hide-ranges` | `False` | Hide fading ship trails / range, concealment, and RPF rings |
| `--hide-mechanics` | `False` | Hide special mechanics overlays (storms, airships, buffs, missiles, mines) |
| `--no-chat` / `--no-quick-cmd` | `False` | Disable chat log (video + report) / hide radio `[CMD]` lines in video chat only |
| `--team-tracers` | `False` | Color artillery tracers by team instead of shell type (AP/HE/SAP) |
| `--no-progress` | `False` | Disable console `tqdm` progress bar |
| `--enable-b-mechanics` | `False` | Enable optional B-tier tactical protocol extraction (RPF, legendary talents, shell details) |

### Localization, Privacy & Battle Report Options

| Option | Default | Description |
| --- | ---: | --- |
| `--lang` | omitted | UI language (`zh`/`en`/`ja`/`ko`); omitted defaults to `en` for video HUD and `zh` for battle report, explicit sets both |
| `--anon` | `False` | Anonymize player nicknames, clan tags, and account/clan IDs across video and report |
| `--anon-keep-self` | `False` | Anonymize all other players while keeping the recorder's own identity |
| `--compact-ops` | `False` | Fold low-impact AI reinforcement waves in Operations battle reports |

---

## Video Encoders & Interpolation Modes

### Video Encoders (`--codec` & `--encoder`)

With `--encoder auto`, the renderer caches the list of encoders compiled into FFmpeg (skipping uncompiled backends and skipping VAAPI on Windows), then runs an actual 1-frame encode probe across **NVIDIA NVENC → Intel Quick Sync (QSV) → Linux VAAPI → AMD AMF** before falling back cleanly to CPU.

| Codec | NVIDIA (`nvenc`) | Intel (`qsv`) | Linux (`vaapi`) | AMD (`amf`) | CPU Fallback (`cpu`) | Characteristics |
| --- | --- | --- | --- | --- | --- | --- |
| `h264` | `h264_nvenc` | `h264_qsv` | `h264_vaapi` | `h264_amf` | `libx264` | Best browser, Discord, and player compatibility (**recommended**) |
| `h265` | `hevc_nvenc` | `hevc_qsv` | `hevc_vaapi` | `hevc_amf` | `libx265` | Smaller files at comparable quality (tagged with `hvc1`) |
| `av1` | `av1_nvenc` | `av1_qsv` | `av1_vaapi` | `av1_amf` | `libsvtav1` / `libaom-av1` | Highest compression efficiency; prefers `libsvtav1` on CPU when compiled |

> [!TIP]
> **Docker / LXC / Linux NAS Hardware Encoding Notes**:
> - Explicitly passing `--encoder qsv` or `--encoder vaapi` raises an error on initialization failure; keep `--encoder auto` on Intel Linux NAS setups so QSV falls through to VAAPI before CPU.
> - Containerized VAAPI requires passing `/dev/dri/renderD128` (override via `VAAPI_DEVICE`), granting `render` group access, and installing media drivers. Set `IMAGEIO_FFMPEG_EXE=/usr/bin/ffmpeg` if bundled FFmpeg lacks VAAPI.

### Interpolation Modes (`--interpolation`)

| Mode | Behavior | Recommended Use |
| --- | --- | --- |
| `native` | Interpolates ship positions, headings, aircraft, shells, and torpedoes in world/canvas space | **Single-replay default** |
| `blend` | Blends adjacent frames via FFmpeg `framerate` | **Dual-mode default** / legacy style |
| `duplicate` | Repeats source frames to match target FPS; lowest overhead | Maximum throughput / ghost-free dual |
| `motion` | Applies FFmpeg `minterpolate` motion compensation; CPU-intensive | Experimental use only |

---

## Dual-Perspective Tournament Rendering (`--replay-red` / `RenderDual`)

When you have two `.wowsreplay` files from opposite teams in the same match (matching `game_arena_id` and client version), merge them directly via the CLI:

```bash
minimap-renderer \
  --replay "team_alpha.wowsreplay" \
  --replay-red "team_bravo.wowsreplay" \
  --green-tag "Alpha" \
  --red-tag "Bravo" \
  -o "minimap_dual.mp4"
```

You can also invoke `RenderDual` programmatically in Python (pass `logs=True` for widescreen `1920x1080` / `1920x1200` layouts, or keep `logs=False` with a minimap-only resolution such as `(1016, 1080)` or `(800, 850)`):

```python
from replay_parser import ReplayParser
from renderer.render import RenderDual

with open("team_alpha.wowsreplay", "rb") as f1, open("team_bravo.wowsreplay", "rb") as f2:
    alpha_data = ReplayParser(f1, strict=True).get_info()["hidden"]["replay_data"]
    bravo_data = ReplayParser(f2, strict=True).get_info()["hidden"]["replay_data"]

    RenderDual(
        alpha_data,
        bravo_data,
        green_tag="Alpha",
        red_tag="Bravo",
        logs=True,
        lang="en",
    ).start(
        "minimap_dual.mp4",
        fps=30,
        speed=15,
        resolution=(1920, 1080),
        interpolation="blend",
    )
```

> Note: `RenderDual` synchronizes discrete integer event timestamps across both streams and does not support `native` interpolation; the CLI defaults to `blend` (or pass `--interpolation duplicate`).

---

## Compatibility, Automated Version Updates & Issue Reporting

- **Broad Client & Mode Support**: Continuously maintained across *World of Warships* **`0.11.6` through `15.11.0`** using deduplicated `defs_store` entity definitions and S3 delta-compressed version resources, supporting Random, Ranked, Clan, Brawl, Co-op, Airship Escort, Arms Race, and PvE Operations.
- **Automated Version Adaptation Tooling**: Maintainers and contributors can adapt new game patches cleanly without modifying their WoWS installation using `tools/update_game_data.py` and `tools/protocol_health.py`:
  ```bash
  # 1. Read-only extraction into a temp dir, defs_store ingestion, S3 delta resources,
  #    4-language offline i18n catalogs, and automatic post-update verification
  python tools/update_game_data.py \
    --wows-path "D:\Games\World_of_Warships" \
    --version 15.12.0 \
    --replay replays/sample.wowsreplay

  # 2. Standalone protocol schema diff, GameParams/asset audit, and strict replay smoke tests
  python tools/protocol_health.py diff 15_11_0 15_12_0
  python tools/protocol_health.py audit --version 15_12_0
  python tools/protocol_health.py smoke --replay "replays/*.wowsreplay"
  ```
- If you encounter a crash or visual bug, please open a [Bug Report](https://github.com/In-dor/minimap_renderer/issues/new?template=bug_report.yml) including the game version, server region, Python version, OS, exact CLI command, full traceback, and a zipped `.wowsreplay` file if possible.

---

## Development & Testing

Clone the repository and install in editable mode with the `[dev]` extras from `pyproject.toml` (core package sources live under `src/`):

```bash
git clone https://github.com/In-dor/minimap_renderer.git
cd minimap_renderer
```

### Windows

```bat
py -3.10 -m venv .venv
.venv\Scripts\activate
python -m pip install --upgrade pip
pip install -e ".[dev]"
pytest tests -m "not slow" -W error::FutureWarning
```

### Linux

```bash
python3.10 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -e ".[dev]"
pytest tests -m "not slow" -W error::FutureWarning
```

Run the slow end-to-end replay regression suite with `pytest tests -m slow -v`, and lint with `ruff check src tests`. See [CONTRIBUTING.md](.github/CONTRIBUTING.md) for the full contributor guide.

---

## History & Credits

This repository is an actively maintained fork of the archived [WoWs-Builder-Team/minimap_renderer](https://github.com/WoWs-Builder-Team/minimap_renderer), extending it with ongoing game-version support, native 16:9 high-resolution temporal interpolation, new mechanics visualization, the 4-language 2.4K post-battle review infographic engine, and automated version maintenance tooling.

Special thanks to the original maintainers `notyourfather`, `Trackpad`, and all community contributors, as well as Monstrofil's [replays_unpack](https://github.com/Monstrofil/replays_unpack) for laying the foundation for World of Warships replay unpacking.

## License

Distributed under the [GNU Affero General Public License v3.0 (AGPL-3.0)](LICENSE).
