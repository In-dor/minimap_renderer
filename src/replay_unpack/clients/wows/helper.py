import os
from functools import lru_cache

from replay_unpack.core.entity import SubscriptionRegistry
from replay_unpack.core.entity_def.definitions import Definitions

from .battle_controller import BattleController

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
VERSIONS_DIR = os.path.join(BASE_DIR, "versions")


def _normalize_version(version: str) -> str:
    return str(version).strip().replace(".", "_")


def _version_dir(version: str) -> str:
    return os.path.join(VERSIONS_DIR, _normalize_version(version))


def is_version_supported(version: str) -> bool:
    vdir = _version_dir(version)
    return os.path.isdir(vdir) and (
        os.path.exists(os.path.join(vdir, "manifest.json"))
        or os.path.exists(os.path.join(vdir, "scripts", "entities.xml"))
    )


@lru_cache(maxsize=64)
def get_definitions(version: str) -> Definitions:
    norm = _normalize_version(version)
    vdir = os.path.join(VERSIONS_DIR, norm)
    if not is_version_supported(norm):
        raise RuntimeError(f"version {version} is not supported currently")
    return Definitions(vdir)


def get_controller(
    version: str,
    subscriptions: SubscriptionRegistry | None = None,
) -> BattleController:
    """Get unified BattleController configured for the given WoWS client version."""
    norm = _normalize_version(version)
    if not is_version_supported(norm):
        raise RuntimeError(f"version {version} is not supported currently")
    return BattleController(version=norm, subscriptions=subscriptions)
