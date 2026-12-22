import struct
from io import BytesIO

from lxml.etree import Element

from .base import DataType


class _MathType(DataType):
    STRUCT_TYPE = None
    _STRUCT: struct.Struct = None

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        if cls.STRUCT_TYPE is not None:
            cls._STRUCT = struct.Struct(cls.STRUCT_TYPE)

    def __init__(self, header_size=1):
        assert self.STRUCT_TYPE is not None, "You must define STRUCT_TYPE first"
        super().__init__(header_size=header_size)

    def _get_value_from_stream(self, stream: BytesIO, header_size: int):
        return self._STRUCT.unpack(stream.read(self._DATA_SIZE))

    def _get_default_value_from_section(self, value: Element):
        raise RuntimeError(
            f"_get_default_value_from_section for {self.__class__.__name__} is not defined"
        )


class Vector2(_MathType):
    """Two-dimensional vector of 32-bit floats."""

    STRUCT_TYPE = "ff"
    _DATA_SIZE = 8

    def _get_default_value_from_section(self, value: Element):
        return [float(x) for x in value.text.strip().split(" ")]


class Vector3(_MathType):
    """Three-dimensional vector of 32-bit floats."""

    STRUCT_TYPE = "fff"
    _DATA_SIZE = 12


class Vector4(_MathType):
    """Four-dimensional vector of 32-bit floats."""

    STRUCT_TYPE = "ffff"
    _DATA_SIZE = 16
