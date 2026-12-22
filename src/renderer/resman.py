from __future__ import annotations

import copy
import gzip
import json
import os
import sys
from collections import OrderedDict
from collections.abc import Iterable
from importlib.resources import files
from typing import Any

from PIL import Image, ImageFont

from renderer.i18n import normalize_lang
from renderer.utils import LOGGER

_DEL_SENTINEL_KEY = "__del__"
_SET_SENTINEL_KEY = "__set__"

_LANG_FONT_MAP: dict[str, str] = {
    "zh": "warhelios_bold_zh.ttf",
    "ja": "warhelios_bold_jp.ttf",
    "ko": "warhelios_bold_ko.ttf",
    "en": "warhelios_bold.ttf",
}

_THAI_FONT_CANDIDATES: dict[str, tuple[str, ...]] = {
    "win32": (
        r"C:\Windows\Fonts\leelauib.ttf",
        r"C:\Windows\Fonts\leelawui.ttf",
        r"C:\Windows\Fonts\tahomabd.ttf",
        r"C:\Windows\Fonts\tahoma.ttf",
    ),
    "darwin": (
        "/System/Library/Fonts/Supplemental/ThonburiBold.ttf",
        "/System/Library/Fonts/Thonburi.ttc",
        "/System/Library/Fonts/Supplemental/Ayuthaya.ttf",
        "/System/Library/Fonts/Supplemental/Tahoma Bold.ttf",
    ),
    "linux": (
        "/usr/share/fonts/truetype/noto/NotoSansThai-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansThai-Regular.ttf",
        "/usr/share/fonts/opentype/noto/NotoSansThai-Bold.ttf",
        "/usr/share/fonts/truetype/tlwg/Garuda-Bold.ttf",
        "/usr/share/fonts/truetype/tlwg/Loma-Bold.ttf",
        "/usr/share/fonts/truetype/tlwg/Waree-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ),
}

_SYSTEM_THAI_FONT: str | None = None
_SYSTEM_THAI_CHECKED: bool = False


def _find_system_thai_font() -> str | None:
    """Returns a host Thai TrueType/OpenType font path if available across platforms."""
    global _SYSTEM_THAI_FONT, _SYSTEM_THAI_CHECKED
    if _SYSTEM_THAI_CHECKED:
        return _SYSTEM_THAI_FONT
    _SYSTEM_THAI_CHECKED = True

    if sys.platform == "win32":
        candidates = _THAI_FONT_CANDIDATES["win32"]
    elif sys.platform == "darwin":
        candidates = _THAI_FONT_CANDIDATES["darwin"]
    else:
        candidates = _THAI_FONT_CANDIDATES["linux"]

    for font_path in candidates:
        if os.path.isfile(font_path):
            _SYSTEM_THAI_FONT = font_path
            return font_path
    return None


def _split_subpath(path: str | None) -> tuple[str, ...]:
    if not path:
        return ()
    normalized = path.replace("\\", "/").replace("/", ".")
    return tuple(part for part in normalized.split(".") if part)


def _apply_json_patch_inplace(target: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    """Applies a recursive forward JSON delta patch onto ``target`` in place."""
    for key, val in patch.items():
        if isinstance(val, dict):
            if val.get(_DEL_SENTINEL_KEY) is True and len(val) == 1:
                target.pop(key, None)
                continue
            if _SET_SENTINEL_KEY in val and len(val) == 1:
                target[key] = copy.deepcopy(val[_SET_SENTINEL_KEY])
                continue
            existing = target.get(key)
            if isinstance(existing, dict):
                _apply_json_patch_inplace(existing, val)
            else:
                target[key] = copy.deepcopy(val)
        else:
            target[key] = copy.deepcopy(val)
    return target


def _convert_numeric_keys_recursive(obj: Any) -> Any:
    """Converts string keys made solely of ASCII digits to int recursively."""
    if isinstance(obj, dict):
        out: dict[Any, Any] = {}
        for k, v in obj.items():
            nk = int(k) if isinstance(k, str) and k.isdigit() else k
            out[nk] = _convert_numeric_keys_recursive(v)
        return out
    if isinstance(obj, list):
        return [_convert_numeric_keys_recursive(item) for item in obj]
    return obj


def _select_font_spec_for_text(text: str) -> tuple[str, bool]:
    """Selects packaged font filename (is_system=False) or system font path (is_system=True).

    Handles Hangul Syllables + Jamo (0x1100-0x11FF, 0x3130-0x318F, 0xA960-0xA97F,
    0xD7B0-0xD7FF), CJK Unified Ideographs + Ext-A (0x3400-0x4DBF), Kana without
    early-stopping so mixed-script strings are classified accurately, and
    cross-platform Thai fallback.
    """
    has_kana = False
    has_hangul = False
    has_hanzi = False
    has_cjk_ext_a = False
    has_thai = False
    has_cjk_punct_or_symbol = False

    for ch in text:
        code = ord(ch)
        if (0x3040 <= code <= 0x30FF) or (0x31F0 <= code <= 0x31FF):
            has_kana = True
        elif (
            (0xAC00 <= code <= 0xD7AF)
            or (0x1100 <= code <= 0x11FF)
            or (0x3130 <= code <= 0x318F)
            or (0xA960 <= code <= 0xA97F)
            or (0xD7B0 <= code <= 0xD7FF)
        ):
            has_hangul = True
        elif 0x3400 <= code <= 0x4DBF:
            has_hanzi = True
            has_cjk_ext_a = True
        elif (0x4E00 <= code <= 0x9FFF) or (0xF900 <= code <= 0xFAFF):
            has_hanzi = True
        elif 0x0E00 <= code <= 0x0E7F:
            has_thai = True
        elif (
            (0x2500 <= code <= 0x27BF)
            or (0x3000 <= code <= 0x33FF)
            or (0xFF00 <= code <= 0xFFEF)
        ):
            has_cjk_punct_or_symbol = True

    if has_hangul and not has_hanzi:
        return ("warhelios_bold_ko.ttf", False)
    if has_kana and not has_cjk_ext_a:
        return ("warhelios_bold_jp.ttf", False)
    if has_hanzi or has_cjk_punct_or_symbol:
        return ("warhelios_bold_zh.ttf", False)
    if has_thai:
        sys_thai = _find_system_thai_font()
        if sys_thai:
            return (sys_thai, True)
        return ("warhelios_bold.ttf", False)
    return ("warhelios_bold.ttf", False)


class ResourceManager:
    """Resource loader backed by ``importlib.resources.files()``.

    Supports S3 major-version compressed keyframes (``.json.gz``) + forward
    deltas (``.delta.json.gz``) alongside plaintext ``.json`` overrides, splits
    raw decoded RGBA images from bounded transformed-image LRU cache, and
    provides safe fallback image loading and multilingual font lookup.
    """

    DEFAULT_CACHE_MAXLEN = 1024
    DEFAULT_RAW_CACHE_MAXLEN = 512

    def __init__(
        self,
        version: str,
        *,
        cache_maxlen: int = DEFAULT_CACHE_MAXLEN,
        raw_cache_maxlen: int = DEFAULT_RAW_CACHE_MAXLEN,
    ):
        """Initializes this resource manager for a given WoWS version string."""
        self._cache: OrderedDict[Any, Image.Image] = OrderedDict()
        self._raw_cache: OrderedDict[tuple[str, str], Image.Image] = OrderedDict()
        self._json_cache: dict[tuple[str, str, bool], dict[Any, Any]] = {}
        self._font_cache: dict[tuple[str, str, int, bool], ImageFont.FreeTypeFont] = {}
        self._warned_missing: set[tuple[str, str]] = set()
        self._cache_maxlen = max(1, int(cache_maxlen))
        self._raw_cache_maxlen = max(1, int(raw_cache_maxlen))

        self._default_res = f"{__package__}.resources"
        self._resources_root = files(f"{__package__}.resources")
        self._versions_root = files(f"{__package__}.versions")
        self._versions = version
        self.render_scale = 1.0

    def set_render_scale(self, scale: float) -> None:
        if scale <= 0:
            raise ValueError("render scale must be greater than 0")
        self.render_scale = scale

    def _version_dir(self, version: str, path: str | None = None):
        parts = _split_subpath(path)
        return self._versions_root.joinpath(version, "resources", *parts)

    def _default_dir(self, path: str | None = None):
        parts = _split_subpath(path)
        return self._resources_root.joinpath(*parts) if parts else self._resources_root

    def _locate_resource(
        self,
        filename: str,
        path: str | None = None,
        *,
        ignore_versioned: bool = False,
    ):
        if not ignore_versioned:
            ver_res = self._version_dir(self._versions, path).joinpath(filename)
            if ver_res.is_file():
                LOGGER.debug("Versioned %s found.", filename)
                return ver_res
        def_res = self._default_dir(path).joinpath(filename)
        if def_res.is_file():
            return def_res
        raise FileNotFoundError(
            f"Resource not found: path={path!r}, filename={filename!r}, version={self._versions!r}"
        )

    def resource_exists(
        self,
        filename: str,
        path: str | None = None,
        *,
        ignore_versioned: bool = False,
    ) -> bool:
        """Returns True if the resource exists in versioned or default resources (O(1))."""
        if not ignore_versioned and self._version_dir(self._versions, path).joinpath(
            filename
        ).is_file():
            return True
        return self._default_dir(path).joinpath(filename).is_file()

    def _load_raw_json_for_version(
        self,
        version: str,
        filename: str,
        path: str | None,
        visited: set[str],
    ) -> dict[str, Any] | None:
        """Loads a raw (string-keyed) JSON dict for ``version`` resolving S3 deltas."""
        if version in visited:
            raise ValueError(f"Cyclic JSON delta chain detected at version {version!r}")
        visited.add(version)

        vdir = self._version_dir(version, path)

        # 1. Plaintext .json (development / local override backward compatibility)
        plain = vdir.joinpath(filename)
        if plain.is_file():
            with plain.open("r", encoding="utf-8") as fp:
                return json.load(fp)

        # 2. Compressed keyframe .json.gz
        gz_res = vdir.joinpath(f"{filename}.gz")
        if gz_res.is_file():
            with gz_res.open("rb") as raw_fp:
                with gzip.GzipFile(fileobj=raw_fp, mode="rb") as gz_fp:
                    return json.loads(gz_fp.read().decode("utf-8"))

        # 3. Forward delta .delta.json.gz
        if filename.endswith(".json"):
            delta_name = f"{filename[:-5]}.delta.json.gz"
            delta_res = vdir.joinpath(delta_name)
            if delta_res.is_file():
                with delta_res.open("rb") as raw_fp:
                    with gzip.GzipFile(fileobj=raw_fp, mode="rb") as gz_fp:
                        envelope = json.loads(gz_fp.read().decode("utf-8"))
                base_ver = envelope.get("__base__")
                patch = envelope.get("__patch__", {})
                if not base_ver:
                    raise ValueError(
                        f"Malformed delta JSON missing __base__: {version}/{delta_name}"
                    )
                base_data = self._load_raw_json_for_version(base_ver, filename, path, visited)
                if base_data is None:
                    raise FileNotFoundError(
                        f"Missing base version {base_ver!r} for delta {version}/{delta_name}"
                    )
                if isinstance(base_data, dict) and isinstance(patch, dict):
                    return _apply_json_patch_inplace(base_data, patch)
                return patch

        return None

    def load_json(
        self,
        filename: str,
        path: str | None = None,
        ignore_versioned: bool = False,
    ) -> dict:
        """Loads a JSON resource (supporting plaintext, .json.gz, and S3 .delta.json.gz)
        and converts numeric string keys to integers.
        """
        cache_key = (path or "", filename, bool(ignore_versioned))
        if (cached := self._json_cache.get(cache_key)) is not None:
            return cached

        raw_data: Any = None
        if not ignore_versioned:
            raw_data = self._load_raw_json_for_version(self._versions, filename, path, set())

        if raw_data is None:
            ddir = self._default_dir(path)
            plain = ddir.joinpath(filename)
            if plain.is_file():
                with plain.open("r", encoding="utf-8") as fp:
                    data = json.load(fp, object_hook=self.key_converter)
                self._json_cache[cache_key] = data
                return data
            gz_res = ddir.joinpath(f"{filename}.gz")
            if gz_res.is_file():
                with gz_res.open("rb") as raw_fp:
                    with gzip.GzipFile(fileobj=raw_fp, mode="rb") as gz_fp:
                        data = json.loads(
                            gz_fp.read().decode("utf-8"),
                            object_hook=self.key_converter,
                        )
                self._json_cache[cache_key] = data
                return data
            raise FileNotFoundError(
                f"JSON resource not found: path={path!r}, filename={filename!r}, "
                f"version={self._versions!r}"
            )

        data = _convert_numeric_keys_recursive(raw_data)
        self._json_cache[cache_key] = data
        return data

    def load_font(
        self, filename: str, path: str | None = None, size: int = 12
    ) -> ImageFont.FreeTypeFont:
        physical_size = max(1, round(size * self.render_scale))
        cache_key = (path or "", filename, physical_size, False)
        if (cached := self._font_cache.get(cache_key)) is not None:
            return cached

        res = self._locate_resource(filename, path)
        with res.open("rb") as fr:
            font = ImageFont.truetype(fr, size=physical_size)
        self._font_cache[cache_key] = font
        return font

    def _load_system_font(
        self, font_path: str, size: int = 12
    ) -> ImageFont.FreeTypeFont:
        physical_size = max(1, round(size * self.render_scale))
        cache_key = ("", font_path, physical_size, True)
        if (cached := self._font_cache.get(cache_key)) is not None:
            return cached
        try:
            font = ImageFont.truetype(font_path, size=physical_size)
            self._font_cache[cache_key] = font
            return font
        except OSError:
            return self.load_default_font(size=size)

    def load_default_font(self, size: int = 12) -> ImageFont.FreeTypeFont:
        """Loads the default font."""
        return self.load_font(filename="warhelios_bold.ttf", size=size)

    def load_font_for_lang(
        self, lang: str, size: int = 12
    ) -> ImageFont.FreeTypeFont:
        """Loads the packaged font matching a normalized language code (zh/en/ja/ko)."""
        norm = normalize_lang(lang)
        filename = _LANG_FONT_MAP.get(norm, "warhelios_bold.ttf")
        try:
            return self.load_font(filename=filename, size=size)
        except FileNotFoundError:
            return self.load_default_font(size=size)

    @staticmethod
    def select_font_filename_for_text(text: str) -> str:
        """Returns the selected font filename (or host path for Thai) for ``text``."""
        spec, _ = _select_font_spec_for_text(text)
        return spec

    def select_font_path_for_text(self, text: str) -> str:
        """Returns a filesystem-like path string for the font matching ``text``."""
        spec, is_system = _select_font_spec_for_text(text)
        if is_system:
            return spec
        res = self._default_dir().joinpath(spec)
        if res.is_file():
            return str(res)
        return str(self._default_dir().joinpath("warhelios_bold.ttf"))

    def load_font_with_text(self, text: str, size: int = 12) -> ImageFont.FreeTypeFont:
        """Picks and loads the font appropriate for the Unicode scripts in ``text``."""
        return self._select_font_by_text(text, size)

    def _select_font_by_text(self, text: str, size: int) -> ImageFont.FreeTypeFont:
        spec, is_system = _select_font_spec_for_text(text)
        if is_system:
            return self._load_system_font(spec, size=size)
        if spec == "warhelios_bold.ttf":
            return self.load_default_font(size=size)
        try:
            return self.load_font(filename=spec, size=size)
        except FileNotFoundError:
            return self.load_default_font(size=size)

    def _load_raw_image(self, filename: str, path: str | None) -> Image.Image:
        raw_key = (path or "", filename)
        if raw_key in self._raw_cache:
            self._raw_cache.move_to_end(raw_key)
            return self._raw_cache[raw_key]

        res = self._locate_resource(filename, path)
        with res.open("rb") as br:
            image = Image.open(br)
            image.load()
        if image.mode != "RGBA":
            image = image.convert("RGBA")

        self._raw_cache[raw_key] = image
        while len(self._raw_cache) > self._raw_cache_maxlen:
            self._raw_cache.popitem(last=False)
        return image

    def load_image(
        self,
        filename: str,
        path: str | None = None,
        nearest: bool = False,
        size: tuple[int, int] | None = None,
        rot: int | None = None,
        readonly: bool = True,
    ) -> Image.Image:
        """Loads an image with raw decode reuse and a bounded transformed-image LRU cache."""
        cache_key = (
            path or "",
            filename,
            size,
            rot,
            bool(nearest),
            self.render_scale,
        )
        if cache_key in self._cache:
            self._cache.move_to_end(cache_key)
            img = self._cache[cache_key]
            return img if readonly else img.copy()

        image = self._load_raw_image(filename, path)

        if size:
            if image.size != size:
                image = image.resize(
                    size,
                    Image.Resampling.NEAREST if nearest else Image.Resampling.LANCZOS,
                )
        elif self.render_scale != 1:
            target_size = (
                max(1, round(image.width * self.render_scale)),
                max(1, round(image.height * self.render_scale)),
            )
            if image.size != target_size:
                image = image.resize(
                    target_size,
                    Image.Resampling.NEAREST if nearest else Image.Resampling.LANCZOS,
                )

        if rot:
            image = image.rotate(rot, resample=Image.Resampling.BICUBIC, expand=True)

        self._cache[cache_key] = image
        while len(self._cache) > self._cache_maxlen:
            self._cache.popitem(last=False)
        return image if readonly else image.copy()

    def load_image_fallback(
        self,
        candidates: Iterable[str],
        path: str | None = None,
        **kw: Any,
    ) -> Image.Image | None:
        """Loads the first existing image from ``candidates``, or None if none exist."""
        cand_list = list(candidates)
        if not cand_list:
            return None
        for idx, cand in enumerate(cand_list):
            if not cand:
                continue
            try:
                img = self.load_image(cand, path=path, **kw)
                if idx > 0:
                    warn_key = (path or "", cand_list[0])
                    if warn_key not in self._warned_missing:
                        self._warned_missing.add(warn_key)
                        LOGGER.debug(
                            "Resource %s/%s missing; fell back to %s",
                            path or ".",
                            cand_list[0],
                            cand,
                        )
                return img
            except (FileNotFoundError, ModuleNotFoundError, OSError):
                continue

        warn_key = (path or "", cand_list[0])
        if warn_key not in self._warned_missing:
            self._warned_missing.add(warn_key)
            LOGGER.warning(
                "All candidate image resources missing in %s: %s",
                path or ".",
                cand_list,
            )
        return None

    @staticmethod
    def key_converter(o: dict[str, Any]) -> dict[Any, Any]:
        """Converts numeric string keys to integer."""
        temp: dict[Any, Any] = {}
        for k, v in o.items():
            if k.isdigit():
                temp[int(k)] = v
            else:
                temp[k] = v
        return temp
