"""Replace the ABC in a locally supplied REDSWF container."""

import argparse
import hashlib
import json
import struct
import zlib
from pathlib import Path

from redswf_container import inspect, replace_payloads


def split_tags(raw):
    body = zlib.decompress(raw[8:])
    pos = (5 + 4 * (body[0] >> 3) + 7) // 8 + 4
    header = body[:pos]
    records = []
    while pos < len(body):
        start = pos
        v = struct.unpack_from('<H', body, pos)[0]
        pos += 2
        code, size = v >> 6, v & 63
        if size == 63:
            size = struct.unpack_from('<I', body, pos)[0]
            pos += 4
        payload = body[pos:pos + size]
        assert len(payload) == size
        pos += size
        records.append((code, body[start:pos], payload))
        if code == 0:
            return header, records, body[pos:]
    raise ValueError('Missing End tag')


def build(original: bytes, modified: bytes) -> bytes:
    info = inspect(original)
    gfx = original[info["gfx_start"]:info["gfx_start"] + info["gfx_size"]]
    swf = original[info["swf_start"]:info["swf_start"] + info["swf_size"]]
    gfx_header, gfx_tags, gfx_tail = split_tags(gfx)
    original_abc = [payload for code, _, payload in gfx_tags if code == 82]
    assert original_abc == [payload for code, _, payload in split_tags(swf)[1] if code == 82]
    replacement = [tag for tag in split_tags(modified)[1] if tag[0] == 82]
    assert len(replacement) == len(original_abc) == 1
    new_tags = [replacement[0] if tag[0] == 82 else tag for tag in gfx_tags]
    body = gfx_header + b"".join(tag[1] for tag in new_tags) + gfx_tail
    delta = len(body) - len(zlib.decompress(gfx[8:]))
    new_gfx = gfx[:4] + struct.pack("<I", struct.unpack_from("<I", gfx, 4)[0] + delta) + zlib.compress(body)
    output = replace_payloads(original, new_gfx, modified)
    after = inspect(output)
    for before_export, after_export in zip(info["exports"][1:], after["exports"][1:]):
        assert original[before_export[3]:before_export[3] + before_export[2]] == output[after_export[3]:after_export[3] + after_export[2]]
    assert replace_payloads(output, gfx, swf) == original
    assert [tag for tag in split_tags(new_gfx)[1] if tag[0] != 82] == [tag for tag in gfx_tags if tag[0] != 82]
    return output


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--original", type=Path, required=True)
    parser.add_argument("--swf", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise SystemExit(f"Refusing to overwrite {args.output}")
    original, modified = args.original.read_bytes(), args.swf.read_bytes()
    result = build(original, modified)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(result)
    print(json.dumps({"original": hashlib.sha256(original).hexdigest(), "swf": hashlib.sha256(modified).hexdigest(), "redswf": hashlib.sha256(result).hexdigest(), "textures_unchanged": True, "reverse_roundtrip": True}, indent=2))


if __name__ == "__main__":
    main()
