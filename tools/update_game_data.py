#!/usr/bin/env python
"""Zero-pollution WoWS game data update pipeline.

Extracts game resources into a temporary directory (never writing or deleting
files inside the user's WoWS installation directory), ingests entity_defs into
the deduplicated defs_store, runs single-load GameParamsRepository generators,
generates multilingual offline i18n catalogs, writes S3 compressed keyframes or
forward deltas, and automatically runs protocol_health.py verification.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
for _p in (str(REPO_ROOT), str(SRC_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from create_data import generate_all  # noqa: E402
from renderer.resman import ResourceManager  # noqa: E402
from renderer_data.gameparams import GameParamsRepository  # noqa: E402
from renderer_data.generators.i18n_strings import (  # noqa: E402
    create_i18n_strings_data,
    normalize_locale_code,
)
from tools.protocol_health import run_audit, run_diff, run_smoke  # noqa: E402

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s"
)
LOGGER = logging.getLogger("update_game_data")

_DEL_SENTINEL = {"__del__": True}
_SET_SENTINEL_KEY = "__set__"

# Minimal unpack list: skips unused component_defs/user_data_object_defs/space_defs/silhouettes
UNPACK_INCLUDE: tuple[str, ...] = (
    "content/GameParams.data",
    "scripts/entities.xml",
    "scripts/entity_defs/*",
    "spaces/*/minimap*.png",
    "spaces/*/space.settings",
    "gui/achievements/*",
    "gui/ribbons/*",
    "gui/ship_bars/*",
    "gui/consumables/consumable_*_*.png",
    "gui/service_kit/building_icons/*",
    "gui/battle_hud/icon_frag/*",
)
UNPACK_EXCLUDE: tuple[str, ...] = (
    "gui/consumables/consumable_*_*_empty.png",
)

GUI_COPY_MAP: tuple[tuple[str, str, str], ...] = (
    ("gui/ship_bars", "ship_bars", "ship_bars"),
    ("gui/consumables", "consumables", "consumables"),
    ("gui/achievements", "achievement_icons", "achievements"),
    ("gui/ribbons", "ribbon_icons", "ribbons"),
    ("gui/battle_hud/icon_frag", "frag_icons", "frag_icons"),
    ("gui/service_kit/building_icons", "building_icons", "building_icons"),
)

DATASET_FILENAMES: tuple[str, ...] = (
    "abilities.json",
    "achievements.json",
    "buildings.json",
    "crews.json",
    "exteriors.json",
    "modernizations.json",
    "planes.json",
    "projectiles.json",
    "ships.json",
    "units.json",
)


def normalize_version(version: str) -> str:
    return version.strip().replace(".", "_")


def version_sort_key(ver: str) -> tuple[int, ...]:
    return tuple(int(p) for p in normalize_version(ver).split("_"))


def detect_latest_bin(wows_path: Path) -> str:
    bin_dir = wows_path / "bin"
    if not bin_dir.is_dir():
        raise FileNotFoundError(f"WoWS bin directory not found: {bin_dir}")
    candidates = [int(p.name) for p in bin_dir.iterdir() if p.is_dir() and p.name.isdigit()]
    if not candidates:
        raise FileNotFoundError(f"No numeric bin subdirectories found in {bin_dir}")
    return str(max(candidates))


def find_previous_version(versions_dir: Path, target_version: str) -> str | None:
    if not versions_dir.is_dir():
        return None
    target_key = version_sort_key(target_version)
    versions = [
        p.name
        for p in versions_dir.iterdir()
        if p.is_dir() and p.name[0].isdigit() and p.name != target_version
    ]
    versions.sort(key=version_sort_key)
    earlier = [v for v in versions if version_sort_key(v) < target_key]
    if earlier:
        return earlier[-1]
    return versions[-1] if versions else None


def compute_json_patch(base: dict[str, Any], target: dict[str, Any]) -> dict[str, Any]:
    """Compute minimal forward JSON delta patch compatible with resman._apply_json_patch_inplace."""
    patch: dict[str, Any] = {}
    for key in base:
        if key not in target:
            patch[key] = dict(_DEL_SENTINEL)
    for key, tval in target.items():
        if key not in base:
            if isinstance(tval, dict) and (
                (len(tval) == 1 and tval.get("__del__") is True)
                or (len(tval) == 1 and _SET_SENTINEL_KEY in tval)
            ):
                patch[key] = {_SET_SENTINEL_KEY: tval}
            else:
                patch[key] = tval
            continue
        bval = base[key]
        if bval == tval:
            continue
        if isinstance(bval, dict) and isinstance(tval, dict):
            if not tval:
                patch[key] = {_SET_SENTINEL_KEY: {}}
            else:
                sub = compute_json_patch(bval, tval)
                if sub:
                    patch[key] = sub
        else:
            if isinstance(tval, dict) and (
                (len(tval) == 1 and tval.get("__del__") is True)
                or (len(tval) == 1 and _SET_SENTINEL_KEY in tval)
            ):
                patch[key] = {_SET_SENTINEL_KEY: tval}
            else:
                patch[key] = tval
    return patch


def ingest_defs_to_store(
    scripts_dir: Path,
    version_normalized: str,
    wows_client_root: Path,
    *,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Ingest scripts/entities.xml and scripts/entity_defs/** into defs_store + manifest.json."""
    defs_store_dir = wows_client_root / "defs_store"
    ver_dir = wows_client_root / "versions" / version_normalized

    entities_xml = scripts_dir / "entities.xml"
    entity_defs_dir = scripts_dir / "entity_defs"
    if not entities_xml.is_file() or not entity_defs_dir.is_dir():
        raise FileNotFoundError(
            f"Expected scripts/entities.xml and scripts/entity_defs/ under {scripts_dir}"
        )

    files_to_ingest: list[tuple[str, Path]] = [("scripts/entities.xml", entities_xml)]
    for path in sorted(entity_defs_dir.rglob("*")):
        if path.is_file():
            rel = "scripts/" + path.relative_to(scripts_dir).as_posix()
            files_to_ingest.append((rel, path))

    manifest_files: dict[str, str] = {}
    new_blobs = 0
    if not dry_run:
        defs_store_dir.mkdir(parents=True, exist_ok=True)
        ver_dir.mkdir(parents=True, exist_ok=True)

    for rel, fpath in files_to_ingest:
        raw = fpath.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()[:16]
        blob_name = f"{digest}.xml.gz"
        manifest_files[rel] = blob_name
        blob_path = defs_store_dir / blob_name
        if not blob_path.exists():
            new_blobs += 1
            if not dry_run:
                with gzip.open(blob_path, "wb", compresslevel=9) as gf:
                    gf.write(raw)

    manifest = {
        "version": version_normalized,
        "store": "../../defs_store",
        "files": manifest_files,
    }
    if not dry_run:
        with open(ver_dir / "manifest.json", "w", encoding="utf-8") as mf:
            json.dump(manifest, mf, indent=2)
            mf.write("\n")

    LOGGER.info(
        "defs_store ingest %s: %d files (%d new blobs)%s",
        version_normalized,
        len(manifest_files),
        new_blobs,
        " [dry-run]" if dry_run else "",
    )
    return {"total_files": len(manifest_files), "new_blobs": new_blobs, "manifest": manifest}


