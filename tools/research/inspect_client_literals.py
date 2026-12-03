"""Read managed literals from the pinned client's local files, without loading it.

REA of this exact protection library supplies the file transform, not a guessed
route dictionary. Derived official data stays private; this tool writes only an
explicitly requested summary into a new workspace-cache file. It is not loaded
by the server, and it does not modify the existing metadata readers or index.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
from dataclasses import dataclass
from pathlib import Path

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

if __package__:
    from .client_metadata_pages import METADATA_HASH
else:
    from client_metadata_pages import METADATA_HASH

ROOT = Path(__file__).resolve().parents[2]
PROTECTION_HASH = "29e7f0ffc2544370e1160bacfdfe33c5d942607c30c39a6edda299c9e1d11f8a"
MAX_METADATA_BYTES = 64 * 1024 * 1024


def transform_pages(blob: bytes, seed: int, key: bytes, iv: bytes) -> bytes:
    """Reproduce the observed file transform on a copy, with bounded inputs."""
    if not 8 <= len(blob) <= MAX_METADATA_BYTES:
        raise ValueError("Metadata length is outside the validated reader bounds")
    if type(seed) is not int or not 0 <= seed <= 0xFFFFFFFF or len(key) != 16 or len(iv) != 16:
        raise ValueError("Invalid file-transform parameters")
    view = bytearray(blob)
    translation = bytes(value ^ ((seed >> 16 & 255) or 0x87) for value in range(256))

    def xor(start: int, end: int) -> None:
        view[start:end] = bytes(view[start:end]).translate(translation)

    if len(view) < 0x100000:
        xor(8, len(view))
    else:
        xor(8, 0x1000)
        # The wrapper creates a fresh CBC context for every 2 KiB chunk. One
        # continuous CBC context silently corrupts the first block of chunks 2-8.
        for start in range(0x1000, 0x5000, 0x800):
            decoder = Cipher(algorithms.AES(key), modes.CBC(iv)).decryptor()
            view[start:start + 0x800] = decoder.update(blob[start:start + 0x800]) + decoder.finalize()
        cursor = 0x11000
        while cursor + 0x10000 <= len(view):
            xor(cursor, cursor + 0x4000)
            cursor += 0x10000
        xor(cursor, len(view))
    return bytes(view)


def read_literals(view: bytes, header: tuple[int, ...]) -> tuple[tuple[str, ...], int]:
    """Check the entire table, including its zero-filled 4-byte alignment tail."""
    if len(header) != 64 or any(type(word) is not int or not 0 <= word <= 0xFFFFFFFF for word in header):
        raise ValueError("Invalid metadata section header")
    definitions, definition_bytes, heap, heap_bytes = header[2:6]
    if (definitions < 256 or definition_bytes % 8 or definitions + definition_bytes > heap or
            heap + heap_bytes > len(view)):
        raise ValueError("Literal sections have invalid bounds or stride")
    values, expected = [], 0
    for position in range(definitions, definitions + definition_bytes, 8):
        length, offset = struct.unpack_from("<II", view, position)
        if offset != expected or offset + length > heap_bytes:
            raise ValueError("Literal definitions have invalid bounds or are not contiguous")
        try:
            values.append(view[heap + offset:heap + offset + length].decode("utf-8"))
        except UnicodeDecodeError as error:
            raise ValueError("Literal data is not valid UTF-8") from error
        expected = offset + length
    padding = view[heap + expected:heap + heap_bytes]
    if (expected + 3) & ~3 != heap_bytes or len(padding) >= 4 or padding != bytes(len(padding)):
        raise ValueError("Literal heap alignment padding differs")
    return tuple(values), len(padding)


def file_backed_bytes(elf: bytes, rva: int, size: int) -> bytes:
    """Map only file-backed ARM64 ELF segments; never load a native library."""
    if len(elf) < 64 or type(rva) is not int or type(size) is not int or rva < 0 or size <= 0:
        raise ValueError("Invalid ELF read")
    header = struct.unpack_from("<16sHHIQQQIHHHHHH", elf)
    if (header[0][:6] != b"\x7fELF\x02\x01" or header[1:3] != (3, 183) or
            header[9] != 56 or header[5] + header[9] * header[10] > len(elf)):
        raise ValueError("Expected a bounded little-endian ARM64 shared ELF")
    matches = []
    for index in range(header[10]):
        part = struct.unpack_from("<II6Q", elf, header[5] + index * header[9])
        if part[0] == 1 and part[3] <= rva and rva + size <= part[3] + part[5]:
            start = part[2] + rva - part[3]
            if start + size > len(elf):
                raise ValueError("ELF segment extends beyond the file")
            matches.append(elf[start:start + size])
    if len(matches) != 1:
        raise ValueError("Native address has no unique file-backed ELF mapping")
    return matches[0]


def _seed_half(elf: bytes, rva: int, opcode: int) -> int:
    instruction, = struct.unpack("<I", file_backed_bytes(elf, rva, 4))
    # Preserve the opcode, W2 destination and shift. Only the 16-bit immediate
    # varies in this extraction; the full library fingerprint is checked first.
    if instruction & ~0x1FFFE0 != opcode:
        raise ValueError("Frozen metadata seed instructions differ")
    return instruction >> 5 & 0xFFFF


@dataclass(frozen=True)
class LiteralView:
    data: bytes
    header: tuple[int, ...]
    literals: tuple[str, ...]
    summary: dict

    def encoded_literal(self, tag: int) -> tuple[int, str]:
        if type(tag) is not int or not 0 <= tag <= 0xFFFFFFFF or tag >> 29 != 5 or tag & 1 != 1:
            raise ValueError("Not an unresolved managed-string literal tag")
        index = (tag & 0x1FFFFFFF) >> 1
        if index >= len(self.literals):
            raise ValueError("Managed-string literal index is out of bounds")
        return index, self.literals[index]


def decode_frozen(metadata: bytes, protection_library: bytes) -> LiteralView:
    metadata_hash = hashlib.sha256(metadata).hexdigest()
    library_hash = hashlib.sha256(protection_library).hexdigest()
    if metadata_hash != METADATA_HASH or library_hash != PROTECTION_HASH:
        raise ValueError("Input fingerprint differs; validate a new compatibility profile first")
    if struct.unpack_from("<I", metadata)[0] != 0x12724394:
        raise ValueError("Frozen metadata file marker differs")
    seed = (_seed_half(protection_library, 0x132524, 0x52800002) |
            _seed_half(protection_library, 0x132530, 0x72A00002) << 16)
    fmt = file_backed_bytes(protection_library, 0x169DCD, 9)
    if fmt != b"%08x%08x\0":
        raise ValueError("Frozen metadata key format differs")
    key = f"{seed:08x}{seed:08x}".encode("ascii")
    iv = file_backed_bytes(protection_library, 0x16A780, 16)
    view = transform_pages(metadata, seed, key, iv)
    header = struct.unpack_from("<64I", view)
    # Magic/version words are protected separately and are not version claims.
    for offset, size in zip(header[2::2], header[3::2]):
        if size and (offset < 256 or offset + size > len(view)):
            raise ValueError("Decoded metadata section bounds differ")
    literals, padding = read_literals(view, header)
    if len(literals) != 36250 or view[:8] != metadata[:8]:
        raise ValueError("Frozen literal count or preserved header differs")
    summary = {
        "metadata_sha256": metadata_hash, "protection_library_sha256": library_hash,
        "derived_view_sha256": hashlib.sha256(view).hexdigest(), "literal_count": len(literals),
        "literal_heap_alignment_padding": padding, "all_literals_bounded_contiguous_utf8": True,
        "header_first_eight_bytes_preserved": True, "offline_read_only": True,
    }
    return LiteralView(view, header, literals, summary)


def _workspace_path(value: Path, *, cache_only: bool = False) -> Path:
    path = value.resolve()
    boundary = (ROOT / ".cache").resolve() if cache_only else ROOT
    if not path.is_relative_to(boundary):
        raise ValueError("Research paths must stay inside the workspace" + (" cache" if cache_only else ""))
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--metadata", type=Path, default=ROOT / "data/research/cached-global-metadata.dat")
    parser.add_argument("--library", type=Path, required=True, help="Local frozen libtprt.so; never executed")
    parser.add_argument("--literal", type=int, action="append", default=[], help="One literal index to display")
    parser.add_argument("--output", type=Path, help="Optional new JSON summary file under .cache")
    args = parser.parse_args(argv)
    try:
        metadata_path, library_path = _workspace_path(args.metadata), _workspace_path(args.library)
        output = _workspace_path(args.output, cache_only=True) if args.output else None
        if output and output.exists():
            raise ValueError("Output already exists; use a new checkpoint filename")
        result = decode_frozen(metadata_path.read_bytes(), library_path.read_bytes())
        if any(index < 0 or index >= len(result.literals) for index in args.literal):
            raise ValueError("Selected literal index is out of bounds")
        report = dict(result.summary, selected_literals=[
            {"index": index, "value": result.literals[index]} for index in args.literal])
        text = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
        if output:
            output.parent.mkdir(parents=True, exist_ok=True)
            with output.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(text)
        print(text, end="")
        return 0
    except (OSError, ValueError) as error:
        parser.exit(2, f"Literal inspection failed: {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
