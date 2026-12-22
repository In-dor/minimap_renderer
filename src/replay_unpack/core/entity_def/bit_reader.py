from io import BytesIO


class BitReader:
    """Allows reading a byte stream bit-by-bit (MSB-first)."""

    __slots__ = ("_stream", "_bit_buf", "_bits_left", "_read_bits")

    def __init__(self, stream):
        if isinstance(stream, bytes | bytearray | memoryview):
            self._stream = BytesIO(stream)
        else:
            self._stream = stream

        self._bit_buf = 0
        self._bits_left = 0
        self._read_bits = 0

    @staticmethod
    def bits_required(length: int) -> int:
        if length <= 1:
            return 0
        return (length - 1).bit_length()

    @property
    def bytes_read(self) -> int:
        return (self._read_bits + 7) >> 3

    def get_rest(self) -> bytes:
        return self._stream.read()

    def get(self, nbits: int) -> int:
        if nbits == 0:
            return 0

        buf = self._bit_buf
        left = self._bits_left
        stream = self._stream
        while left < nbits:
            next_byte = stream.read(1)
            if not next_byte:
                raise EOFError(f"BitReader out of data after {self._read_bits} bits")
            buf = (buf << 8) | next_byte[0]
            left += 8

        shift = left - nbits
        value = (buf >> shift) & ((1 << nbits) - 1)
        self._bit_buf = buf & ((1 << shift) - 1)
        self._bits_left = shift
        self._read_bits += nbits
        return value
