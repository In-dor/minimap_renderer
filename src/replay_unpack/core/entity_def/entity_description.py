from io import BytesIO

from lxml import etree

from .base_definition import BaseDataObjectDef
from .constants import EntityFlags
from .data_types import INFINITY, Alias, DataType
from .store import DefFileStore

DEFAULT_HEADER_SIZE = 1

_CLIENT_FLAGS = (
    EntityFlags.ALL_CLIENTS
    | EntityFlags.BASE_AND_CLIENT
    | EntityFlags.OTHER_CLIENTS
    | EntityFlags.OWN_CLIENT
    | EntityFlags.CELL_PUBLIC_AND_OWN
)
_CLIENT_INTERNAL_FLAGS = (
    EntityFlags.ALL_CLIENTS
    | EntityFlags.OTHER_CLIENTS
    | EntityFlags.OWN_CLIENT
    | EntityFlags.CELL_PUBLIC_AND_OWN
)
_CELL_FLAGS = EntityFlags.CELL_PUBLIC_AND_OWN | EntityFlags.CELL_PUBLIC
_BASE_FLAGS = EntityFlags.BASE_AND_CLIENT


class MethodArgument:
    __slots__ = ("name", "type")

    def __init__(self, type_: DataType, name=None):
        self.name = name
        self.type = type_

    def __repr__(self):
        if self.name:
            return f"{self.name}: {self.type}"
        return f"unknown: {self.type}"


class EntityMethod:
    __slots__ = ("_name", "_arguments", "_variable_header_size")

    def __init__(
        self,
        name,
        arguments: list[MethodArgument],
        header_size: int = DEFAULT_HEADER_SIZE,
    ):
        self._name = name or None
        self._arguments = arguments
        self._variable_header_size = header_size

    def get_name(self):
        return self._name

    def get_size_in_bytes(self):
        size = sum(i.type.get_size_in_bytes() for i in self._arguments)
        if size >= INFINITY:
            return INFINITY + self._variable_header_size
        return size + self._variable_header_size

    @classmethod
    def from_section(cls, section: etree.ElementBase, alias):
        args = []
        args_section = section.find("Args")
        if args_section is not None:
            for item in args_section:
                args.append(
                    MethodArgument(
                        name=item.tag,
                        type_=alias.get_data_type_from_section(item),
                    )
                )
        else:
            for item in section.findall("Arg"):
                args.append(
                    MethodArgument(type_=alias.get_data_type_from_section(item))
                )

        header_section = section.find("VariableLengthHeaderSize")
        try:
            header_size = int(header_section.text.strip())
        except (ValueError, AttributeError):
            header_size = DEFAULT_HEADER_SIZE

        return cls(section.tag, args, header_size)

    def create_from_stream(self, stream: BytesIO) -> tuple[list, dict[str, object]]:
        unpacked_args = []
        unpacked_kwargs = {}
        header_size = self._variable_header_size
        for arg in self._arguments:
            unpacked = arg.type.create_from_stream(stream, header_size)
            if arg.name is None:
                unpacked_args.append(unpacked)
            else:
                unpacked_kwargs[arg.name] = unpacked

        return unpacked_args, unpacked_kwargs

    def __repr__(self):
        return f"{self._name} ({self._arguments})"


class MethodDescriptions:
    def __init__(self):
        self._internal_index: list[EntityMethod] = []
        self._methods_by_name: dict[str, EntityMethod] = {}
        self._exposed_index_cache: list[EntityMethod] | None = None

    def parse(self, section: etree.ElementBase, alias):
        self._exposed_index_cache = None
        for method in section:
            obj = EntityMethod.from_section(method, alias)
            name = obj.get_name()
            if name in self._methods_by_name:
                continue
            self._internal_index.append(obj)
            self._methods_by_name[name] = obj

    def get_exposed_index_map(self) -> list[EntityMethod]:
        if self._exposed_index_cache is None:
            array = self._internal_index[:]
            array.sort(key=lambda i: i.get_size_in_bytes())
            self._exposed_index_cache = array
        return self._exposed_index_cache


class EntityDef(BaseDataObjectDef):
    """
    Describes a type of entity: all properties, methods, and volatiles.
    """

    def __init__(
        self,
        base_dir: str,
        name: str,
        section: etree.ElementBase,
        alias: Alias,
        store: DefFileStore | None = None,
    ):
        self._name = name
        self._cell_methods = MethodDescriptions()
        self._base_methods = MethodDescriptions()
        self._client_methods = MethodDescriptions()

        super().__init__(base_dir, alias, store=store)

        self._parse_section(section)

        # Precompute exposed/internal property & method tables once per EntityDef
        self._client_methods_exposed = self._client_methods.get_exposed_index_map()
        self._client_properties = self._properties.get_properties_by_flags(
            _CLIENT_FLAGS, exposed_index=True
        )
        self._client_properties_internal = self._properties.get_properties_by_flags(
            _CLIENT_INTERNAL_FLAGS
        )
        self._cell_properties = self._properties.get_properties_by_flags(_CELL_FLAGS)
        self._base_properties = self._properties.get_properties_by_flags(_BASE_FLAGS)

    def get_name(self):
        return self._name

    def cell(self):
        return self._cell_methods

    def base(self):
        return self._base_methods

    def client(self):
        return self._client_methods

    def properties(self):
        return self._properties

    def volatiles(self):
        return self._volatile

    def _parse_cell_methods(self, section: etree.ElementBase):
        if section is None:
            return
        self._cell_methods.parse(section, self._alias)

    def _parse_base_methods(self, section: etree.ElementBase):
        if section is None:
            return
        self._base_methods.parse(section, self._alias)

    def _parse_client_methods(self, section: etree.ElementBase):
        if section is None:
            return
        self._client_methods.parse(section, self._alias)

    def _parse_section(self, section: etree.ElementBase):
        super()._parse_section(section)
        self._parse_client_methods(section.find("ClientMethods"))
        self._parse_cell_methods(section.find("CellMethods"))
        self._parse_base_methods(section.find("BaseMethods"))
