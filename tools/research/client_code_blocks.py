"""Read-only regular-block transform recovered from the frozen protection library.

REA of libtprt FUN_00235fb0 supplies this operation. Its caller must separately
establish the region, seed and format. This helper neither handles the AES
prefix nor selects ELF sections, detects keys, loads libraries or reads a game
process. Independent captured pages validate only their recorded profile.
"""

BLOCK_BYTES = 0x10000
PROTECTED_BYTES = 0x4000
GROUP_BLOCKS = 8
MAX_REGION_BYTES = 128 * 1024 * 1024  # Local offline-research budget.


def decode_regular_blocks(source: bytes, seed: int, permutation: int = 0) -> bytes:
    """Return transformed bytes; a nonzero word maps source chunks to destinations.

    Only complete groups of eight full blocks are shuffled. Remaining full
    blocks are XORed in place; every byte of a partial final block is XORed.
    Invalid permutations are rejected before allocating the output rather than
    reproducing the native helper's unchecked destination writes.
    """
    if type(source) is not bytes or len(source) > MAX_REGION_BYTES:
        raise ValueError("Expected immutable bytes within the research budget")
    if any(type(n) is not int or not 0 <= n <= 0xFFFFFFFF for n in (seed, permutation)):
        raise ValueError("Transform parameters must be unsigned 32-bit integers")
    order = tuple(permutation >> shift & 15 for shift in range(28, -1, -4))
    if permutation and sorted(order) != list(range(GROUP_BLOCKS)):
        raise ValueError("Permutation must contain each destination from zero through seven")

    translation = bytes(n ^ ((seed >> 16 & 255) or 0x87) for n in range(256))
    view = bytearray(source)
    full_blocks, tail = divmod(len(source), BLOCK_BYTES)
    for block in range(full_blocks):
        start = block * BLOCK_BYTES
        view[start:start + PROTECTED_BYTES] = source[start:start + PROTECTED_BYTES].translate(translation)
    if permutation:
        for group in range(full_blocks // GROUP_BLOCKS):
            start = group * GROUP_BLOCKS * BLOCK_BYTES
            # Always read original source chunks. In-place moves can overwrite
            # a later source and silently duplicate another block's code.
            for index, destination in enumerate(order):
                origin = start + index * BLOCK_BYTES
                target = start + destination * BLOCK_BYTES
                view[target:target + PROTECTED_BYTES] = source[origin:origin + PROTECTED_BYTES].translate(
                    translation)
    if tail:
        start = full_blocks * BLOCK_BYTES
        view[start:] = source[start:].translate(translation)
    return bytes(view)
