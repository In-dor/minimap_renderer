"""Offline multilingual i18n engine shared by the video HUD and battle report.

Loads packaged JSON catalogs from ``renderer.resources.i18n`` using
:func:`importlib.resources.files` with zero external ``global.mo`` dependency.
Optional generated catalogs (``game_{lang}.json`` and ``ships_{lang}.json``)
are picked up automatically when present and gracefully fall back to the
built-in ``ui_{lang}.json`` and ``en`` catalogs.
"""

from __future__ import annotations

import json
from functools import lru_cache
from importlib.resources import files
from typing import Any

SUPPORTED_LANGS: tuple[str, ...] = ("zh", "en", "ja", "ko")
DEFAULT_LANG: str = "zh"

_LANG_ALIASES: dict[str, str] = {
    "zh": "zh",
    "zh-cn": "zh",
    "zh_cn": "zh",
    "zh-hans": "zh",
    "zh_hans": "zh",
    "cn": "zh",
    "en": "en",
    "en-us": "en",
    "en_us": "en",
    "en-gb": "en",
    "en_gb": "en",
    "ja": "ja",
    "jp": "ja",
    "ja-jp": "ja",
    "ja_jp": "ja",
    "ko": "ko",
    "kr": "ko",
    "ko-kr": "ko",
    "ko_kr": "ko",
}


def normalize_lang(lang: str | None, default: str = DEFAULT_LANG) -> str:
    """Normalizes a user-provided language code to one of SUPPORTED_LANGS."""
    if not lang:
        return default if default in SUPPORTED_LANGS else DEFAULT_LANG
    cleaned = str(lang).strip().lower()
    if cleaned in _LANG_ALIASES:
        return _LANG_ALIASES[cleaned]
    prefix = cleaned.split("-", 1)[0].split("_", 1)[0]
    if prefix in _LANG_ALIASES:
        return _LANG_ALIASES[prefix]
    return default if default in SUPPORTED_LANGS else DEFAULT_LANG


@lru_cache(maxsize=32)
def _load_json_catalog(filename: str) -> dict[str, Any]:
    try:
        res = files("renderer.resources.i18n").joinpath(filename)
        if not res.is_file():
            return {}
        with res.open("r", encoding="utf-8") as fp:
            data = json.load(fp)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def load_ui_catalog(lang: str | None = None) -> dict[str, str]:
    """Loads the static UI string dictionary for the normalized language."""
    norm = normalize_lang(lang)
    raw = _load_json_catalog(f"ui_{norm}.json")
    return {str(k): str(v) for k, v in raw.items()}


def load_game_catalog(lang: str | None = None) -> dict[str, dict[str, str]]:
    """Loads optional offline game entities catalog (maps/scenarios/achievements/tasks)."""
    norm = normalize_lang(lang)
    raw = _load_json_catalog(f"game_{norm}.json")
    out: dict[str, dict[str, str]] = {}
    for section in ("maps", "scenarios", "achievements", "tasks"):
        sec_val = raw.get(section)
        if isinstance(sec_val, dict):
            out[section] = {str(k): str(v) for k, v in sec_val.items()}
    return out


def load_ships_catalog(lang: str | None = None) -> dict[str, str]:
    """Loads optional offline localized ship names catalog (ship index -> name)."""
    norm = normalize_lang(lang)
    raw = _load_json_catalog(f"ships_{norm}.json")
    return {str(k): str(v) for k, v in raw.items()}


def t(
    key: str,
    lang: str = DEFAULT_LANG,
    default: str | None = None,
    **kwargs: Any,
) -> str:
    """Translates a UI catalog key with fallback to English and optional format interpolation."""
    norm = normalize_lang(lang)
    val = load_ui_catalog(norm).get(key)
    if val is None and norm != "en":
        val = load_ui_catalog("en").get(key)
    if val is None:
        val = default if default is not None else key
    if kwargs:
        try:
            return val.format(**kwargs)
        except (KeyError, ValueError, IndexError):
            return val
    return val


