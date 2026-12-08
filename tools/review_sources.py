"""Verify the Nexus release and reconstruct its mod sources from local inputs."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import zipfile
import zlib

from bundle_lz4 import decode_lz4
from redswf_container import inspect as inspect_redswf


ROOT = Path(__file__).resolve().parents[1]
edition = os.environ.get("STTS_SOURCE_EDITION")
if edition not in (None, "IT-PL"):
    raise ValueError(f"Unknown source edition: {edition}")
record_root = ROOT / "editions" / edition if edition else ROOT
RELEASE = json.loads((record_root / "release-source.json").read_text(encoding="utf-8"))


def exact_source(member):
    override = RELEASE.get("source_overrides", {}).get(member)
    return ROOT / override if override else ROOT / "payload" / member


def sha(data):
    return hashlib.sha256(data).hexdigest()


def file_sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def patches():
    for name in RELEASE["patches"]:
        yield json.loads((ROOT / name).read_text(encoding="utf-8"))


def require_sha(data, expected, label):
    if sha(data) != expected:
        raise ValueError(f"SHA-256 mismatch for {label}")


def unpack_bundle(data, resource):
    if len(data) < 336:
        raise ValueError("Bundle header is incomplete")
    magic, _, _, table_size, version = struct.unpack_from("<8sIIIH", data)
    if (magic, table_size, version) != (b"POTATO70", 304, 5):
        raise ValueError("Expected a single-resource POTATO70 v5 bundle")
    name = data[32:288].split(b"\0", 1)[0].decode("ascii").replace("\\", "/")
    if name != resource:
        raise ValueError(f"Unexpected resource {name}")
    offset, size, packed, _, method = struct.unpack_from("<QIIII", data, 304)
    if offset < 336 or offset + packed > len(data):
        raise ValueError("Bundle payload falls outside the file")
    block = data[offset:offset + packed]
    if method in (4, 5):
        return decode_lz4(block, size), packed
    if method == 0 and size == packed:
        return block, packed
    raise ValueError(f"Unsupported bundle compression {method}")


def get_swf(redswf):
    info = inspect_redswf(redswf)
    start = info["swf_start"]
    return redswf[start:start + info["swf_size"]]


def load_reference(path):
    digest = file_sha(path)
    for record in RELEASE["archives"].values():
        if digest == record["sha256"] and path.stat().st_size == record["size"]:
            return zipfile.ZipFile(path), record
    raise ValueError("ZIP SHA-256 does not match any release edition")


def edition_config(record):
    return ROOT / "editions" / record["edition"] / "reader" / "config.json"


def reference_icon(release):
    # Recover the artwork locally from the exact distributed binary.
    case = next(patch for patch in patches() if patch.get("class", "").endswith("GlossaryBestiaryMenu"))
    redswf, _ = unpack_bundle(release.read(case["release_bundle"]), case["resource"])
    swf = get_swf(redswf)
    body = zlib.decompress(swf[8:])
    for match in re.finditer(rb"89504e470d0a1a0a[0-9a-f]{200,}", body):
        png = bytes.fromhex(match.group().decode("ascii"))
        if sha(png) == RELEASE["icon_sha256"]:
            return png
    raise ValueError("Expected search icon was not found in the reference ZIP")


def verify(release_path):
    archive, record = load_reference(release_path)
    with archive as release:
        manifest = json.loads(release.read("release-manifest.json"))
        if (manifest["version"], manifest["language_pack"]) != (
            RELEASE["release_version"], record["language_pack"]
        ):
            raise ValueError("Release version or language pack mismatch")
        require_sha(release.read("reader/config.json"), record["config_sha256"], "release edition config")
        require_sha(edition_config(record).read_bytes(), record["config_sha256"], "source edition config")
        for member, digest in RELEASE["exact_sources"].items():
            require_sha(release.read(member), digest, member)
            require_sha(exact_source(member).read_bytes(), digest, f"source {member}")
        for patch in patches():
            if "release_member" in patch:
                member = patch["release_member"]
                require_sha(release.read(member), patch["result_sha256"], member)
            else:
                member = patch["release_bundle"]
                bundle = release.read(member)
                require_sha(bundle, patch["release_bundle_sha256"], member)
                metadata = Path(member).with_name("metadata.store").as_posix()
                require_sha(release.read(metadata), patch["release_metadata_sha256"], metadata)
                redswf, _ = unpack_bundle(bundle, patch["resource"])
                require_sha(get_swf(redswf), patch["release_swf_sha256"], patch["resource"])
        reference_icon(release)
    print(f"Verified {record['edition']}, {len(RELEASE['exact_sources'])} shared source files "
          "and all eight game packages.")


def apply_patch(patch, base, icon):
    original = base.decode("utf-8-sig").splitlines()
    require_sha("\n".join(original).encode(), patch["baseline_lines_sha256"], patch.get("base", patch.get("base_export")))
    lines = []
    pos = 0
    for edit in patch["edits"]:
        start, end = edit["start"], edit["end"]
        if not pos <= start <= end <= len(original):
            raise ValueError("Unsorted patch or invalid source range")
        lines.extend(original[pos:start])
        for line in edit["lines"]:
            if isinstance(line, str):
                lines.append(line)
            elif "line" in line:
                lines.append(line["indent"] + original[line["line"]].strip() + line["tail"])
            else:
                require_sha(icon, line["png_sha256"], "search icon")
                lines.append(line["before"] + icon.hex() + line["after"])
        pos = end
    lines.extend(original[pos:])
    newline = {"CRLF": "\r\n", "LF": "\n"}[patch["newline"]]
    result = newline.join(lines)
    if patch["trailing_newline"]:
        result += newline
    return result.encode(patch["encoding"])


def materialize(args):
    archive, record = load_reference(args.release)
    with archive as release:
        icon = reference_icon(release)
        results = []
        for patch in patches():
            if "base" in patch:
                base = args.game / patch["base"]
            else:
                base = args.exports / Path(patch["base_export"]).relative_to("baseline-ui")
            result = apply_patch(patch, base.read_bytes(), icon)
            require_sha(result, patch["result_sha256"], patch["output"])
            results.append((patch["output"], result))
    args.output.mkdir()
    for member in RELEASE["exact_sources"]:
        target = args.output / "payload" / member
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(exact_source(member), target)
    config = edition_config(record).read_bytes()
    require_sha(config, record["config_sha256"], "source edition config")
    (args.output / "payload/reader/config.json").write_bytes(config)
    for name, result in results:
        target = args.output / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(result)
    print(f"Reconstructed and SHA-256-verified {len(results)} override sources in {args.output}")


def check_bundle(args):
    data = args.bundle.read_bytes()
    redswf, packed = unpack_bundle(data, args.resource)
    if redswf != args.redswf.read_bytes():
        raise ValueError("Bundle payload differs from the prepared REDSWF")
    metadata = args.metadata.read_bytes()
    if (
        metadata[:8] != b"\x03VTM\x07\0\0\0"
        or int.from_bytes(metadata[16:19], "little") != len(metadata) + 3
        or struct.unpack_from("<II", metadata, 8) != (packed, len(redswf))
        or args.resource.replace("/", "\\").encode("ascii") + b"\0" not in metadata
    ):
        raise ValueError("Metadata does not match the bundle")
    print("Verified the bundle payload and metadata")


def stage(args):
    # Keep every untouched original release file, including its dependency notices.
    # A rebuilt UI has new digests, so regenerate both inventories in the new tree.
    archive, record = load_reference(args.release)
    with archive as release:
        manifest = json.loads(release.read("release-manifest.json"))
        output = args.output
        output.mkdir()
        release.extractall(output)
    for member in RELEASE["exact_sources"]:
        source = args.build / "payload" / member
        shutil.copyfile(source, output / member)
    config = (args.build / "payload/reader/config.json").read_bytes()
    require_sha(config, record["config_sha256"], "staged edition config")
    (output / "reader/config.json").write_bytes(config)
    game_patches = list(patches())
    for patch in game_patches:
        if "release_member" in patch:
            member = patch["release_member"]
            script = args.build / patch["output"]
            require_sha(script.read_bytes(), patch["result_sha256"], member)
            shutil.copyfile(script, output / member)
    for bundle in {Path(p["release_bundle"]) for p in game_patches if "release_bundle" in p}:
        for name in (bundle, bundle.with_name("metadata.store")):
            shutil.copyfile(args.build / "payload" / name, output / name)
    for name, mapping in manifest["mods"].items():
        for member in mapping:
            mapping[member] = file_sha(output / "mods" / name / member)
    for directory, key in (("reader", "reader"), ("game", "game_files")):
        for member in manifest[key]:
            manifest[key][member] = file_sha(output / directory / member)
    index = output / "FILES_SHA256.json"
    (output / "release-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    files = {path.relative_to(output).as_posix(): file_sha(path)
             for path in sorted(output.rglob("*")) if path.is_file() and path != index}
    index.write_text(json.dumps(files, indent=2) + "\n", encoding="utf-8")
    print(f"Staged a local review build in {output}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    reference = commands.add_parser("verify")
    reference.add_argument("release", type=Path)
    prepare = commands.add_parser("materialize")
    prepare.add_argument("--release", required=True, type=Path)
    prepare.add_argument("--game", required=True, type=Path)
    prepare.add_argument("--exports", required=True, type=Path)
    prepare.add_argument("--output", required=True, type=Path)
    bundle = commands.add_parser("check-bundle")
    bundle.add_argument("--resource", required=True)
    bundle.add_argument("--bundle", required=True, type=Path)
    bundle.add_argument("--metadata", required=True, type=Path)
    bundle.add_argument("--redswf", required=True, type=Path)
    layout = commands.add_parser("stage")
    layout.add_argument("--release", required=True, type=Path)
    layout.add_argument("--build", required=True, type=Path)
    layout.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.action == "verify":
        verify(args.release)
    elif args.action == "materialize":
        materialize(args)
    elif args.action == "check-bundle":
        check_bundle(args)
    else:
        stage(args)


if __name__ == "__main__":
    main()
