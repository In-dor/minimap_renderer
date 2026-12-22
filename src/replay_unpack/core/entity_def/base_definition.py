"""
This file provides the implementation of the UserDataObjectDescription class.
"""
from io import BytesIO

from lxml import etree

from .constants import ENTITIES_DEFS_PATH, EntityFlags
from .data_types import INFINITY, Alias, Array, DataType, FixedDict, UserType
from .store import DefFileStore

_CONTAINER_DATA_TYPES = (FixedDict, Array, UserType)


class BaseDataObjectDef:
    def __init__(
        self,
        base_dir: str,
        alias: Alias,
        store: DefFileStore | None = None,
    ):
        self._properties = PropertiesDescriptions()
        self._volatile = {}
        self._alias = alias
        self._base_dir = base_dir
        self._store = store if store is not None else DefFileStore(base_dir)

    def _parse_implements(self, implements_list: etree.ElementBase):
        """
        This method parses a data section for the properties and methods associated
        with this user data object description.
        """
        if implements_list is None:
            return

        for it in implements_list:
            rel_path = f"{ENTITIES_DEFS_PATH}/interfaces/{it.text.strip()}.def"
            section = self._store.parse_xml(rel_path, recover=True)
            self._parse_section(section)

    def _parse_properties(self, props_list: etree.ElementBase):
        if props_list is None:
            return
        self._properties.parse(props_list, self._alias)

    def _parse_volatile(self, props_list: etree.ElementBase):
        if props_list is None:
            return

        for item in props_list:
            if item.tag == "position":
                self._volatile["position"] = (0, 0, 0)
            elif item.tag in ("yaw", "pitch", "roll"):
                self._volatile[item.tag] = 0.0

    def _parse_section(self, section: etree.ElementBase):
        self._parse_implements(section.find("Implements"))
        self._parse_properties(section.find("Properties"))
        self._parse_volatile(section.find("Volatile"))


class Property:
    __slots__ = ("_name", "_type", "_default", "_flags", "is_simple_scalar")

    def __init__(
        self,
        name: str,
        type_: DataType,
        flags: str,
        default: etree.ElementBase = None,
    ):
        self._name = name
        self._type = type_
        self._default = type_.get_default_value(default)
        self._flags = getattr(EntityFlags, flags)
        self.is_simple_scalar = not isinstance(type_, _CONTAINER_DATA_TYPES)

    def get_name(self):
        return self._name

    def get_size_in_bytes(self):
        return min(self._type.get_size_in_bytes(), INFINITY)

    def get_default_value(self):
        return self._default

    @classmethod
    def from_section(cls, section: etree.ElementBase, alias):
        type_ = alias.get_data_type_from_section(section.find("Type"))
        default = section.find("Default")
        flags = section.find("Flags").text.strip()
        return cls(section.tag, type_, flags=flags, default=default)

    def create_from_stream(self, stream: BytesIO):
        return self._type.create_from_stream(stream)

    def __repr__(self):
        return f"{self._name} ({self._type})"


class PropertiesDescriptions:
    def __init__(self):
        self._internal_index: list[Property] = []
        self._props_by_name: dict[str, Property] = {}
        self._flags_cache: dict[tuple[int, bool], list[Property]] = {}

    def parse(self, section: etree.ElementBase, alias) -> None:
        self._flags_cache.clear()
        for prop in section:
            obj = Property.from_section(prop, alias)
            # when same-named properties are in interface
            # and in definition, game client uses last one
            name = obj.get_name()
            if name in self._props_by_name:
                self._internal_index.remove(self._props_by_name[name])
                self._props_by_name.pop(name)
            self._internal_index.append(obj)
            self._props_by_name[name] = obj

    def get_properties_by_flags(
        self, flags: int, exposed_index=False
    ) -> list[Property]:
        """
        Get list of properties that match given flags.
        Use exposed_index=True to sort properties by payload size.
        """
        key = (flags, bool(exposed_index))
        cached = self._flags_cache.get(key)
        if cached is not None:
            return cached

        props = [prop for prop in self._internal_index if prop._flags & flags]

        # client-server index, ordered props by payload size
        if exposed_index:
            props.sort(key=lambda i: i.get_size_in_bytes())

        self._flags_cache[key] = props
        return props
