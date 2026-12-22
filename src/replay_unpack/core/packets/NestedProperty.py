import logging
import struct
from io import BytesIO

from replay_unpack.core import Entity, PrettyPrintObjectMixin
from replay_unpack.core.entity_def.bit_reader import BitReader
from replay_unpack.core.entity_def.data_types.nested_types import (
    PyFixedDict,
    PyFixedList,
)

_LOGGER = logging.getLogger(__name__)
_HEADER_STRUCT = struct.Struct("<IBI")


class NestedProperty(PrettyPrintObjectMixin):
    __slots__ = ("entity_id", "is_slice", "payload_size", "payload")

    def __init__(self, stream):
        header = stream.read(9)
        self.entity_id, is_slice_byte, self.payload_size = _HEADER_STRUCT.unpack(header)
        self.is_slice = is_slice_byte == 1
        self.payload = stream.read()
        assert len(self.payload) == self.payload_size, (
            f"Expected {self.payload_size} bytes, got {len(self.payload)}"
        )

    def read_and_apply(self, entity):
        bit_reader = BitReader(self.payload)
        obj = entity
        prop_path = []
        debug_enabled = _LOGGER.isEnabledFor(logging.DEBUG)

        while bit_reader.get(1) and obj:
            length = (
                len(obj.client_properties)
                if isinstance(obj, Entity)
                else len(obj)
            )
            max_bits = BitReader.bits_required(length)
            property_id = bit_reader.get(max_bits)
            if hasattr(obj, "get_field_name_for_index"):
                name = obj.get_field_name_for_index(property_id)
                obj = obj[name]
            elif isinstance(obj, Entity):
                name = obj.client_properties[property_id].get_name()
                obj = obj.properties["client"][name]
            else:
                raise NotImplementedError
            prop_path.append(name)

        if isinstance(obj, PyFixedDict):
            assert self.is_slice is False
            max_bits = BitReader.bits_required(len(obj))
            index1 = bit_reader.get(max_bits)
            field = obj.get_field_name_for_index(index1)
            if debug_enabled:
                _LOGGER.debug("old obj[%s] = %s", field, obj[field])
            obj[field] = obj.get_field_type_for_index(index1).create_from_stream(
                BytesIO(bit_reader.get_rest())
            )
            prop_path.append(field)
            entity.set_client_nested_property(prop_path, obj)
            if debug_enabled:
                _LOGGER.debug("new obj[%s] = %s", field, obj[field])

        elif isinstance(obj, PyFixedList):
            if self.is_slice:
                max_bits = BitReader.bits_required(len(obj) + 1)
            else:
                max_bits = BitReader.bits_required(len(obj))
            index1 = bit_reader.get(max_bits)
            if debug_enabled:
                _LOGGER.debug("Bits per array index: %s", max_bits)
                _LOGGER.debug("List index: %s", index1)
            if self.is_slice:
                index2 = bit_reader.get(max_bits)
                prop_path.append(f"{index1}:{index2}")
                if debug_enabled:
                    _LOGGER.debug("Slice index: %s", index2)
            else:
                prop_path.append(index1)

            rest = bit_reader.get_rest()
            if not rest:
                if debug_enabled:
                    _LOGGER.debug(
                        "empty response, bytes read %s", bit_reader.bytes_read
                    )
                if self.is_slice:
                    if debug_enabled:
                        _LOGGER.debug("removing element %s", obj[index1:index2])
                    obj[index1:index2] = []
                else:
                    obj[index1] = None
                entity.set_client_nested_property(prop_path, obj)
                return

            io = BytesIO(rest)
            rest_len = len(rest)
            element_type = obj.get_element_type()
            new_elements = []
            while io.tell() != rest_len:
                t = element_type.create_from_stream(io)
                if debug_enabled:
                    _LOGGER.debug(
                        "Bytes left in io: %s of %s", io.tell(), rest_len
                    )
                new_elements.append(t)
            assert io.tell() == rest_len
            if debug_enabled:
                _LOGGER.debug("old list object: %s", obj)

            if self.is_slice:
                if debug_enabled:
                    _LOGGER.debug(
                        "replacing %s:%s with %s", index1, index2, new_elements
                    )
                obj[index1:index2] = new_elements
            else:
                if debug_enabled:
                    _LOGGER.debug("setting %s with %s", index1, new_elements[0])
                obj[index1] = new_elements[0]
            if debug_enabled:
                _LOGGER.debug("new list object: %s", obj)
            entity.set_client_nested_property(prop_path, obj)
        else:
            raise NotImplementedError(type(obj))
