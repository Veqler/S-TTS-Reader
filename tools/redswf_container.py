"""Strict local panel_overlay CR2W v164 payload replacement; no game writes."""
from __future__ import annotations
import struct
import zlib


def u32(data, offset):
    return struct.unpack_from("<I", data, offset)[0]


def header_crc(data):
    header = bytearray(data[:160])
    struct.pack_into("<I", header, 32, 0xDEADBEEF)
    return zlib.crc32(header)


def inspect(data: bytes):
    if data[:4] != b"CR2W" or u32(data, 4) != 164:
        raise ValueError("Only observed CR2W v164 supported")
    if u32(data, 24) != len(data) or u32(data, 28) != len(data):
        raise ValueError("Unsupported external buffers or size")
    if u32(data, 32) != header_crc(data):
        raise ValueError("Header CRC mismatch")
    table, count, crc = struct.unpack_from("<III", data, 88)
    if count < 2 or table + count * 24 > len(data):
        raise ValueError("Expected resource plus texture exports")
    if zlib.crc32(data[table:table + count * 24]) != crc:
        raise ValueError("Export table CRC mismatch")
    exports = []
    for index in range(count):
        record = table + index * 24
        kind, flags, parent, size, offset, template, checksum = struct.unpack_from("<HHIIIII", data, record)
        if offset + size > len(data) or zlib.crc32(data[offset:offset + size]) != checksum:
            raise ValueError("Export bounds/CRC mismatch")
        exports.append((record, kind, size, offset))
    first = exports[0]
    if first[1] != 1 or any(e[1] not in (6, 9) for e in exports[1:]):
        raise ValueError("Unexpected resource/texture types")
    for a, b in zip(exports, exports[1:]):
        if a[3] + a[2] != b[3]:
            raise ValueError("Non-contiguous exports")
    if exports[-1][3] + exports[-1][2] != len(data):
        raise ValueError("Unexpected trailing container data")
    resource_start, resource_end = first[3], first[3] + first[2]
    gfx_start = data.find(b"CFX", resource_start, resource_end)
    if gfx_start < resource_start + 4:
        raise ValueError("CFX payload not found")
    gfx_size = u32(data, gfx_start - 4)
    swf_size_pos = gfx_start + gfx_size
    if swf_size_pos + 12 > resource_end:
        raise ValueError("CFX length out of bounds")
    swf_start, swf_size = swf_size_pos + 4, u32(data, swf_size_pos)
    if data[swf_start:swf_start + 3] != b"CWS" or swf_start + swf_size != resource_end:
        raise ValueError("Expected terminal CWS source payload")
    return {"exports": exports, "table": table, "gfx_start": gfx_start,
            "gfx_size": gfx_size, "swf_start": swf_start, "swf_size": swf_size}


def replace_payloads(original: bytes, gfx: bytes, swf: bytes) -> bytes:
    info = inspect(original)
    if gfx[:3] != b"CFX" or swf[:3] != b"CWS":
        raise ValueError("Require compressed CFX and CWS payloads")
    # Validate compression without assuming CFX declared size includes its opaque tail.
    for payload in (gfx, swf):
        dec = zlib.decompressobj()
        dec.decompress(payload[8:])
        if not dec.eof or dec.unused_data:
            raise ValueError("Invalid compressed payload")
    if gfx == original[info["gfx_start"]:info["gfx_start"] + info["gfx_size"]] and swf == original[info["swf_start"]:info["swf_start"] + info["swf_size"]]:
        return original
    old_end = info["swf_start"] + info["swf_size"]
    result = bytearray(original[:info["gfx_start"] - 4] + struct.pack("<I", len(gfx)) + gfx + struct.pack("<I", len(swf)) + swf + original[old_end:])
    delta = len(result) - len(original)
    for index, (record, kind, size, offset) in enumerate(info["exports"]):
        if index == 0:
            size += delta
        else:
            offset += delta
        struct.pack_into("<II", result, record + 8, size, offset)
        struct.pack_into("<I", result, record + 20, zlib.crc32(result[offset:offset + size]))
    struct.pack_into("<II", result, 24, len(result), len(result))
    table = info["table"]
    count = len(info["exports"])
    struct.pack_into("<I", result, 96, zlib.crc32(result[table:table + count * 24]))
    struct.pack_into("<I", result, 32, header_crc(result))
    inspect(result)
    return bytes(result)
