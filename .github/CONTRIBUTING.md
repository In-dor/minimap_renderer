# Contributing to Minimap Renderer

Thank you for your interest in contributing to **Minimap Renderer** ([In-dor/minimap_renderer](https://github.com/In-dor/minimap_renderer))!
Before opening an issue or pull request, please review our [Code of Conduct](CODE_OF_CONDUCT.md).

## Local Development Setup

Minimap Renderer targets **Python 3.10–3.13** on Windows and Linux. Core package sources live under `src/`.

### Windows

```bat
git clone https://github.com/In-dor/minimap_renderer.git
cd minimap_renderer
py -3.10 -m venv .venv
.venv\Scripts\activate
python -m pip install --upgrade pip
pip install -e ".[dev]"
```

### Linux

```bash
git clone https://github.com/In-dor/minimap_renderer.git
cd minimap_renderer
python3.10 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -e ".[dev]"
```

If you also run offline game-data code generators that read `.mo` files via `polib`, install the optional `codegen` extra as well:

```bash
pip install -e ".[dev,codegen]"
```

## Running Tests (Layered Pytest Suite)

Tests are organized with pytest markers defined in `pyproject.toml`:

- **Fast unit & regression tests (default for PR checks)**:
  ```bash
  pytest tests -m "not slow" -W error::FutureWarning
  ```
- **Slow full-replay E2E regression tests**:
  ```bash
  pytest tests -m slow -v
  ```
- **Complete test suite**:
  ```bash
  pytest tests
  ```

Always use `tmp_path` for generated videos, PNGs, or JSON files in tests so the repository working tree remains clean.

## Code Style & Linting

This project uses **Ruff** (configured in `pyproject.toml`, line length `100`, target Python `3.10`, LF line endings via `.gitattributes`):

```bash
ruff check src tests
ruff format --check src tests
```

Please keep pull requests focused, avoid committing binary caches or temporary outputs, and update both `README.md` and `README_EN.md` when changing user-facing CLI options or capabilities.

## Adapting a New World of Warships Client Version

The repository includes an automated, zero-pollution update pipeline (`tools/update_game_data.py`) and protocol health verifier (`tools/protocol_health.py`). The WoWS installation directory is accessed **read-only**; all extraction happens inside a temporary directory.

### 1. Extract & Generate Version Data

Run a dry run first to inspect the steps, then execute the update against your local WoWS install:

```bash
# Preview steps without modifying the repository
python tools/update_game_data.py --wows-path "D:\Games\World_of_Warships" --version 15.12.0 --dry-run

# Perform extraction, defs_store ingestion, GameParams generation, S3 delta compression,
# four-language offline i18n catalog updates, and automatic health checks
python tools/update_game_data.py \
  --wows-path "D:\Games\World_of_Warships" \
  --version 15.12.0 \
  --locales en,zh_cn,ja,ko \
  --replay replays/1512_sample.wowsreplay
```

If `resources/GameParams.data` is already up to date locally, pass `--skip-extract` to regenerate JSON datasets and S3 deltas without re-running `wowsunpack.exe`.

### 2. Verify Protocol & Asset Health

`tools/update_game_data.py` automatically runs `tools/protocol_health.py`, and you can also invoke any check directly:

```bash
# 1. Compare entity_defs schemas between consecutive versions (flags CRITICAL signature changes)
python tools/protocol_health.py diff 15_11_0 15_12_0

# 2. Audit GameParams consumable mappings, icons, crews, and spaces manifest
python tools/protocol_health.py audit --version 15_12_0

# 3. Strict replay parse, protocol drift, and ShipBuilder URL smoke test
python tools/protocol_health.py smoke --replay "replays/*.wowsreplay"

# Or run all checks in one command
python tools/protocol_health.py all --old-ver 15_11_0 --new-ver 15_12_0 --version 15_12_0 --replay replays/1512_sample.wowsreplay
```

If `diff` reports breaking method/property changes in `Vehicle`, `Avatar`, or `BattleLogic`, update `src/replay_unpack/clients/wows/protocol_profiles.py` and `battle_controller.py`, then re-run `protocol_health.py` and `pytest tests -m "not slow" -W error::FutureWarning`.

## Pull Request Checklist

1. Code passes `pytest tests -m "not slow" -W error::FutureWarning` and `ruff check src tests`.
2. New features and bug fixes include unit tests under `tests/`.
3. User-facing CLI or behavior changes are documented in both `README.md` and `README_EN.md`.
4. Only intended source/test/doc files are committed (no unpacked `resources/`, `generated/`, `.mp4`, or `.dat` artifacts).