def _load_json_as_str_keys(path: Path) -> dict[str, Any]:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def write_s3_version_resources(
    generated_dir: Path,
    version_normalized: str,
    renderer_versions_dir: Path,
    *,
    use_s3_delta: bool = True,
    dry_run: bool = False,
) -> dict[str, str]:
    """Write generated JSON datasets into src/renderer/versions/<ver>/resources/.

    Uses S3 keyframes (.json.gz) on major versions (X_0_0) or when no base exists,
    and forward deltas (.delta.json.gz) against the immediately preceding version
    when use_s3_delta=True.
    """
    target_res_dir = renderer_versions_dir / version_normalized / "resources"
    prev_ver = find_previous_version(renderer_versions_dir, version_normalized)
    v_parts = version_sort_key(version_normalized)
    is_major_keyframe = len(v_parts) >= 3 and v_parts[1] == 0 and v_parts[2] == 0

    if not dry_run:
        target_res_dir.mkdir(parents=True, exist_ok=True)

    written: dict[str, str] = {}
    resman_prev = ResourceManager(prev_ver) if (use_s3_delta and prev_ver) else None

    for fname in DATASET_FILENAMES:
        src_file = generated_dir / fname
        if not src_file.is_file():
            continue
        target_data = _load_json_as_str_keys(src_file)

        if not use_s3_delta:
            dst = target_res_dir / fname
            written[fname] = "json"
            if not dry_run:
                shutil.copy2(src_file, dst)
            continue

        # Attempt S3 delta against prev_ver unless major keyframe or prev_ver lacks this file
        base_data: dict[str, Any] | None = None
        if not is_major_keyframe and resman_prev is not None and prev_ver is not None:
            try:
                base_data = resman_prev._load_raw_json_for_version(prev_ver, fname, None, set())
            except Exception:
                base_data = None

        if isinstance(base_data, dict) and prev_ver is not None:
            patch = compute_json_patch(base_data, target_data)
            envelope = {"__base__": prev_ver, "__patch__": patch}
            out_name = f"{fname[:-5]}.delta.json.gz"
            written[out_name] = f"delta(base={prev_ver}, keys={len(patch)})"
            if not dry_run:
                raw_bytes = json.dumps(
                    envelope, ensure_ascii=False, separators=(",", ":")
                ).encode("utf-8")
                with gzip.open(target_res_dir / out_name, "wb", compresslevel=9) as gf:
                    gf.write(raw_bytes)
        else:
            out_name = f"{fname}.gz"
            written[out_name] = "keyframe"
            if not dry_run:
                raw_bytes = json.dumps(
                    target_data, ensure_ascii=False, separators=(",", ":")
                ).encode("utf-8")
                with gzip.open(target_res_dir / out_name, "wb", compresslevel=9) as gf:
                    gf.write(raw_bytes)

    LOGGER.info(
        "Renderer resources %s (%s): %d datasets%s",
        version_normalized,
        "S3" if use_s3_delta else "plain",
        len(written),
        " [dry-run]" if dry_run else "",
    )
    return written


