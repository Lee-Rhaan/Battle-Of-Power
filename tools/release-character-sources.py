#!/usr/bin/env python3
"""Materialize checksum-locked release source bundles for the existing roster importer."""
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile

LOCK = Path("tools/release-character-sources.json")
CACHE = Path(".bop-release-source-cache")
PACKS = Path("mugen-packs")
RELEASE_ROOT = "https://github.com/Lee-Rhaan/Battle-Of-Power/releases/download/"
TAG_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,100}")
MAX_BUNDLE = 300_000_000
MAX_PART = 20 * 1024 * 1024
MAX_MANIFEST = 1024 * 1024
MANIFEST_PATTERN = re.compile(r"universal-[a-z0-9][a-z0-9-]{0,100}\.json")
PART_PATTERN = re.compile(r"[a-z][a-z0-9_]{0,47}-[0-9]{3}\.part")
KEY_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,150}\.zip")
HASH_PATTERN = re.compile(r"[0-9a-f]{64}")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def validate_row(row):
    base = {"tag", "key", "size", "sha256"}
    if not isinstance(row, dict) or set(row) not in (base, base | {"segments"}):
        raise ValueError("Invalid release source entry")
    if not isinstance(row["tag"], str) or not TAG_PATTERN.fullmatch(row["tag"]):
        raise ValueError("Invalid release tag")
    if not isinstance(row["key"], str) or not KEY_PATTERN.fullmatch(row["key"]):
        raise ValueError("Invalid release object key")
    if type(row["size"]) is not int or not 0 < row["size"] <= MAX_BUNDLE:
        raise ValueError("Invalid release object size")
    if not isinstance(row["sha256"], str) or not HASH_PATTERN.fullmatch(row["sha256"]):
        raise ValueError("Invalid release source hash")
    if "segments" in row:
        segments = row["segments"]
        if not isinstance(segments, list) or not 2 <= len(segments) <= 32:
            raise ValueError("Invalid release segment count")
        for part in segments:
            if not isinstance(part, dict) or set(part) != {"key", "size", "sha256", "payloadSize"}:
                raise ValueError("Invalid release segment")
            validate_row(segment_row(row, part))
            if type(part["payloadSize"]) is not int or not 0 < part["payloadSize"] < part["size"]:
                raise ValueError("Invalid release segment payload size")
        if sum(part["payloadSize"] for part in segments) != row["size"]:
            raise ValueError("Release segment payload sizes do not match bundle")
        keys = [row["key"]] + [part["key"] for part in segments]
        hashes = [row["sha256"]] + [part["sha256"] for part in segments]
        if len(set(keys)) != len(keys) or len(set(hashes)) != len(hashes):
            raise ValueError("Duplicate release segment")


def segment_row(row, part):
    return {"tag": row["tag"], "key": part["key"], "size": part["size"], "sha256": part["sha256"]}


def read_lock(path):
    obj = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(obj, dict) or obj.get("version") != 1:
        raise ValueError("Invalid release lock version")
    rows = obj.get("bundles")
    if not isinstance(rows, list) or len(rows) > 128:
        raise ValueError("Invalid release bundle list")
    for row in rows:
        validate_row(row)
    objects = rows + [segment_row(row, part) for row in rows for part in row.get("segments", [])]
    if len({(row["tag"], row["key"]) for row in objects}) != len(objects):
        raise ValueError("Duplicate release object key")
    if len({row["sha256"] for row in objects}) != len(objects):
        raise ValueError("Duplicate release source hash")
    return rows


def verified(path, row):
    return (not path.is_symlink() and path.is_file()
            and path.stat().st_size == row["size"]
            and digest(path) == row["sha256"])


def download(row, target):
    # Fixed public repository, validated path components, HTTPS only.
    # No token, external credentials, shell, or user-provided URL.
    validate_row(row)
    url = RELEASE_ROOT + row["tag"] + "/" + row["key"]
    command = ["curl", "-q", "--fail", "--silent", "--show-error", "--location",
               "--proto", "=https", "--proto-redir", "=https", "--max-redirs", "5",
               "--connect-timeout", "30", "--max-time", "900", "--retry", "2",
               "--retry-max-time", "900", "--max-filesize", str(row["size"]),
               "--output", str(target), "--url", url]
    subprocess.run(command, check=True, timeout=1000)


