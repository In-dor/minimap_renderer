from collections import OrderedDict
from collections.abc import Iterable
from io import BytesIO

from lxml import etree

from .base import DataType
from .constants import INFINITY
from .nested_types import PyFixedDict, PyFixedList


def _read_bw_varlen(stream: BytesIO) -> int:
    """Read BigWorld variable length prefix (1 byte, or 0xFF + 24-bit LE uint)."""
    first = stream.read(1)
    if not first:
        raise EOFError("Unexpected EOF reading BigWorld length header")
    size = first[0]
    if size == 0xFF:
        ext = stream.read(3)
        if len(ext) < 3:
            raise EOFError("Unexpected EOF reading 24-bit BigWorld length header")
        size = int.from_bytes(ext, "little")
    return size


class _DataType(DataType):
    def _get_value_from_stream(self, stream: BytesIO, header_size):
        raise NotImplementedError

    def _get_default_value_from_section(self, section: etree.ElementBase):
        raise RuntimeError(
            f"_get_default_value_from_section for {self.__class__.__name__} "
            f"is not defined, value: {section}"
        )


class Blob(_DataType):
    """
    BLOB
    — Size (bytes): N+k
    Binary data. Similar to a string, but can contain NULL characters.
    """

    _DATA_SIZE = INFINITY

    def _get_value_from_stream(self, stream: BytesIO, header_size: int):
        size = _read_bw_varlen(stream)
        return stream.read(size)


class String(_DataType):
    """
    STRING
    — Size (bytes): N+k
    Binary string data.
    """

    _DATA_SIZE = INFINITY
    DEFAULT_VALUE = ""

    def _get_value_from_stream(self, stream: BytesIO, header_size: int):
        size = _read_bw_varlen(stream)
        raw = stream.read(size)
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            # probably this is a pickle string or something like that
            return raw

    def _get_default_value_from_section(self, section: etree.ElementBase):
        assert isinstance(section.text, str)
        return section.text


class Python(_DataType):
    """
    PYTHON (serialized binary blob).
    """

    _DATA_SIZE = INFINITY

    def _get_value_from_stream(self, stream: BytesIO, header_size: int):
        size = _read_bw_varlen(stream)
        return stream.read(size)


class FixedDict(_DataType):
    def __init__(self, attributes: dict[str, DataType], allow_none=False, header_size=1):
        self.allow_none = allow_none
        self.attributes = attributes  # type: OrderedDict
        self._attr_keys = tuple(attributes.keys())
        self._attr_values = tuple(attributes.values())
        self._attr_items = tuple(attributes.items())
        super().__init__(header_size=header_size)

    def _get_value_from_stream(self, stream: BytesIO, header_size: int):
        if self.allow_none:
            stream_pos = stream.tell()
            flag = stream.read(1)
            if flag == b"\x00":
                return None
            elif flag == b"\x01":
                pass
            else:
                stream.seek(stream_pos)

        kw = PyFixedDict(
            self.attributes, keys=self._attr_keys, values=self._attr_values
        )
        for key, _type in self._attr_items:
            kw[key] = _type.create_from_stream(stream, header_size=header_size)
        return kw

    @classmethod
    def from_section(cls, alias, section: etree.ElementBase, header_size=1):
        attributes = OrderedDict()
        props: Iterable[etree.ElementBase] = section.find("Properties")
        for prop in props:
            attributes[prop.tag] = alias.get_data_type_from_section(prop.find("Type"))
        none_section = section.find("AllowNone")
        allow_none = none_section is not None and none_section.text.strip() == "true"
        return cls(attributes, allow_none)

    def get_size_in_bytes(self):
        if self.allow_none:
            return INFINITY

        size = 0
        for value in self._attr_values:
            size += value.get_size_in_bytes()
        return size

    def __repr__(self):
        return f"<FixedDict> {dict(self._attr_items)}"


class Array(_DataType):
    def __init__(
        self, _type: DataType, array_size=None, allow_none=False, header_size=1
    ):
        self.allow_none = allow_none
        self.array_size = array_size
        self.type = _type
        super().__init__(header_size=header_size)

    def _get_value_from_stream(self, stream: BytesIO, header_size: int):
        if self.allow_none and self.array_size is not None:
            stream_pos = stream.tell()
            flag = stream.read(1)
            if flag == b"\x00":
                return None
            elif flag != b"\x01":
                stream.seek(stream_pos)

        result = PyFixedList(self.type)

        size = self.array_size
        if size is None:
            size = _read_bw_varlen(stream)

        elem_type = self.type
        for _ in range(size):
            result.append(elem_type.create_from_stream(stream, header_size=header_size))
        return result

    @classmethod
    def from_section(cls, alias, section: etree.ElementBase, header_size):
        child_type = alias.get_data_type_from_section(section.find("of"))
        none_section = section.find("AllowNone")
        allow_none = none_section is not None and none_section.text.strip() == "true"
        size_section = section.find("size")
        if size_section is not None:
            array_size = int(size_section.text.strip())
        else:
            array_size = None
        return cls(
            child_type, array_size=array_size, allow_none=allow_none, header_size=1
        )

    def get_size_in_bytes(self):
        if self.allow_none:
            return INFINITY
        if self.array_size is not None:
            return self.type.get_size_in_bytes() * self.array_size
        return INFINITY

    def _get_default_value_from_section(self, section: etree.ElementBase):
        """
        <Default>
            <item> 1.0 </item>
            <item> 1.0 </item>
            <item> 1.0 </item>
        </Default>
        """
        return [
            self.type.get_default_value(it) for it in section.findall("item")
        ]

    def __repr__(self):
        if self.array_size is not None:
            return f"<Array> {[self.type] * self.array_size}"
        return f"<Array> [{self.type}, ...]"


class UserType(_DataType):
    _DATA_SIZE = INFINITY

    def __init__(self, _type: DataType, header_size=1):
        if _type is None:
            _type = Blob()
        self.type = _type
        super().__init__(header_size=header_size)

    def _get_value_from_stream(self, stream: BytesIO, header_size: int):
        # BigWorld USER_TYPE wraps its payload with a length prefix.
        # For nullable USER_TYPEs (e.g. NULLABLE_VECTOR3), a 0-length header
        # encodes None with no trailing payload bytes.
        if not isinstance(self.type, Blob):
            raw_hdr = stream.read(header_size)
            if not raw_hdr:
                raise EOFError("Unexpected EOF reading UserType length header")
            if int.from_bytes(raw_hdr, "little") == 0:
                return None
        return self.type.create_from_stream(stream, header_size=header_size)

    @classmethod
    def from_section(cls, alias, section: etree.ElementBase, header_size):
        type_section = section.find("Type")
        if type_section is None:
            child_type = Blob()
        else:
            child_type = alias.get_data_type_from_section(type_section)
        return cls(child_type, header_size=1)

    def __repr__(self):
        return f"<UserType> {self.type}"


class Mailbox(_DataType):
    _DATA_SIZE = INFINITY

    def _get_value_from_stream(self, stream: BytesIO, header_size: int):
        pass

    def __repr__(self):
        return "<Mailbox>"