def extract_to_tempdir(
    wows_path: Path,
    bin_num: str,
    unpacker_path: Path,
    output_dir: Path,
    *,
    dry_run: bool = False,
) -> None:
    """Invoke wowsunpack.exe directly into output_dir without touching wows_path."""
    idx_path = wows_path / "bin" / bin_num / "idx"
    pkg_path = wows_path / "res_packages"
    if not idx_path.exists():
        raise FileNotFoundError(f"WoWS idx path not found: {idx_path}")
    if not pkg_path.exists():
        raise FileNotFoundError(f"WoWS res_packages not found: {pkg_path}")
    if not unpacker_path.is_file():
        raise FileNotFoundError(f"wowsunpack.exe not found at: {unpacker_path}")

    cmd = [
        str(unpacker_path),
        "-x",
        str(idx_path),
        "-p",
        str(pkg_path),
        "-o",
        str(output_dir),
    ]
    for pattern in UNPACK_INCLUDE:
        cmd.extend(["-I", pattern])
    for pattern in UNPACK_EXCLUDE:
        cmd.extend(["-X", pattern])

    LOGGER.info("Running wowsunpack.exe (bin=%s) -> %s", bin_num, output_dir)
    if dry_run:
        LOGGER.info("[dry-run] Command: %s", " ".join(cmd))
        return
    subprocess.run(cmd, check=True)


