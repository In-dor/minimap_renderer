import struct
from io import BytesIO

from lxml import etree

from .base import DataType


class _NumericType(DataType):
    STRUCT_TYPE = None
    PYTHON_TYPE = None
    _STRUCT: struct.Struct = None

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        if cls.STRUCT_TYPE is not None:
            cls._STRUCT = struct.Struct(cls.STRUCT_TYPE)

    def __init__(self, header_size=1):
        assert None not in [self.STRUCT_TYPE, self.PYTHON_TYPE], (
            "You must define STRUCT_TYPE and PYTHON_TYPE first"
        )
        super().__init__(header_size=header_size)

    def _get_value_from_stream(self, stream: BytesIO, header_size: int):
        return self._STRUCT.unpack(stream.read(self._DATA_SIZE))[0]

    def _get_default_value_from_section(self, section: etree.ElementBase):
        return self.PYTHON_TYPE(section.text.strip())


class Int8(_NumericType):
    """Signed 8-bit integer."""

    PYTHON_TYPE = int
    STRUCT_TYPE = "b"
    _DATA_SIZE = 1


class Int16(_NumericType):
    """Signed 16-bit integer."""

    PYTHON_TYPE = int
    STRUCT_TYPE = "h"
    _DATA_SIZE = 2


class Int32(_NumericType):
    """Signed 32-bit integer."""

    PYTHON_TYPE = int
    STRUCT_TYPE = "i"
    _DATA_SIZE = 4


class Int64(_NumericType):
    """Signed 64-bit integer."""

    PYTHON_TYPE = int
    STRUCT_TYPE = "q"
    _DATA_SIZE = 8


class UInt8(_NumericType):
    """Unsigned 8-bit integer."""

    PYTHON_TYPE = int
    STRUCT_TYPE = "B"
    _DATA_SIZE = 1

    def _get_default_value_from_section(self, section: etree.ElementBase):
        # UINT8 is alias for BOOL which has different DEFAULT values
        txt = section.text.strip().lower()
        if txt in ("true", "false"):
            return txt == "true"
        return super()._get_default_value_from_section(section)


class UInt16(_NumericType):
    """Unsigned 16-bit integer."""

    PYTHON_TYPE = int
    STRUCT_TYPE = "H"
    _DATA_SIZE = 2


class UInt32(_NumericType):
    """Unsigned 32-bit integer."""

    PYTHON_TYPE = int
    STRUCT_TYPE = "I"
    _DATA_SIZE = 4


class UInt64(_NumericType):
    """Unsigned 64-bit integer."""

    PYTHON_TYPE = int
    STRUCT_TYPE = "Q"
    _DATA_SIZE = 8


class Float32(_NumericType):
    """IEEE 32-bit floating-point number."""

    PYTHON_TYPE = float
    STRUCT_TYPE = "f"
    _DATA_SIZE = 4


class Float64(_NumericType):
    """IEEE 64-bit floating-point number."""

    PYTHON_TYPE = float
    STRUCT_TYPE = "d"
    _DATA_SIZE = 8
