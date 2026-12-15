"""Limits on untrusted Avro metadata, checked before anything is decoded (security review M1)."""

from __future__ import annotations

import zlib
from dataclasses import replace

import pytest
from pyiceberg.manifest import ManifestFile

from tests.support.env import Env
from tests.support.tables import DAY1, rows_on
from tidewater.core.errors import UntrustedMetadataError
from tidewater.core.protocols import TableState
from tidewater.iceberg import compat
from tidewater.iceberg.avro_limits import (
    CODEC_KEY,
    MAGIC,
    SYNC_BYTES,
    check_container,
    decoded_size,
    read_header,
    read_long,
)
from tidewater.iceberg.days import day_target
from tidewater.iceberg.metadata import MetadataLimits, MetadataReader

SYNC = b"s" * SYNC_BYTES


def long(value: int) -> bytes:
    """Avro zigzag variable-length encoding."""
    value = (value << 1) ^ (value >> 63)
    out = bytearray()
    while value & ~0x7F:
        out.append((value & 0x7F) | 0x80)
        value >>= 7
    out.append(value)
    return bytes(out)


def container(blocks: list[tuple[int, bytes]], meta: dict[bytes, bytes] | None = None) -> bytes:
    out = bytearray(MAGIC)
    items = meta if meta is not None else {}
    if items:
        out += long(len(items))
        for key, value in items.items():
            out += long(len(key)) + key + long(len(value)) + value
    out += long(0) + SYNC
    for count, data in blocks:
        out += long(count) + long(len(data)) + data + SYNC
    return bytes(out)


def deflated(data: bytes) -> bytes:
    compressor = zlib.compressobj(9, zlib.DEFLATED, -zlib.MAX_WBITS)
    return compressor.compress(data) + compressor.flush()


def check(data: bytes, *, max_records: int = 10, max_block_bytes: int = 1000) -> int:
    return check_container(
        "mem://m.avro", data, kind="manifest", max_records=max_records, max_block_bytes=max_block_bytes
    )


def test_longs_round_trip() -> None:
    for value in (0, 1, -1, 63, 64, -65, 300, 2**40, -(2**40)):
        encoded = memoryview(long(value) + b"rest")
        assert read_long(encoded, 0) == (value, len(encoded) - 4)
    with pytest.raises(ValueError, match="truncated"):
        read_long(memoryview(b"\x80\x80"), 0)
    with pytest.raises(ValueError, match="overlong"):
        read_long(memoryview(b"\x80" * 12 + b"\x01"), 0)


def test_record_counts_are_summed_over_blocks() -> None:
    assert check(container([(3, b"abc"), (4, b"defg")])) == 7
    assert check(container([])) == 0
    with pytest.raises(UntrustedMetadataError, match="holds more than 10 entries"):
        check(container([(6, b"abc"), (5, b"defg")]))


def test_a_small_block_that_decodes_large_is_refused_without_decoding_all_of_it() -> None:
    bomb = deflated(b"\x00" * 50_000_000)
    assert len(bomb) < 100_000
    data = container([(1, bomb)], {CODEC_KEY: b"deflate"})
    with pytest.raises(UntrustedMetadataError, match="decodes to more than 1000 bytes"):
        check(data)
    assert check(data, max_block_bytes=50_000_000) == 1
    assert decoded_size(memoryview(bomb), b"deflate", 5_000_000) in range(5_000_001, 7_000_000)


def test_block_size_by_codec() -> None:
    assert decoded_size(memoryview(b"abcd"), b"null", 10) == 4
    assert decoded_size(memoryview(deflated(b"abcd")), b"deflate", 10) == 4
    assert decoded_size(memoryview(b"abcd"), b"zstandard", 10) is None
    with pytest.raises(UntrustedMetadataError, match="decodes to more than 3 bytes"):
        check(container([(1, b"abcd")]), max_block_bytes=3)
    assert check(container([(1, b"abcd")], {CODEC_KEY: b"snappy"}), max_block_bytes=3) == 1


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"PAR1 not avro",
        MAGIC,
        MAGIC + long(0) + b"short",
        container([]) + long(1) + long(500) + b"abc",
        container([]) + long(-1) + long(1) + b"a" + SYNC,
        MAGIC + long(1) + long(3) + b"key" + long(99) + b"v",
        container([(1, b"\xff\xff\xff\xff")], {CODEC_KEY: b"deflate"}),
    ],
)
def test_malformed_containers_are_untrusted_metadata(data: bytes) -> None:
    with pytest.raises(UntrustedMetadataError, match=r"cannot read mem://m\.avro"):
        check(data)


