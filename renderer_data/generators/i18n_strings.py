from __future__ import annotations

import json
import os
import re
import struct
from pathlib import Path
from typing import Any

from renderer_data.gameparams import GameParamsRepository
from renderer_data.utils import LOGGER


def load_mo_catalog(mo_path: str | os.PathLike[str]) -> dict[str, str]:
    """Fast stdlib GNU .mo binary parser (UTF-8, ~30ms for 57k entries)."""
    data = Path(mo_path).read_bytes()
    if len(data) < 20:
        return {}
    (magic,) = struct.unpack_from("<I", data, 0)
    if magic == 0x950412DE:
        endian = "<"
    elif magic == 0xDE120495:
        endian = ">"
    else:
        import polib

        return {e.msgid: e.msgstr for e in polib.mofile(str(mo_path)) if e.msgid}

    _rev, count, orig_off, trans_off = struct.unpack_from(f"{endian}IIII", data, 4)
    orig_table = struct.unpack_from(f"{endian}{count * 2}I", data, orig_off)
    trans_table = struct.unpack_from(f"{endian}{count * 2}I", data, trans_off)

    catalog: dict[str, str] = {}
    for i in range(0, count * 2, 2):
        olen, ooff = orig_table[i], orig_table[i + 1]
        if olen == 0:
            continue
        tlen, toff = trans_table[i], trans_table[i + 1]
        msgid = data[ooff:ooff + olen].decode("utf-8", errors="replace")
        msgstr = data[toff:toff + tlen].decode("utf-8", errors="replace")
        if "\x00" in msgid:
            msgid = msgid.split("\x00", 1)[0]
            msgstr = msgstr.split("\x00", 1)[0]
        catalog[msgid] = msgstr
    return catalog


_LOCALE_TO_LANG: dict[str, str] = {
    "zh": "zh",
    "zh_cn": "zh",
    "zh-cn": "zh",
    "zh_sg": "zh",
    "zh_tw": "zh",
    "en": "en",
    "en_us": "en",
    "en_gb": "en",
    "ja": "ja",
    "jp": "ja",
    "ko": "ko",
    "kr": "ko",
}

_SKIP_SUFFIXES = (
    "_DESC",
    "_DESCR",
    "_DESCRIPTION",
    "_CONDITION",
    "_HINT",
    "_SHORT",
    "_TIP",
    "_TITLE",
)

_SKIP_ACH_PREFIXES = (
    "DESCRIPTION_",
    "DESCR_",
    "DESC_",
    "CONDITION_",
    "RESTRICTIONS_",
    "SUBGROUP_",
    "TYPE_",
    "GROUP_",
    "TIP_",
    "HINT_",
)

_SKIP_ACH_EXACT = frozenset(
    {
        "DATE_COLON",
        "GIVEN_ONCE",
        "LAST_TIME",
        "MULTIPLE",
        "MULTIPLE_PER_BATTLE",
        "OUT_OF_DATE",
        "SINGLE_PER_BATTLE",
        "TOTAL_COUNT",
    }
)

_SHIP_INDEX_RE = re.compile(r"^IDS_(P[A-Z]{2,3}\d{3})$")


def normalize_locale_code(locale: str) -> str:
    cleaned = locale.strip().lower().replace("-", "_")
    if cleaned in _LOCALE_TO_LANG:
        return _LOCALE_TO_LANG[cleaned]
    prefix = cleaned.split("_", 1)[0]
    return _LOCALE_TO_LANG.get(prefix, prefix)


def _should_skip_suffix(key: str) -> bool:
    upper = key.upper()
    return any(upper.endswith(sfx) for sfx in _SKIP_SUFFIXES)


def _should_skip_achievement_code(code: str) -> bool:
    upper = code.upper()
    if upper in _SKIP_ACH_EXACT:
        return True
    if any(upper.startswith(pfx) for pfx in _SKIP_ACH_PREFIXES):
        return True
    return _should_skip_suffix(upper)


def create_i18n_strings_data(
    mo_path: str | os.PathLike[str],
    lang: str,
    repo: GameParamsRepository | None = None,
    output_dir: str | os.PathLike[str] | None = None,
    *,
    write_ships: bool = True,
) -> tuple[dict[str, dict[str, str]], dict[str, str]]:
    """Extract compact offline game_{lang}.json (and optional ships_{lang}.json) from global.mo."""
    norm_lang = normalize_locale_code(lang)
    LOGGER.info("Creating i18n strings data for lang=%s from %s...", norm_lang, mo_path)

    out_dir = Path(output_dir) if output_dir is not None else Path.cwd() / "generated"
    out_dir.mkdir(parents=True, exist_ok=True)

    catalog = load_mo_catalog(mo_path)

    known_ship_indices: set[str] | None = None
    if repo is not None:
        known_ship_indices = {
            str(s.index)
            for s in repo.get_by_type("Ship")
            if getattr(s, "index", None)
        }

    maps: dict[str, str] = {}
    scenarios: dict[str, str] = {}
    achievements: dict[str, str] = {}
    tasks: dict[str, str] = {}
    ships: dict[str, str] = {}

    for msgid, raw_msgstr in catalog.items():
        if not msgid or not raw_msgstr:
            continue
        msgstr = raw_msgstr.strip()
        if not msgstr:
            continue

        if msgid.startswith("IDS_SPACES/"):
            code = msgid[len("IDS_SPACES/"):]
            if code and not _should_skip_suffix(code):
                maps[code] = msgstr
        elif msgid.startswith("IDS_SCENARIO_"):
            code = msgid[len("IDS_SCENARIO_"):]
            if code and not _should_skip_suffix(code):
                scenarios[code] = msgstr
        elif msgid.startswith("IDS_ACHIEVEMENT_"):
            code = msgid[len("IDS_ACHIEVEMENT_"):]
            if code and not _should_skip_achievement_code(code):
                achievements[code] = msgstr
        elif msgid.startswith("IDS_BATTLE_TASK_TEXT_"):
            short_id = msgid[len("IDS_BATTLE_TASK_TEXT_"):]
            if short_id and not _should_skip_suffix(short_id):
                tasks[short_id] = msgstr
        elif msgid.startswith("IDS_"):
            bare = msgid[4:]
            if known_ship_indices is not None:
                if bare in known_ship_indices:
                    ships[bare] = msgstr
            else:
                m = _SHIP_INDEX_RE.match(msgid)
                if m:
                    ships[m.group(1)] = msgstr

    game_catalog: dict[str, Any] = {
        "maps": dict(sorted(maps.items())),
        "scenarios": dict(sorted(scenarios.items())),
        "achievements": dict(sorted(achievements.items())),
        "tasks": dict(sorted(tasks.items())),
    }
    ships = dict(sorted(ships.items()))

    with open(out_dir / f"game_{norm_lang}.json", "w", encoding="utf-8") as f:
        json.dump(game_catalog, f, ensure_ascii=False, separators=(",", ":"))
    if write_ships:
        with open(out_dir / f"ships_{norm_lang}.json", "w", encoding="utf-8") as f:
            json.dump(ships, f, ensure_ascii=False, separators=(",", ":"))

    return game_catalog, ships