def _copy_gui_assets(extract_root: Path, renderer_res_dir: Path, *, dry_run: bool = False) -> None:
    for src_rel, dst_rel, label in GUI_COPY_MAP:
        src = extract_root / Path(src_rel)
        dst = renderer_res_dir / Path(dst_rel)
        if not src.is_dir():
            LOGGER.warning("GUI asset directory missing: %s", src)
            continue
        count = 0
        for root, dirs, files in os.walk(src):
            dirs[:] = [d for d in dirs if d != "subribbons"]
            rel = os.path.relpath(root, src)
            target_dir = dst / rel if rel != "." else dst
            if not dry_run:
                target_dir.mkdir(parents=True, exist_ok=True)
            for fname in files:
                count += 1
                if not dry_run:
                    shutil.copy2(os.path.join(root, fname), target_dir / fname)
        LOGGER.info("Copied %d %s files%s", count, label, " [dry-run]" if dry_run else "")


def _sync_spaces(extract_root: Path, repo_root: Path, *, dry_run: bool = False) -> None:
    extract_spaces = extract_root / "spaces"
    maps_spaces = repo_root / "maps" / "spaces"
    renderer_spaces = repo_root / "src" / "renderer" / "resources" / "spaces"
    if not extract_spaces.is_dir():
        LOGGER.warning("Extracted spaces directory not found: %s", extract_spaces)
        return
    if dry_run:
        LOGGER.info(
            "[dry-run] Would sync %s -> %s and run maps/spaces.py",
            extract_spaces,
            maps_spaces,
        )
        return
    for root, _dirs, files in os.walk(extract_spaces):
        rel = os.path.relpath(root, extract_spaces)
        target_dir = maps_spaces / rel if rel != "." else maps_spaces
        target_dir.mkdir(parents=True, exist_ok=True)
        for fname in files:
            shutil.copy2(os.path.join(root, fname), target_dir / fname)

    spaces_script = repo_root / "maps" / "spaces.py"
    if spaces_script.is_file():
        subprocess.run([sys.executable, str(spaces_script)], cwd=str(repo_root), check=True)
    # Merge into renderer_spaces without deleting historical event maps removed from newer clients.
    renderer_spaces.mkdir(parents=True, exist_ok=True)
    existing_manifest_path = renderer_spaces / "manifest.json"
    merged_manifest: dict[str, Any] = {}
    if existing_manifest_path.is_file():
        with open(existing_manifest_path, encoding="utf-8") as mf:
            merged_manifest.update(json.load(mf))
    new_manifest_path = maps_spaces / "manifest.json"
    if new_manifest_path.is_file():
        with open(new_manifest_path, encoding="utf-8") as mf:
            merged_manifest.update(json.load(mf))
    for root, _dirs, files in os.walk(maps_spaces):
        rel = os.path.relpath(root, maps_spaces)
        target_dir = renderer_spaces / rel if rel != "." else renderer_spaces
        target_dir.mkdir(parents=True, exist_ok=True)
        for fname in files:
            if fname in ("manifest.json", "__init__.py"):
                continue
            shutil.copy2(os.path.join(root, fname), target_dir / fname)
    with open(existing_manifest_path, "w", encoding="utf-8", newline="\n") as mf:
        json.dump(merged_manifest, mf, indent=1)
        mf.write("\n")


_LOCALE_DIR_CANDIDATES: dict[str, tuple[str, ...]] = {
    "zh": ("zh_sg", "zh_cn", "zh"),
    "zh_sg": ("zh_sg", "zh_cn", "zh"),
    "zh_cn": ("zh_cn", "zh_sg", "zh"),
    "ja": ("ja", "jp"),
    "jp": ("ja", "jp"),
    "ko": ("ko", "kr"),
    "kr": ("ko", "kr"),
    "en": ("en", "en_us", "en_gb"),
}


