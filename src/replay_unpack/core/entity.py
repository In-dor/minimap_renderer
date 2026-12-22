import logging
from collections.abc import Callable
from enum import Enum
from io import BytesIO
from typing import Any

from replay_unpack.core.entity_def import EntityDef

_LOGGER = logging.getLogger(__name__)

# Scalar properties read directly from entity.properties["client"] without
# subscribing to property-change callbacks; never skip decoding these.
_PRESERVED_ENTITY_PROPS = frozenset(
    {
        ("InteractiveZone", "teamId"),
        ("InteractiveZone", "radius"),
        ("Building", "paramsId"),
        ("Building", "teamId"),
        ("SmokeScreen", "radius"),
    }
)


class SubscriptionRegistry:
    """Instance-scoped entity method, property, and nested-property callbacks."""

    def __init__(self):
        self.methods: dict[str, list[Callable]] = {}
        self.properties: dict[str, list[Callable]] = {}
        self.nested_properties: dict[str, list[Callable]] = {}
        self._nested_by_entity: dict[str, list[tuple[str, list[Callable]]]] = {}

    def subscribe_method_call(
        self, entity_name: str, method_name: str, func: Callable
    ) -> None:
        method_hash = f"{entity_name}_{method_name}"
        self.methods.setdefault(method_hash, []).append(func)

    def subscribe_property_change(
        self, entity_name: str, prop_name: str, func: Callable
    ) -> None:
        prop_hash = f"{entity_name}_{prop_name}"
        self.properties.setdefault(prop_hash, []).append(func)

    def subscribe_nested_property_change(
        self, entity_name: str, prop_path: str, func: Callable
    ) -> None:
        prop_hash = f"{entity_name}_{prop_path}"
        funcs = self.nested_properties.get(prop_hash)
        if funcs is None:
            funcs = []
            self.nested_properties[prop_hash] = funcs
            self._nested_by_entity.setdefault(entity_name, []).append((prop_hash, funcs))
        funcs.append(func)

    def clear(self) -> None:
        self.methods.clear()
        self.properties.clear()
        self.nested_properties.clear()
        self._nested_by_entity.clear()

    def apply_hooks(self, hooks: Any) -> None:
        """Apply external hooks into this instance registry.

        Supports:
        - SubscriptionRegistry instance (merges all subscriptions)
        - Callable taking this SubscriptionRegistry
        - Mapping with optional 'methods', 'properties', 'nested_properties' entries
        """
        if hooks is None:
            return
        if isinstance(hooks, SubscriptionRegistry):
            for key, funcs in hooks.methods.items():
                self.methods.setdefault(key, []).extend(funcs)
            for key, funcs in hooks.properties.items():
                self.properties.setdefault(key, []).extend(funcs)
            for key, funcs in hooks.nested_properties.items():
                entity_name = key.split("_", 1)[0]
                dest = self.nested_properties.get(key)
                if dest is None:
                    dest = []
                    self.nested_properties[key] = dest
                    self._nested_by_entity.setdefault(entity_name, []).append(
                        (key, dest)
                    )
                dest.extend(funcs)
            return
        if callable(hooks):
            hooks(self)
            return
        if isinstance(hooks, dict):
            for section, registrar in (
                ("methods", self.subscribe_method_call),
                ("properties", self.subscribe_property_change),
                ("nested_properties", self.subscribe_nested_property_change),
            ):
                entries = hooks.get(section)
                if not entries:
                    continue
                if isinstance(entries, dict):
                    items = entries.items()
                else:
                    items = entries
                for target, callbacks in items:
                    if isinstance(target, tuple) and len(target) == 2:
                        ent_name, member_name = target
                    elif isinstance(target, str) and "_" in target:
                        ent_name, member_name = target.split("_", 1)
                    else:
                        raise ValueError(f"Invalid hook target: {target!r}")
                    if callable(callbacks):
                        registrar(ent_name, member_name, callbacks)
                    else:
                        for cb in callbacks:
                            registrar(ent_name, member_name, cb)
            return
        raise TypeError(f"Unsupported hooks object: {type(hooks).__name__}")

    def dispatch_nested(
        self, entity: "Entity", entity_name: str, prop_path: list, obj: Any
    ) -> None:
        entries = self._nested_by_entity.get(entity_name)
        if not entries:
            return
        prop_hash = f"{entity_name}_{'.'.join(map(str, prop_path))}"
        for phash, funcs in entries:
            if phash in prop_hash:
                for func in funcs:
                    func(entity, obj)


