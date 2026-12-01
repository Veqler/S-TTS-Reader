"""Decode the raw LZ4 block in a single-resource REDkit bundle."""

import struct


def decode_lz4(block: bytes, expected: int) -> bytes:
    """Decode a raw LZ4 block, including overlapping matches, with size guards."""
    out = bytearray()
    cursor = 0

    def extended_length(value):
        nonlocal cursor
        if value == 15:
            while True:
                if cursor >= len(block):
                    raise ValueError("truncated LZ4 length")
                extra = block[cursor]
                cursor += 1
                value += extra
                if extra != 255:
                    break
        return value

    while cursor < len(block):
        token = block[cursor]
        cursor += 1
        length = extended_length(token >> 4)
        if cursor + length > len(block) or len(out) + length > expected:
            raise ValueError("invalid LZ4 literal length")
        out.extend(block[cursor:cursor + length])
        cursor += length
        if cursor == len(block):
            break
        if cursor + 2 > len(block):
            raise ValueError("truncated LZ4 match offset")
        offset = struct.unpack_from("<H", block, cursor)[0]
        cursor += 2
        if not 0 < offset <= len(out):
            raise ValueError("invalid LZ4 match offset")
        length = extended_length(token & 15) + 4
        if len(out) + length > expected:
            raise ValueError("LZ4 output exceeds declared length")
        for _ in range(length):
            out.append(out[-offset])
    if len(out) != expected:
        raise ValueError("LZ4 decoded length mismatch")
    return bytes(out)