def _locate_locale_mo(
    wows_path: Path | None, bin_num: str | None, locale: str, fallback_mo: Path | None
) -> Path | None:
    if wows_path is not None and bin_num is not None:
        key = locale.strip().lower().replace("-", "_")
        candidates = _LOCALE_DIR_CANDIDATES.get(key, (locale,))
        for cand in candidates:
            direct = (
                wows_path
                / "bin"
                / bin_num
                / "res"
                / "texts"
                / cand
                / "LC_MESSAGES"
                / "global.mo"
            )
            if direct.is_file():
                return direct
    if fallback_mo is not None and fallback_mo.is_file() and normalize_locale_code(locale) == "en":
        return fallback_mo
    return None


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Automated zero-pollution WoWS resource & protocol updater"
    )
    parser.add_argument(
        "--wows-path",
        default=None,
        help="World of Warships installation root directory (read-only)",
    )
    parser.add_argument(
        "--version",
        required=True,
        help="Target WoWS version (e.g. 15.12.0 or 15_12_0)",
    )
    parser.add_argument(
        "--bin",
        default="auto",
        help="WoWS bin build number or 'auto' (default: auto)",
    )
    parser.add_argument(
        "--locales",
        default="en,zh_sg,ja,ko",
        help="Comma-separated locales for offline i18n catalogs (default: en,zh_sg,ja,ko)",
    )
    parser.add_argument(
        "--replay",
        action="append",
        default=[],
        help="Optional sample replay(s) for automatic post-update smoke test",
    )
    parser.add_argument(
        "--skip-extract",
        action="store_true",
        help="Skip wowsunpack.exe extraction; reuse local resources/GameParams.data",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview all update steps without writing files",
    )
    parser.add_argument(
        "--s3-delta",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Write renderer version resources as S3 .delta.json.gz/.json.gz (default: True)",
    )
    parser.add_argument(
        "--repo-root",
        default=str(REPO_ROOT),
        help="Repository root override (primarily for tests)",
    )
    return parser