class Entity:
    class Type(Enum):
        """Enum which represents all possible entity variations."""

        CLIENT = 1
        CELL = 2
        BASE = 4

    # Backward-compatible class-level default registry (used only when legacy code
    # calls Entity.subscribe_* directly; ReplayPlayer uses isolated instance registries).
    _default_registry = SubscriptionRegistry()
    _methods_subscriptions = _default_registry.methods
    _properties_subscriptions = _default_registry.properties
    _nested_properties_subscription = _default_registry.nested_properties

    def __init__(
        self,
        id_: int,
        spec: EntityDef,
        subscriptions: SubscriptionRegistry | None = None,
    ):
        self.id = id_
        self._spec = spec
        self._entity_name = spec.get_name()
        self._subscriptions = (
            subscriptions if subscriptions is not None else Entity._default_registry
        )
        self._methods = spec._client_methods_exposed

        # Store properties values because network protocol
        # supports updating them partly (lists and dicts)
        self.properties = {"client": {}, "cell": {}, "base": {}}

        # position, yaw, pitch, roll
        self.volatiles = dict(spec.volatiles())

        self.client_properties = spec._client_properties
        self.client_properties_internal = spec._client_properties_internal
        self.cell_properties = spec._cell_properties
        self.base_properties = spec._base_properties

        self._is_on_aoi = True

    @property
    def is_on_aoi(self):
        return self._is_on_aoi

    @is_on_aoi.setter
    def is_on_aoi(self, value):
        self._is_on_aoi = value

    @classmethod
    def subscribe_method_call(
        cls, entity_name: str, method_name: str, func: Callable
    ):
        cls._default_registry.subscribe_method_call(entity_name, method_name, func)

    @classmethod
    def clear_subscriptions(cls):
        cls._default_registry.clear()

    @classmethod
    def subscribe_property_change(
        cls, entity_name: str, prop_name: str, func: Callable
    ):
        cls._default_registry.subscribe_property_change(entity_name, prop_name, func)

    @classmethod
    def subscribe_nested_property_change(
        cls, entity_name: str, prop_path: str, func: Callable
    ):
        cls._default_registry.subscribe_nested_property_change(
            entity_name, prop_path, func
        )

    def _get_method_subscriptions(self, method_hash: str) -> list[Callable]:
        return self._subscriptions.methods.get(method_hash, [])

    def _get_property_subscriptions(self, prop_hash: str) -> list[Callable]:
        return self._subscriptions.properties.get(prop_hash, [])

    def call_client_method(self, exposed_index: int, payload: BytesIO):
        method = self._methods[exposed_index]
        if _LOGGER.isEnabledFor(logging.DEBUG):
            _LOGGER.debug("calling %s method %s", self._entity_name, method)
        method_hash = f"{self._entity_name}_{method._name}"
        subscriptions = self._get_method_subscriptions(method_hash)
        if not subscriptions:
            return

        args, kwargs = method.create_from_stream(payload)
        for func in subscriptions:
            try:
                func(self, *args, **kwargs)
            except TypeError as e:
                _LOGGER.error(
                    "Failed to call %s with args %s and kwargs %s, problem: '%s'",
                    func,
                    args,
                    kwargs,
                    e,
                )
                raise

    def set_client_property(
        self, exposed_index: int, payload: BytesIO, notify: bool = True
    ):
        prop = self.client_properties[exposed_index]
        prop_name = prop._name
        if _LOGGER.isEnabledFor(logging.DEBUG):
            _LOGGER.debug(
                "setting %s client property %s (idx=%s)",
                self._entity_name,
                prop,
                exposed_index,
            )

        prop_hash = f"{self._entity_name}_{prop_name}"
        subscriptions = self._get_property_subscriptions(prop_hash)

        # Hot path: skip decoding unsubscribed simple scalar properties on incremental updates
        # (notify=True packets own a single-property payload stream). Never skip during
        # EntityCreate (notify=False, multi-property stream) or for container / preserved props.
        if (
            notify
            and not subscriptions
            and prop.is_simple_scalar
            and (self._entity_name, prop_name) not in _PRESERVED_ENTITY_PROPS
        ):
            return None

        value = prop.create_from_stream(payload)
        self.properties["client"][prop_name] = value

        if notify and subscriptions:
            for func in subscriptions:
                func(self, value)
        return prop_name, value

    def notify_client_property(self, prop_name: str, value: Any) -> None:
        prop_hash = f"{self._entity_name}_{prop_name}"
        subscriptions = self._get_property_subscriptions(prop_hash)
        if not subscriptions:
            return
        for func in subscriptions:
            func(self, value)

    def set_client_nested_property(self, prop_path: list, obj):
        self._subscriptions.dispatch_nested(self, self._entity_name, prop_path, obj)

    def set_client_property_internal(self, internal_index: int, payload: BytesIO):
        prop = self.client_properties_internal[internal_index]
        if _LOGGER.isEnabledFor(logging.DEBUG):
            _LOGGER.debug(
                "setting %s internal client property %s (idx=%s)",
                self._entity_name,
                prop,
                internal_index,
            )
        self.properties["client"][prop._name] = prop.create_from_stream(payload)

    def set_cell_property(self, internal_index: int, payload: BytesIO):
        prop = self.cell_properties[internal_index]
        if _LOGGER.isEnabledFor(logging.DEBUG):
            _LOGGER.debug("setting %s cell property %s", self._entity_name, prop)
        self.properties["cell"][prop._name] = prop.create_from_stream(payload)

    def set_base_property(self, internal_index: int, payload: BytesIO):
        prop = self.base_properties[internal_index]
        if _LOGGER.isEnabledFor(logging.DEBUG):
            _LOGGER.debug("setting %s base property %s", self._entity_name, prop)
        self.properties["base"][prop._name] = prop.create_from_stream(payload)

    def get_name(self):
        return self._entity_name

    @property
    def position(self) -> tuple[float, float, float]:
        try:
            return self.volatiles["position"]
        except KeyError as exc:
            raise RuntimeError(
                f"Entity {self._entity_name} does not have volatile position"
            ) from exc

    @position.setter
    def position(self, value: tuple[float, float, float]):
        self.volatiles["position"] = value

    @property
    def yaw(self) -> float:
        try:
            return self.volatiles["yaw"]
        except KeyError as exc:
            raise RuntimeError(
                f"Entity {self._entity_name} does not have volatile yaw"
            ) from exc

    @yaw.setter
    def yaw(self, value: float):
        self.volatiles["yaw"] = value

    @property
    def pitch(self) -> float:
        try:
            return self.volatiles["pitch"]
        except KeyError as exc:
            raise RuntimeError(
                f"Entity {self._entity_name} does not have volatile pitch"
            ) from exc

    @pitch.setter
    def pitch(self, value: float):
        self.volatiles["pitch"] = value

    @property
    def roll(self) -> float:
        try:
            return self.volatiles["roll"]
        except KeyError as exc:
            raise RuntimeError(
                f"Entity {self._entity_name} does not have volatile roll"
            ) from exc

    @roll.setter
    def roll(self, value: float):
        self.volatiles["roll"] = value

    def __repr__(self):
        return f"{self._entity_name}<{self.id}>"
