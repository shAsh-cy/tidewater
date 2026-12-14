"""Bounds on an Avro container file, checked from its block headers before anything is decoded.

A manifest is untrusted input. Its size on disk says little: deflate makes repeated entries
nearly free, so a small file can hold millions of entries or a block that decodes to
gigabytes. The container format states the entry count of every block in the clear, and a
deflate block can be measured by decompressing it in bounded pieces, so both can be checked
without building a single entry.
"""

from __future__ import annotations

import zlib

from tidewater.core.errors import UntrustedMetadataError
from tidewater.core.units import MIB

MAGIC = b"Obj\x01"
SYNC_BYTES = 16
CODEC_KEY = b"avro.codec"
CODEC_NULL = b"null"
CODEC_DEFLATE = b"deflate"
_CHUNK = MIB
_MAX_LONG_BITS = 63


def read_long(data: memoryview, offset: int) -> tuple[int, int]:
    """One zigzag variable-length long and the offset after it."""
    value = 0
    shift = 0
    while True:
        if offset >= len(data) or shift > _MAX_LONG_BITS:
            raise ValueError("truncated or overlong Avro long")
        byte = data[offset]
        offset += 1
        value |= (byte & 0x7F) << shift
        shift += 7
        if not byte & 0x80:
            return (value >> 1) ^ -(value & 1), offset


def read_bytes(data: memoryview, offset: int) -> tuple[memoryview, int]:
    length, offset = read_long(data, offset)
    if length < 0 or offset + length > len(data):
        raise ValueError("an Avro length points past the end of the file")
    return data[offset : offset + length], offset + length


def read_header(data: memoryview) -> tuple[dict[bytes, bytes], int]:
    """The file metadata map and the offset of the first block."""
    if bytes(data[:4]) != MAGIC:
        raise ValueError("not an Avro container file")
    offset = 4
    meta: dict[bytes, bytes] = {}
    while True:
        count, offset = read_long(data, offset)
        if count == 0:
            break
        if count < 0:
            count = -count
            _byte_size, offset = read_long(data, offset)
        for _ in range(count):
            key, offset = read_bytes(data, offset)
            value, offset = read_bytes(data, offset)
            meta[bytes(key)] = bytes(value)
    if offset + SYNC_BYTES > len(data):
        raise ValueError("the Avro header has no sync marker")
    return meta, offset + SYNC_BYTES


def decoded_size(block: memoryview, codec: bytes, limit: int) -> int | None:
    """The decoded size of a block, counted until it passes ``limit``.

    None for a codec that cannot be measured without decoding all of it (snappy, zstandard,
    bzip2): for those only the entry count is bounded.
    """
    if codec == CODEC_NULL:
        return len(block)
    if codec != CODEC_DEFLATE:
        return None
    decoder = zlib.decompressobj(-zlib.MAX_WBITS)
    total = 0
    pending: bytes | memoryview = block
    while pending and total <= limit:
        total += len(decoder.decompress(pending, _CHUNK))
        pending = decoder.unconsumed_tail
    return total


def check_container(location: str, data: bytes, *, kind: str, max_records: int, max_block_bytes: int) -> int:
    """Refuse an Avro file with more records or a larger decoded block than allowed.

    Returns the number of records the block headers state. Raises UntrustedMetadataError.
    """
    view = memoryview(data)
    records = 0
    try:
        meta, offset = read_header(view)
        codec = meta.get(CODEC_KEY, CODEC_NULL)
        while offset < len(view):
            count, offset = read_long(view, offset)
            block, offset = read_bytes(view, offset)
            offset += SYNC_BYTES
            if count < 0:
                raise ValueError("an Avro block states a negative record count")
            records += count
            if records > max_records:
                raise UntrustedMetadataError(
                    f"{kind} {location} holds more than {max_records} entries, which is the limit"
                )
            size = decoded_size(block, codec, max_block_bytes)
            if size is not None and size > max_block_bytes:
                raise UntrustedMetadataError(
                    f"{kind} {location} has a block that decodes to more than {max_block_bytes} bytes, "
                    "which is the limit"
                )
    except (ValueError, zlib.error) as err:
        raise UntrustedMetadataError(f"cannot read {location}: {type(err).__name__}: {err}") from err
    return records
