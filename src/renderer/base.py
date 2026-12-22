from abc import ABC, abstractmethod
from collections.abc import Sequence
from typing import Optional

from PIL import Image, ImageDraw
from renderer.utils import LOGGER


def load_image_fallback(
    resman,
    candidates: Sequence[str] | str,
    path: Optional[str] = None,
    **kw,
) -> Optional[Image.Image]:
    """Loads the first available image from `candidates` via `resman.load_image`.

    Caches the resolved candidate name per `(path, candidates)` and logs at most
    one warning per missing primary resource. Returns `None` if all candidates
    are missing.
    """
    if isinstance(candidates, str):
        cand_list = (candidates,) if candidates else ()
    else:
        seen: set[str] = set()
        deduped: list[str] = []
        for item in candidates:
            if item and item not in seen:
                seen.add(item)
                deduped.append(item)
        cand_list = tuple(deduped)

    if not cand_list:
        return None

    resolved_cache = getattr(resman, "_fallback_resolved_cache", None)
    warned_set = getattr(resman, "_fallback_warned_missing", None)
    if resolved_cache is None or warned_set is None:
        resolved_cache = {}
        warned_set = set()
        try:
            setattr(resman, "_fallback_resolved_cache", resolved_cache)
            setattr(resman, "_fallback_warned_missing", warned_set)
        except Exception:
            pass

    cache_key = (path, cand_list)
    if cache_key in resolved_cache:
        resolved = resolved_cache[cache_key]
        if resolved is None:
            return None
        try:
            return resman.load_image(resolved, path=path, **kw)
        except (FileNotFoundError, ModuleNotFoundError, OSError):
            resolved_cache.pop(cache_key, None)

    for idx, candidate in enumerate(cand_list):
        try:
            img = resman.load_image(candidate, path=path, **kw)
        except (FileNotFoundError, ModuleNotFoundError, OSError):
            continue

        resolved_cache[cache_key] = candidate
        if idx > 0:
            warn_key = (path, cand_list[0], candidate)
            if warn_key not in warned_set:
                warned_set.add(warn_key)
                LOGGER.warning(
                    "Missing image resource '%s' (path=%s); falling back to '%s'.",
                    cand_list[0],
                    path,
                    candidate,
                )
        return img

    resolved_cache[cache_key] = None
    warn_key = (path, cand_list)
    if warn_key not in warned_set:
        warned_set.add(warn_key)
        LOGGER.warning(
            "Image resource missing for all candidates %s (path=%s).",
            list(cand_list),
            path,
        )
    return None


class LayerBase(ABC):
    """A template for Layer classes"""

    @abstractmethod
    def __init__(self, *args, **kwargs):
        raise NotImplementedError

    def load_image_fallback(
        self,
        candidates: Sequence[str] | str,
        path: Optional[str] = None,
        **kw,
    ) -> Optional[Image.Image]:
        """Safely loads an image with ordered fallback candidates and once-only warnings."""
        resman = getattr(self, "_resman", None)
        if resman is None:
            renderer = getattr(self, "_renderer", None)
            resman = getattr(renderer, "resman", None)
        if resman is None:
            raise AttributeError(
                f"{self.__class__.__name__} has no '_resman' or '_renderer.resman'"
            )
        return load_image_fallback(resman, candidates, path=path, **kw)

    def advance_state(self, game_time: int, dt: float = 1.0) -> None:
        """Pure-state fast-forward hook called for timestamps before ``start_time``.

        Stateful layers override this to advance internal data structures
        without allocating PIL images or drawing pixels.
        """
        return None

    @abstractmethod
    def draw(self, game_time: int, arg: Image.Image | ImageDraw.ImageDraw):
        """_summary_

        Args:
            game_time (int): Used to sync events.
            arg (Union[Image.Image, ImageDraw.ImageDraw]): Depends on how the
            layer elements will be draw.
        """
        raise NotImplementedError