def map_name(map_code: str, lang: str = DEFAULT_LANG) -> str:
    """Returns localized map name for a WoWS space/map code."""
    if not map_code:
        return t("common.unknown", lang)
    norm = normalize_lang(lang)

    # 1. Generated game catalog for target language
    game_maps = load_game_catalog(norm).get("maps", {})
    for cand in (map_code, map_code.upper(), f"IDS_SPACES/{map_code.upper()}"):
        if cand in game_maps:
            return game_maps[cand]

    # 2. Built-in curated truth table in ui_{lang}.json
    ui_key = f"map.{map_code}"
    val = load_ui_catalog(norm).get(ui_key)
    if val is not None:
        return val

    # 3. English fallback (generated game_en -> ui_en)
    if norm != "en":
        en_game_maps = load_game_catalog("en").get("maps", {})
        for cand in (map_code, map_code.upper(), f"IDS_SPACES/{map_code.upper()}"):
            if cand in en_game_maps:
                return en_game_maps[cand]
        en_val = load_ui_catalog("en").get(ui_key)
        if en_val is not None:
            return en_val

    return map_code.replace("_", " ")


def scenario_name(scenario_code: str, lang: str = DEFAULT_LANG) -> str:
    """Returns localized battle scenario name."""
    norm = normalize_lang(lang)
    if not scenario_code:
        return t("scenario.standard", norm)

    low = scenario_code.lower()

    # 1. Built-in curated ui_{lang}.json scenario entries (preserves specific labels e.g. 3 Caps)
    ui_cat = load_ui_catalog(norm)
    for cand in (f"scenario.{scenario_code}", f"scenario.{low}"):
        if cand in ui_cat:
            return ui_cat[cand]

    # 2. Generated game catalog for target language
    game_scenarios = load_game_catalog(norm).get("scenarios", {})
    for cand in (
        scenario_code,
        low,
        scenario_code.upper(),
        f"IDS_SCENARIO_{scenario_code.upper()}",
    ):
        if cand in game_scenarios:
            return game_scenarios[cand]

    # 3. English exact lookup before generic heuristics (for known operation/event scenarios)
    if norm != "en":
        en_ui = load_ui_catalog("en")
        for cand in (f"scenario.{scenario_code}", f"scenario.{low}"):
            if cand in en_ui:
                return en_ui[cand]
        en_scenarios = load_game_catalog("en").get("scenarios", {})
        for cand in (
            scenario_code,
            low,
            scenario_code.upper(),
            f"IDS_SCENARIO_{scenario_code.upper()}",
        ):
            if cand in en_scenarios:
                return en_scenarios[cand]

    # 4. Keyword heuristics for versioned/unseen scenario variants
    if "ww2_operation" in low or low.startswith("pcvo") or "_op_" in low:
        return t("scenario.operation_generic", norm)
    if "domination" in low:
        return t("scenario.domination", norm)
    if "armsrace" in low:
        return t("scenario.armsrace", norm)
    if "convoy" in low:
        return t("hud.cap_convoy", norm)
    if "epicenter" in low:
        return t("scenario.epicenter", norm)
    if "airship" in low:
        return t("scenario.airship", norm)

    return scenario_code


# Common English display-name aliases mapped to canonical WoWS IDS_ACHIEVEMENT_* codes.
_ACHIEVEMENT_ALIASES: dict[str, str] = {
    "WITHERER": "WITHERING",
    "DEVASTATING_STRIKE": "INSTANT_KILL",
    "CLOSE_QUARTERS": "ATBA_CALIBER",
    "CLOSE_QUARTERS_EXPERT": "ATBA_CALIBER",
    "DETONATION": "DETONATED",
    "IT_IS_JUST_A_FLESH_WOUND": "RETRIBUTION",
    "HIGH_CALIBER": "MAIN_CALIBER",
    "KRAKEN": "WARRIOR",
    "CONFEDERATE": "SUPPORT",
    "DIE_HARD": "HEADBUTT",
    "SOLO_WARRIOR": "ONE_SOLDIER_IN_THE_FIELD",
}