def reconstruct_bundle(row, candidate, fetch):
    # A multipart asset is a ZIP_STORED wrapper around exactly one raw slice.
    # Never extract wrapper paths, trust a filename supplied by an archive, or
    # cache the reconstructed bundle until its original checksum is verified.
    with candidate.open("xb") as out:
        for index, part in enumerate(row["segments"], 1):
            source = segment_row(row, part)
            wrapper = candidate.parent / ("segment-%03d.zip" % index)
            fetch(source, wrapper)
            if not verified(wrapper, source):
                raise ValueError("Release segment SHA-256 or size mismatch: " + source["key"])
            expected = row["key"] + (".%03d" % index)
            with zipfile.ZipFile(wrapper) as archive:
                infos = archive.infolist()
                if len(infos) != 1:
                    raise ValueError("Expected exactly one release segment member")
                info = infos[0]
                if (info.filename != expected or info.is_dir()
                        or stat.S_ISLNK(info.external_attr >> 16)
                        or info.flag_bits & 1 or info.compress_type != zipfile.ZIP_STORED
                        or info.file_size != part["payloadSize"]
                        or info.compress_size != part["payloadSize"]):
                    raise ValueError("Invalid release segment member: " + expected)
                before = out.tell()
                with archive.open(info) as src:
                    shutil.copyfileobj(src, out, length=1024 * 1024)
                if out.tell() - before != part["payloadSize"]:
                    raise ValueError("Truncated release segment: " + expected)
            wrapper.unlink()


def cached_bundle(cache, row, fetch=download):
    validate_row(row)
    target = cache / (row["sha256"] + ".zip")
    if verified(target, row):
        print("release source cache hit:", row["key"], flush=True)
        return target
    if target.is_symlink():
        raise ValueError("Unsafe source cache entry")
    # A failed download or wrong checksum cannot become a cache hit.
    with tempfile.TemporaryDirectory(dir=cache) as tmp:
        candidate = Path(tmp) / "bundle.zip"
        if "segments" in row:
            reconstruct_bundle(row, candidate, fetch)
        else:
            fetch(row, candidate)
        if not verified(candidate, row):
            raise ValueError("release source SHA-256 or size mismatch: " + row["key"])
        candidate.replace(target)
    print("Verified release source:", row["key"], flush=True)
    return target


def member_limit(info):
    name = info.filename
    if (info.is_dir() or stat.S_ISLNK(info.external_attr >> 16)
            or info.flag_bits & 1):
        raise ValueError("Unsupported release ZIP member: " + name)
    if MANIFEST_PATTERN.fullmatch(name):
        return MAX_MANIFEST
    if PART_PATTERN.fullmatch(name):
        return MAX_PART
    raise ValueError("Unexpected release ZIP member: " + name)


def extract_bundle(archive, staging):
    with zipfile.ZipFile(archive) as bundle:
        infos = bundle.infolist()
        if not 2 <= len(infos) <= 1024:
            raise ValueError("Invalid release ZIP entry count")
        if sum(info.file_size for info in infos) > MAX_BUNDLE + MAX_MANIFEST:
            raise ValueError("release ZIP expanded size exceeds limit")
        names = set()
        for info in infos:
            limit = member_limit(info)
            if not 0 < info.file_size <= limit or info.filename in names:
                raise ValueError("Invalid or duplicate release ZIP member")
            names.add(info.filename)
            output = staging / info.filename
            # Exclusive creation rejects overlap between bundles.
            with bundle.open(info) as src, output.open("xb") as dst:
                shutil.copyfileobj(src, dst)
        if sum(bool(MANIFEST_PATTERN.fullmatch(name)) for name in names) != 1:
            raise ValueError("Each release bundle must contain one universal manifest")


def check_destination(source, destination):
    if destination.is_symlink():
        raise ValueError("Unsafe roster destination: " + destination.name)
    if destination.exists():
        if not destination.is_file() or digest(source) != digest(destination):
            raise ValueError("release bundle conflicts with existing roster file: " + destination.name)


def materialize(rows, packs, cache, fetch=download):
    if not rows:
        print("No active release sources; existing Git roster unchanged", flush=True)
        return
    if packs.is_symlink() or not packs.is_dir() or cache.is_symlink():
        raise ValueError("Unsafe source directory")
    cache.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=packs.parent) as tmp:
        staging = Path(tmp)
        def unpack(row):
            # Stream large expansion containers through a private temporary cache.
            # Its context owns cleanup; never unlink a manifest-derived path.
            if os.environ.get("BOP_STREAM_MEGA_RELEASES") == "1" and re.fullmatch(r"bop-wave[1-4]-v1", row["tag"]):
                with tempfile.TemporaryDirectory(dir=cache) as transient:
                    extract_bundle(cached_bundle(Path(transient), row, fetch), staging)
            else:
                extract_bundle(cached_bundle(cache, row, fetch), staging)
        # Exclusive staging writes still reject overlapping bundle members.
        # Publish nothing until every download and extraction succeeds.
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(unpack, rows))
        files = sorted(staging.iterdir())
        for source in files:
            check_destination(source, packs / source.name)
        for source in files:
            destination = packs / source.name
            if not destination.exists():
                source.replace(destination)
        print("Materialized", len(files), "verified source files", flush=True)
    # Keep only currently locked objects in the cache saved by Actions.
    active = {row["sha256"] + ".zip" for row in rows}
    for old in cache.glob("*.zip"):
        if HASH_PATTERN.fullmatch(old.stem) and old.name not in active:
            old.unlink()