def run_update(args: argparse.Namespace) -> int:
    repo_root = Path(args.repo_root).resolve()
    version_norm = normalize_version(args.version)
    wows_path = Path(args.wows_path).resolve() if args.wows_path else None
    locales = [loc.strip() for loc in args.locales.split(",") if loc.strip()]

    if not args.skip_extract and wows_path is None:
        raise ValueError("--wows-path is required unless --skip-extract is passed")
    if wows_path is not None and not wows_path.is_dir():
        raise FileNotFoundError(f"WoWS directory does not exist: {wows_path}")

    bin_num: str | None = None
    if wows_path is not None:
        bin_num = detect_latest_bin(wows_path) if args.bin == "auto" else str(args.bin)
        LOGGER.info("Resolved WoWS bin=%s under %s (read-only)", bin_num, wows_path)

    wows_client_root = repo_root / "src" / "replay_unpack" / "clients" / "wows"
    renderer_res_dir = repo_root / "src" / "renderer" / "resources"
    renderer_versions_dir = repo_root / "src" / "renderer" / "versions"
    prev_defs_ver = find_previous_version(wows_client_root / "versions", version_norm)

    with tempfile.TemporaryDirectory(prefix=f"wows_update_{version_norm}_") as tmp:
        tmp_root = Path(tmp)
        extract_dir = tmp_root / "extract"
        generated_dir = tmp_root / "generated"

        if not args.skip_extract and wows_path is not None and bin_num is not None:
            extract_dir.mkdir(parents=True, exist_ok=True)
            extract_to_tempdir(
                wows_path=wows_path,
                bin_num=bin_num,
                unpacker_path=repo_root / "wowsunpack.exe",
                output_dir=extract_dir,
                dry_run=args.dry_run,
            )

            # Copy extracted GameParams.data & English global.mo to local resources/
            gp_extracted = extract_dir / "content" / "GameParams.data"
            local_res = repo_root / "resources"
            if gp_extracted.is_file() and not args.dry_run:
                local_res.mkdir(parents=True, exist_ok=True)
                shutil.copy2(gp_extracted, local_res / "GameParams.data")
            en_mo = _locate_locale_mo(wows_path, bin_num, "en", None)
            if en_mo is not None and not args.dry_run:
                local_res.mkdir(parents=True, exist_ok=True)
                shutil.copy2(en_mo, local_res / "global.mo")

            # GUI icons & spaces
            if not args.dry_run:
                _copy_gui_assets(extract_dir, renderer_res_dir, dry_run=args.dry_run)
                _sync_spaces(extract_dir, repo_root, dry_run=args.dry_run)
            else:
                LOGGER.info("[dry-run] Would copy GUI assets and sync spaces")

            # Ingest entities.xml + entity_defs/ into defs_store
            scripts_dir = extract_dir / "scripts"
            if scripts_dir.is_dir():
                ingest_defs_to_store(
                    scripts_dir,
                    version_norm,
                    wows_client_root,
                    dry_run=args.dry_run,
                )
            elif args.dry_run:
                LOGGER.info("[dry-run] Would ingest scripts/entity_defs into defs_store")

        # Run single-load GameParamsRepository generators
        gp_path = repo_root / "resources" / "GameParams.data"
        mo_en_path = _locate_locale_mo(
            wows_path, bin_num, "en", repo_root / "resources" / "global.mo"
        )
        if gp_path.is_file():
            if args.dry_run:
                LOGGER.info(
                    "[dry-run] Would run generate_all(gp=%s, mo=%s) and write %s resources for %s",
                    gp_path,
                    mo_en_path,
                    "S3" if args.s3_delta else "plain",
                    version_norm,
                )
            else:
                generate_all(gp_path=gp_path, output_dir=generated_dir, mo_path=mo_en_path)
                write_s3_version_resources(
                    generated_dir=generated_dir,
                    version_normalized=version_norm,
                    renderer_versions_dir=renderer_versions_dir,
                    use_s3_delta=args.s3_delta,
                    dry_run=args.dry_run,
                )

                # Generate multilingual offline i18n catalogs
                repo = GameParamsRepository.from_path(gp_path)
                i18n_out = renderer_res_dir / "i18n"
                for loc in locales:
                    mo_loc = _locate_locale_mo(
                        wows_path, bin_num, loc, repo_root / "resources" / "global.mo"
                    )
                    if mo_loc is None:
                        LOGGER.warning("Locale %s global.mo not found; skipping i18n catalog", loc)
                        continue
                    create_i18n_strings_data(
                        mo_path=mo_loc,
                        lang=loc,
                        repo=repo,
                        output_dir=i18n_out,
                        write_ships=False,
                    )
        else:
            LOGGER.warning("GameParams.data not found at %s; skipped dataset generation", gp_path)

    # Automatic post-update protocol_health verification
    exit_code = 0
    if not args.dry_run:
        manifest_file = wows_client_root / "versions" / version_norm / "manifest.json"
        if prev_defs_ver and manifest_file.is_file():
            diff_rep = run_diff(prev_defs_ver, version_norm)
            LOGGER.info(
                "Health diff %s -> %s: %s",
                prev_defs_ver,
                version_norm,
                diff_rep.to_dict()["counts"],
            )
            if diff_rep.has_critical_or_error:
                exit_code = 1

        audit_rep = run_audit(
            gameparams_path=gp_path if gp_path.is_file() else None,
            resources_dir=renderer_res_dir,
            version=version_norm if (renderer_versions_dir / version_norm).is_dir() else "15_11_0",
        )
        LOGGER.info("Health audit: %s", audit_rep.to_dict()["counts"])
        if audit_rep.has_critical_or_error:
            exit_code = 1

        if args.replay:
            smoke_rep = run_smoke(args.replay)
            LOGGER.info("Health smoke: %s", smoke_rep.to_dict()["counts"])
            if smoke_rep.has_critical_or_error:
                exit_code = 1
    else:
        LOGGER.info(
            "[dry-run] Would run protocol_health (diff, audit%s)",
            ", smoke" if args.replay else "",
        )

    return exit_code


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    return run_update(args)


if __name__ == "__main__":
    raise SystemExit(main())