def test_a_header_map_with_a_negative_block_count_is_read() -> None:
    data = MAGIC + long(-1) + long(9) + long(1) + b"k" + long(1) + b"v" + long(0) + SYNC
    assert read_header(memoryview(data)) == ({b"k": b"v"}, len(data))


def crafted_manifest(env: Env, entries: int) -> tuple[TableState, ManifestFile]:
    """A real one-entry manifest rewritten to hold ``entries`` copies of its entry in one deflate block."""
    identifier = env.create_table()
    env.append(identifier, rows_on(DAY1, range(3)), day_target(DAY1))
    state = env.state(identifier)
    snapshot = state.metadata.current_snapshot()
    assert snapshot is not None
    (manifest,) = MetadataReader(state.metadata, env.store).manifest_list(snapshot)
    raw = memoryview(env.store.get(manifest.manifest_path))
    meta, offset = read_header(raw)
    count, offset = read_long(raw, offset)
    size, offset = read_long(raw, offset)
    block = bytes(raw[offset : offset + size])
    if meta.get(CODEC_KEY) == b"deflate":
        block = zlib.decompress(block, -zlib.MAX_WBITS)
    assert count == 1
    crafted = container([(entries, deflated(block * entries))], {**meta, CODEC_KEY: b"deflate"})
    env.inner.put(manifest.manifest_path, crafted)
    return state, manifest


def test_a_manifest_with_too_many_entries_is_refused_before_any_entry_is_parsed(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Security review M1: 400,000 copies of one entry in 340 KB parsed to 1 GB before the
    count was looked at."""
    state, manifest = crafted_manifest(env, 5_000)
    assert len(env.store.get(manifest.manifest_path)) < 20_000
    generous = MetadataLimits()
    assert len(MetadataReader(state.metadata, env.store, generous).entries(manifest)) == 5_000

    def never(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("the manifest was parsed although it is over the limit")

    monkeypatch.setattr(compat, "parse_manifest", never)
    with pytest.raises(UntrustedMetadataError, match="holds more than 4999 entries"):
        MetadataReader(state.metadata, env.store, replace(generous, max_entries_per_manifest=4_999)).entries(manifest)
    with pytest.raises(UntrustedMetadataError, match="decodes to more than 10000 bytes"):
        MetadataReader(state.metadata, env.store, replace(generous, max_decoded_block_bytes=10_000)).entries(manifest)


def test_entries_are_counted_while_parsing_too(env: Env) -> None:
    state, manifest = crafted_manifest(env, 50)
    data = env.store.get(manifest.manifest_path)
    assert len(compat.parse_manifest(manifest, data, 50)) == 50
    assert len(compat.parse_manifest(manifest, data)) == 50
    with pytest.raises(UntrustedMetadataError, match="holds more than 49 entries"):
        compat.parse_manifest(manifest, data, 49)
    assert compat.counted(iter(range(3)), None, "x") == [0, 1, 2]
    snapshot = state.metadata.current_snapshot()
    assert snapshot is not None
    listing = env.store.get(snapshot.manifest_list)
    assert len(compat.parse_manifest_list(snapshot.manifest_list, listing, 1)) == 1
    with pytest.raises(UntrustedMetadataError, match="holds more than 0 entries"):
        compat.parse_manifest_list(snapshot.manifest_list, listing, 0)


def test_the_default_limits_bound_memory() -> None:
    limits = MetadataLimits()
    assert limits.max_entries_per_manifest == 500_000
    assert limits.max_decoded_block_bytes == 256 * 1024 * 1024