def fixture_archive(path, member="goku-001.part"):
    with zipfile.ZipFile(path, "w") as bundle:
        bundle.writestr("universal-test.json", '{"version":1,"fighters":[]}')
        bundle.writestr(member, b"fixture")
    return {"tag": "fixture-v1", "key": "test.zip", "size": path.stat().st_size, "sha256": digest(path)}


def require_rejection(action):
    try:
        action()
    except (ValueError, FileExistsError):
        return
    raise AssertionError("Unsafe release source accepted")


def multipart_selftest(root):
    packs = root / "multipart-packs"
    packs.mkdir()
    cache = root / "multipart-cache"
    archive = root / "joined.zip"
    row = fixture_archive(archive)
    row["key"] = archive.name
    raw = archive.read_bytes()
    pieces = [raw[:len(raw)//2], raw[len(raw)//2:]]
    row["segments"] = []
    wrappers = {}
    for index, payload in enumerate(pieces, 1):
        key = "wrapper-%d.zip" % index
        wrapper = root / key
        with zipfile.ZipFile(wrapper, "w", compression=zipfile.ZIP_STORED) as z:
            z.writestr(row["key"] + (".%03d" % index), payload)
        wrappers[key] = wrapper
        row["segments"].append({"key": key, "size": wrapper.stat().st_size,
                                "sha256": digest(wrapper), "payloadSize": len(payload)})
    calls = []
    def fetch(source, target):
        calls.append(source["key"])
        shutil.copyfile(wrappers[source["key"]], target)
    lock = root / "multipart-lock.json"
    lock.write_text(json.dumps({"version": 1, "bundles": [row]}))
    assert read_lock(lock) == [row]
    materialize([row], packs, cache, fetch)
    assert (packs / "goku-001.part").read_bytes() == b"fixture"
    assert (cache / (row["sha256"] + ".zip")).read_bytes() == raw
    materialize([row], packs, cache, fetch)
    assert calls == ["wrapper-1.zip", "wrapper-2.zip"]
    # Wrong order must fail despite individually valid wrapper checksums.
    require_rejection(lambda: reconstruct_bundle(
        {**row, "segments": list(reversed(row["segments"]))}, root / "wrong-order.zip", fetch))
    bad = {**row, "sha256": "0" * 64}
    require_rejection(lambda: cached_bundle(cache, bad, fetch))
    assert not (cache / ("0" * 64 + ".zip")).exists()
    # Wrong wrapper digest is rejected before any member can be read.
    bad_segments = [dict(part) for part in row["segments"]]
    bad_segments[0]["sha256"] = "1" * 64
    require_rejection(lambda: reconstruct_bundle(
        {**row, "segments": bad_segments}, root / "wrong-digest.zip", fetch))
    require_rejection(lambda: validate_row({**row, "size": row["size"] + 1}))
    print("multipart release reconstruction, checksum and cache selftests passed", flush=True)


def selftest():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        packs = root / "packs"
        packs.mkdir()
        cache = root / "cache"
        archive = root / "test.zip"
        row = fixture_archive(archive)
        validate_row(row)
        calls = []

        def fake_fetch(_, target):
            calls.append(1)
            shutil.copyfile(archive, target)

        materialize([row], packs, cache, fake_fetch)
        materialize([row], packs, cache, fake_fetch)
        assert len(calls) == 1
        assert (packs / "goku-001.part").read_bytes() == b"fixture"
        (cache / (row["sha256"] + ".zip")).write_bytes(b"corrupt")
        materialize([row], packs, cache, fake_fetch)
        assert len(calls) == 2
        (packs / "goku-001.part").write_bytes(b"conflict")
        require_rejection(lambda: materialize([row], packs, cache, fake_fetch))
        bad = root / "bad.zip"
        bad_row = fixture_archive(bad, "../escape.part")
        require_rejection(lambda: materialize([bad_row], packs, cache,
                                               lambda _, dst: shutil.copyfile(bad, dst)))
        require_rejection(lambda: cached_bundle(cache, {**row, "sha256": "0" * 64}, fake_fetch))
        require_rejection(lambda: validate_row({**row, "key": "../test.zip"}))
        require_rejection(lambda: validate_row({**row, "tag": "../other"}))
        assert not (root / "escape.part").exists()
        multipart_selftest(root)
    print("release source cache, corruption, collision and ZIP traversal selftests passed", flush=True)


if __name__ == "__main__":
    if sys.argv[1:] == ["enabled"]:
        print("true" if read_lock(LOCK) else "false")
    elif sys.argv[1:] == ["materialize"]:
        materialize(read_lock(LOCK), PACKS, CACHE)
    elif sys.argv[1:] == ["selftest"]:
        selftest()
    else:
        raise SystemExit("Usage: release-character-sources.py enabled|materialize|selftest")
