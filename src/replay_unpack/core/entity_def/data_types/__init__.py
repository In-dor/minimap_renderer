from lxml import etree

from ..store import DefFileStore
from .base import DataType
from .constants import INFINITY
from .math import (
    Vector2,
    Vector3,
    Vector4,
)
from .numeric import (
    Float32,
    Float64,
    Int8,
    Int16,
    Int32,
    Int64,
    UInt8,
    UInt16,
    UInt32,
    UInt64,
)
from .other import (
    Array,
    Blob,
    FixedDict,
    Mailbox,
    Python,
    String,
    UserType,
)


class Alias:
    SIMPLE_TYPES = {
        "BLOB": Blob,
        "STRING": String,
        "UNICODE_STRING": String,
        "FLOAT": Float32,
        "FLOAT32": Float32,
        "FLOAT64": Float64,
        "INT8": Int8,
        "INT16": Int16,
        "INT32": Int32,
        "INT64": Int64,
        "UINT8": UInt8,
        "UINT16": UInt16,
        "UINT32": UInt32,
        "UINT64": UInt64,
        "VECTOR2": Vector2,
        "VECTOR3": Vector3,
        "VECTOR4": Vector4,
        "MAILBOX": Mailbox,
        "PYTHON": Python,
        "FIXED_DICT": FixedDict,
        "ARRAY": Array,
        "TUPLE": Array,  # almost the same
        "USER_TYPE": UserType,  # almost the same
    }

    def __init__(self, base_dir: str, store: DefFileStore | None = None):
        self._mapping: dict[str, DataType] = {}
        self._mapping_by_header: dict[tuple[str, int], DataType] = {}
        self._alias: dict[str, etree.ElementBase] = {}
        self._store = store if store is not None else DefFileStore(base_dir)
        self._initialize()

    def get_data_type_from_section(
        self, section: etree.ElementBase, header_size=1
    ) -> DataType:
        type_name = section.text.strip()

        if type_name in self._alias:
            if header_size == 1 and type_name in self._mapping:
                return self._mapping[type_name]
            cache_key = (type_name, header_size)
            cached = self._mapping_by_header.get(cache_key)
            if cached is not None:
                return cached
            dtype = self.get_data_type_from_section(
                self._alias[type_name], header_size
            )
            if header_size == 1:
                self._mapping[type_name] = dtype
            self._mapping_by_header[cache_key] = dtype
            return dtype
        elif type_name in self.SIMPLE_TYPES:
            return self.SIMPLE_TYPES[type_name].from_section(
                self, section, header_size
            )
        else:
            raise RuntimeError(f"{type_name} is unknown")

    def _initialize(self):
        alias_rel = "scripts/entity_defs/alias.xml"
        if not self._store.exists(alias_rel):
            raise RuntimeError("Not supported version")

        root = self._store.parse_xml(alias_rel, encoding="utf8")
        for item in root:
            self._alias[item.tag] = item

        for key, section in self._alias.items():
            if key not in self._mapping:
                dtype = self.get_data_type_from_section(section)
                self._mapping[key] = dtype
                self._mapping_by_header[(key, 1)] = dtype


__all__ = [
    "Alias",
    "Array",
    "Blob",
    "DataType",
    "FixedDict",
    "Float32",
    "Float64",
    "INFINITY",
    "Int8",
    "Int16",
    "Int32",
    "Int64",
    "Mailbox",
    "Python",
    "String",
    "UInt8",
    "UInt16",
    "UInt32",
    "UInt64",
    "UserType",
    "Vector2",
    "Vector3",
    "Vector4",
]