def achievement_name(ach_code: str, lang: str = DEFAULT_LANG) -> str:
    """Returns localized achievement / medal title (official game catalog prioritized)."""
    if not ach_code:
        return ""
    norm = normalize_lang(lang)
    code_up = ach_code.upper()
    if code_up.startswith("IDS_ACHIEVEMENT_"):
        code_up = code_up[len("IDS_ACHIEVEMENT_"):]
    canonical = _ACHIEVEMENT_ALIASES.get(code_up, code_up)

    # 1. Official generated game catalog for target language
    game_achs = load_game_catalog(norm).get("achievements", {})
    for cand in (
        code_up,
        canonical,
        ach_code,
        f"IDS_ACHIEVEMENT_{code_up}",
        f"IDS_ACHIEVEMENT_{canonical}",
    ):
        if cand in game_achs:
            return game_achs[cand]

    # 2. Built-in ui_{lang}.json fallback
    ui_cat = load_ui_catalog(norm)
    for ui_key in (f"achievement.{code_up}", f"achievement.{canonical}"):
        val = ui_cat.get(ui_key)
        if val is not None:
            return val

    # 3. English fallback (official game_en -> ui_en)
    if norm != "en":
        en_achs = load_game_catalog("en").get("achievements", {})
        for cand in (
            code_up,
            canonical,
            ach_code,
            f"IDS_ACHIEVEMENT_{code_up}",
            f"IDS_ACHIEVEMENT_{canonical}",
        ):
            if cand in en_achs:
                return en_achs[cand]
        en_ui = load_ui_catalog("en")
        for ui_key in (f"achievement.{code_up}", f"achievement.{canonical}"):
            en_val = en_ui.get(ui_key)
            if en_val is not None:
                return en_val

    return code_up.replace("_", " ").title()


def task_name(
    task_id: str | int,
    lang: str = DEFAULT_LANG,
    fallback: str | None = None,
) -> str:
    """Returns localized Operation battle task description for a task ID or IDS key."""
    raw_id = str(task_id).strip()
    if not raw_id:
        return fallback if fallback is not None else ""
    norm = normalize_lang(lang)
    ids_key = (
        raw_id
        if raw_id.startswith("IDS_BATTLE_TASK_TEXT_")
        else f"IDS_BATTLE_TASK_TEXT_{raw_id}"
    )
    short_id = (
        raw_id[len("IDS_BATTLE_TASK_TEXT_"):]
        if raw_id.startswith("IDS_BATTLE_TASK_TEXT_")
        else raw_id
    )

    game_tasks = load_game_catalog(norm).get("tasks", {})
    for cand in (ids_key, short_id, raw_id):
        if cand in game_tasks:
            return game_tasks[cand]

    if norm != "en":
        en_tasks = load_game_catalog("en").get("tasks", {})
        for cand in (ids_key, short_id, raw_id):
            if cand in en_tasks:
                return en_tasks[cand]

    return fallback if fallback is not None else raw_id


def ship_name(
    ship_index: str,
    lang: str = DEFAULT_LANG,
    fallback: str | None = None,
) -> str:
    """Returns localized ship name for a WoWS ship index (e.g. ``PJSB018``)."""
    raw_idx = str(ship_index or "").strip()
    if not raw_idx:
        return fallback if fallback is not None else ""
    norm = normalize_lang(lang)
    ids_key = raw_idx if raw_idx.startswith("IDS_") else f"IDS_{raw_idx}"
    bare_idx = raw_idx[4:] if raw_idx.startswith("IDS_") else raw_idx

    ships_cat = load_ships_catalog(norm)
    for cand in (bare_idx, ids_key, raw_idx):
        if cand in ships_cat:
            return ships_cat[cand]

    if norm != "en":
        en_ships = load_ships_catalog("en")
        for cand in (bare_idx, ids_key, raw_idx):
            if cand in en_ships:
                return en_ships[cand]

    return fallback if fallback is not None else raw_idx


def clear_i18n_caches() -> None:
    """Clears cached JSON catalogs (primarily for tests)."""
    _load_json_catalog.cache_clear()


__all__ = [
    "DEFAULT_LANG",
    "SUPPORTED_LANGS",
    "achievement_name",
    "clear_i18n_caches",
    "load_game_catalog",
    "load_ships_catalog",
    "load_ui_catalog",
    "map_name",
    "normalize_lang",
    "scenario_name",
    "ship_name",
    "t",
    "task_name",
]
