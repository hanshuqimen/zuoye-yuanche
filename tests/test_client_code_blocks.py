"""Authored distinct chunks expose mapping direction, overwrite and tail errors."""

import pytest

from tools.research import client_code_blocks as reader

BLOCK, PREFIX = 0x10000, 0x4000


def block(index):
    return bytes([index]) * PREFIX + bytes([index + 32]) * (BLOCK - PREFIX)


def test_high_nibble_first_source_to_destination_and_plain_remainders():
    source = b"".join(block(i) for i in range(8))
    view = reader.decode_regular_blocks(source, 0x00420000, 0x37642510)
    # Written explicitly, independently of the production nibble extraction.
    for destination, origin in enumerate((7, 6, 4, 0, 3, 5, 2, 1)):
        start = destination * BLOCK
        assert view[start:start + PREFIX] == bytes([origin ^ 0x42]) * PREFIX
        assert view[start + PREFIX:start + BLOCK] == bytes([destination + 32]) * (BLOCK - PREFIX)
    assert source == b"".join(block(i) for i in range(8))


def test_groups_do_not_exchange_chunks_and_incomplete_group_stays_in_place():
    source = b"".join(block(i) for i in range(19))
    view = reader.decode_regular_blocks(source, 0x640000, 0x76543210)
    for group in (0, 8):
        for i in range(8):
            start = (group + i) * BLOCK
            assert view[start:start + PREFIX] == bytes([(group + 7 - i) ^ 0x64]) * PREFIX
    for i in (16, 17, 18):
        start = i * BLOCK
        assert view[start:start + PREFIX] == bytes([i ^ 0x64]) * PREFIX
    for i in range(19):
        assert view[i * BLOCK + PREFIX:(i + 1) * BLOCK] == source[i * BLOCK + PREFIX:(i + 1) * BLOCK]


@pytest.mark.parametrize("full,tail", [(0, 1), (0, BLOCK - 1), (1, PREFIX + 17), (7, 41), (8, 41)])
def test_entire_partial_tail_is_transformed_even_beyond_prefix(full, tail):
    source = b"".join(block(i) for i in range(full)) + b"\x11" * tail
    view = reader.decode_regular_blocks(source, 0, 0x76543210)
    assert view[-tail:] == b"\x96" * tail
    assert len(view) == len(source)


@pytest.mark.parametrize("word", [0, 0x01234567])
def test_disabled_and_explicit_identity_preserve_chunk_positions(word):
    source = b"".join(block(i) for i in range(8))
    view = reader.decode_regular_blocks(source, 0x11223344, word)
    for i in range(8):
        assert view[i * BLOCK:i * BLOCK + PREFIX] == bytes([i ^ 0x22]) * PREFIX


def test_other_seed_bytes_do_not_affect_regular_transform():
    source = block(3) + b"tail"
    assert reader.decode_regular_blocks(source, 0x00640000) == reader.decode_regular_blocks(source, 0xFF64FFFF)


def test_empty_region_has_no_fabricated_bytes():
    assert reader.decode_regular_blocks(b"", 0) == b""


@pytest.mark.parametrize("source,seed,word", [
    (bytearray(b"data"), 1, 0), ("data", 1, 0), (None, 1, 0),
    (b"data", True, 0), (b"data", -1, 0), (b"data", 2**32, 0),
    (b"data", 1, True), (b"data", 1, -1), (b"data", 1, 2**32),
    (b"data", 1, 0x11111111), (b"data", 1, 0x81234567), (b"data", 1, 1),
])
def test_invalid_inputs_are_rejected_before_reading_chunks(source, seed, word):
    with pytest.raises(ValueError):
        reader.decode_regular_blocks(source, seed, word)


def test_research_budget_is_enforced_before_transformation(monkeypatch):
    monkeypatch.setattr(reader, "MAX_REGION_BYTES", 3)
    with pytest.raises(ValueError):
        reader.decode_regular_blocks(b"four", 0)
