"""Authored byte fixtures cover CBC reset, page boundaries and reader failures."""

import hashlib
import json
import struct

import pytest
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from tools.research import inspect_client_literals as reader

KEY, IV, SEED = b"fixture-key-0123", bytes(range(16)), 0x00420000


def protected_fixture(size, seed=SEED):
    plain = (bytes(range(256)) * (size // 256 + 1))[:size]
    result = bytearray(plain)
    key_byte = seed >> 16 & 255 or 0x87
    # Encode authored plaintext using independent encryption contexts, rather
    # than invoking the production decoder twice as a round-trip assertion.
    windows = [(8, size)] if size < 0x100000 else [(8, 0x1000)]
    if size >= 0x100000:
        blocks, tail = divmod(size - 0x11000, 0x10000)
        windows += [(0x11000 + i * 0x10000, 0x15000 + i * 0x10000) for i in range(blocks)]
        if tail:
            windows.append((size - tail, size))
        for position in range(0x1000, 0x5000, 0x800):
            encoder = Cipher(algorithms.AES(KEY), modes.CBC(IV)).encryptor()
            result[position:position + 0x800] = encoder.update(plain[position:position + 0x800]) + encoder.finalize()
    for start, end in windows:
        result[start:end] = bytes(value ^ key_byte for value in plain[start:end])
    return plain, bytes(result)


@pytest.mark.parametrize("size", [8, 257, 0xFFFFF, 0x100000, 0x101000, 0x101001, 0x105017])
def test_transform_recovers_both_size_branches_full_blocks_and_entire_tail(size):
    plain, protected = protected_fixture(size)
    before = hashlib.sha256(protected).hexdigest()
    assert reader.transform_pages(protected, SEED, KEY, IV) == plain
    assert hashlib.sha256(protected).hexdigest() == before


def test_zero_seed_byte_uses_observed_fallback_for_short_files():
    plain, protected = protected_fixture(500, seed=0)
    assert reader.transform_pages(protected, 0, KEY, IV) == plain


def test_each_special_chunk_restarts_cbc_and_preserves_neighboring_plain_pages():
    plain, protected = protected_fixture(0x100000)
    decoder = Cipher(algorithms.AES(KEY), modes.CBC(IV)).decryptor()
    continuous = decoder.update(protected[0x1000:0x5000]) + decoder.finalize()
    assert continuous[:0x800] == plain[0x1000:0x1800]
    assert continuous[0x800:0x810] != plain[0x1800:0x1810]
    correct = reader.transform_pages(protected, SEED, KEY, IV)
    for start in range(0x1000, 0x5000, 0x800):
        assert correct[start:start + 16] == plain[start:start + 16]
    assert correct[:8] == protected[:8] == plain[:8]
    assert correct[0x5000:0x11000] == protected[0x5000:0x11000] == plain[0x5000:0x11000]


@pytest.mark.parametrize("blob,seed,key,iv", [
    (b"short", SEED, KEY, IV), (b"x" * 8, True, KEY, IV),
    (b"x" * 8, -1, KEY, IV), (b"x" * 8, 2**32, KEY, IV),
    (b"x" * 8, SEED, b"short", IV), (b"x" * 8, SEED, KEY, b"short"),
])
def test_bad_transform_parameters_fail_before_decryption(blob, seed, key, iv):
    with pytest.raises(ValueError):
        reader.transform_pages(blob, seed, key, iv)


def literal_fixture(values):
    encoded = [value.encode("utf8") if isinstance(value, str) else value for value in values]
    header, body = [0] * 64, bytearray(2048)
    header[2:6] = [256, len(values) * 8, 512, (sum(map(len, encoded)) + 3) & ~3]
    offset = 0
    for index, value in enumerate(encoded):
        struct.pack_into("<II", body, 256 + index * 8, len(value), offset)
        body[512 + offset:512 + offset + len(value)] = value
        offset += len(value)
    return body, tuple(header)


@pytest.mark.parametrize("last,padding", [("x", 3), ("xx", 2), ("xxx", 1), ("xxxx", 0)])
def test_literal_heap_accepts_only_exact_alignment_and_supports_unicode_and_empty(last, padding):
    values = ("", "模组", "😀", "a\0", last)
    body, header = literal_fixture(values)
    assert reader.read_literals(bytes(body), header) == (values, padding)


@pytest.mark.parametrize("failure", ["overrun", "gap", "overlap", "nonzero_padding", "extra_padding",
                                     "utf8", "stride", "section_bounds", "short_header"])
def test_malformed_literals_are_rejected_instead_of_defaulted(failure):
    body, header = literal_fixture(["abc", "d"])
    header = list(header)
    if failure == "overrun":
        struct.pack_into("<II", body, 256, 5, 0)
    elif failure == "gap":
        struct.pack_into("<II", body, 264, 0, 4)
    elif failure == "overlap":
        struct.pack_into("<II", body, 264, 1, 2)
    elif failure == "nonzero_padding":
        body, header = literal_fixture(["abc"])
        body[515] = 1
    elif failure == "extra_padding":
        header[5] += 4
    elif failure == "utf8":
        body[512] = 0xFF
    elif failure == "stride":
        header[3] = 15
    elif failure == "section_bounds":
        header[4] = len(body)
    else:
        header.pop()
    with pytest.raises(ValueError):
        reader.read_literals(bytes(body), tuple(header))


def test_literal_tag_requires_string_kind_unresolved_bit_and_bounded_index():
    view = reader.LiteralView(b"", (), ("first", "second"), {})
    assert view.encoded_literal(0xA0000003) == (1, "second")
    for tag in (-1, True, 2**32, 0xC0000001, 0xA0000002, 0xA0000005):
        with pytest.raises(ValueError):
            view.encoded_literal(tag)


def elf_fixture():
    body = bytearray(0x200)
    struct.pack_into("<16sHHIQQQIHHHHHH", body, 0, b"\x7fELF\x02\x01" + bytes(10),
                     3, 183, 1, 0, 64, 0, 0, 64, 56, 1, 0, 0, 0)
    struct.pack_into("<II6Q", body, 64, 1, 4, 0x100, 0x1000, 0, 0x10, 0x20, 0x1000)
    body[0x100:0x110] = b"0123456789abcdef"
    return body


def test_native_reader_refuses_zero_filled_memory_and_ambiguous_or_truncated_mappings():
    body = elf_fixture()
    assert reader.file_backed_bytes(bytes(body), 0x1004, 4) == b"4567"
    with pytest.raises(ValueError, match="file-backed"):
        reader.file_backed_bytes(bytes(body), 0x1010, 8)
    struct.pack_into("<H", body, 56, 2)
    body[120:176] = body[64:120]
    with pytest.raises(ValueError, match="unique"):
        reader.file_backed_bytes(bytes(body), 0x1000, 4)
    with pytest.raises(ValueError, match="ELF"):
        reader.file_backed_bytes(bytes(body[:100]), 0x1000, 4)


def test_fingerprints_are_checked_before_interpreting_any_library_address(monkeypatch):
    with pytest.raises(ValueError, match="fingerprint"):
        reader.decode_frozen(b"authored metadata", b"authored library")
    monkeypatch.setattr(reader, "METADATA_HASH", hashlib.sha256(b"authored metadata").hexdigest())
    with pytest.raises(ValueError, match="fingerprint"):
        reader.decode_frozen(b"authored metadata", b"different library")


def test_seed_reader_checks_opcode_destination_and_halfword_shift():
    body = elf_fixture()
    struct.pack_into("<I", body, 0x100, 0x52800002 | (0x1234 << 5))
    assert reader._seed_half(bytes(body), 0x1000, 0x52800002) == 0x1234
    struct.pack_into("<I", body, 0x100, 0x52800003 | (0x1234 << 5))
    with pytest.raises(ValueError, match="instructions"):
        reader._seed_half(bytes(body), 0x1000, 0x52800002)


@pytest.fixture
def cli_files(tmp_path, monkeypatch):
    monkeypatch.setattr(reader, "ROOT", tmp_path)
    metadata, library = tmp_path / "metadata.dat", tmp_path / "library.so"
    metadata.write_bytes(b"authored metadata")
    library.write_bytes(b"authored library")
    return tmp_path, ["--metadata", str(metadata), "--library", str(library)]


def test_cli_fingerprint_failure_creates_no_output_directory(cli_files):
    root, args = cli_files
    with pytest.raises(SystemExit) as error:
        reader.main([*args, "--output", str(root / ".cache/new/report.json")])
    assert error.value.code == 2 and not (root / ".cache").exists()


def test_cli_is_read_only_by_default_and_cannot_overwrite_or_escape_cache(cli_files, monkeypatch, capsys):
    root, args = cli_files
    result = reader.LiteralView(b"private derived bytes", (), ("fixture/choice",), {"literal_count": 1})
    monkeypatch.setattr(reader, "decode_frozen", lambda *_: result)
    assert reader.main([*args, "--literal", "0"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["selected_literals"] == [{"index": 0, "value": "fixture/choice"}]
    assert not (root / ".cache").exists()
    output = root / ".cache/new/report.json"
    assert reader.main([*args, "--output", str(output)]) == 0
    prior = output.read_bytes()
    for path in (output, root / "outside-cache.json", root.parent / "outside-workspace.json"):
        with pytest.raises(SystemExit) as error:
            reader.main([*args, "--output", str(path)])
        assert error.value.code == 2
    with pytest.raises(SystemExit) as error:
        reader.main([*args, "--literal", "-1", "--output", str(root / ".cache/invalid/report.json")])
    assert error.value.code == 2 and not (root / ".cache/invalid").exists()
    assert output.read_bytes() == prior
    assert (root / "metadata.dat").read_bytes() == b"authored metadata"
    assert (root / "library.so").read_bytes() == b"authored library"
