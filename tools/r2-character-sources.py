#!/usr/bin/env python3
"""Materialize checksum-locked R2 source bundles for the existing roster importer."""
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

LOCK = Path("tools/r2-character-sources.json")
CACHE = Path(".bop-r2-source-cache")
PACKS = Path("mugen-packs")
BUCKET = "bop-character-sources"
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
    if not isinstance(row, dict) or set(row) != {"key", "size", "sha256"}:
        raise ValueError("Invalid R2 source entry")
    if not isinstance(row["key"], str) or not KEY_PATTERN.fullmatch(row["key"]):
        raise ValueError("Invalid R2 object key")
    if type(row["size"]) is not int or not 0 < row["size"] <= MAX_BUNDLE:
        raise ValueError("Invalid R2 object size")
    if not isinstance(row["sha256"], str) or not HASH_PATTERN.fullmatch(row["sha256"]):
        raise ValueError("Invalid R2 source hash")


def read_lock(path):
    obj = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(obj, dict) or obj.get("version") != 1:
        raise ValueError("Invalid R2 lock version")
    rows = obj.get("bundles")
    if not isinstance(rows, list) or len(rows) > 128:
        raise ValueError("Invalid R2 bundle list")
    for row in rows:
        validate_row(row)
    if len({row["key"] for row in rows}) != len(rows):
        raise ValueError("Duplicate R2 object key")
    if len({row["sha256"] for row in rows}) != len(rows):
        raise ValueError("Duplicate R2 source hash")
    return rows


def verified(path, row):
    return (not path.is_symlink() and path.is_file()
            and path.stat().st_size == row["size"]
            and digest(path) == row["sha256"])


def r2_endpoint():
    account = os.environ.get("BOP_R2_SOURCE_ACCOUNT_ID", "")
    if not re.fullmatch(r"[0-9a-fA-F]{32}", account):
        raise ValueError("Set the repository variable BOP_R2_SOURCE_ACCOUNT_ID")
    if not os.environ.get("AWS_ACCESS_KEY_ID") or not os.environ.get("AWS_SECRET_ACCESS_KEY"):
        raise ValueError("Set both read-only BOP_R2_SOURCE GitHub secrets")
    return "https://" + account + ".r2.cloudflarestorage.com"


def download(row, target):
    # The object key, bucket, endpoint and output path are constrained.
    # Credentials are inherited only from the download step environment.
    cli = ["aws", "--no-cli-pager", "--region", "auto", "--endpoint-url", r2_endpoint(),
           "--cli-connect-timeout", "30", "--cli-read-timeout", "120", "s3api"]
    locator = ["--bucket", BUCKET, "--key", row["key"]]
    size = subprocess.run(cli + ["head-object"] + locator + ["--query", "ContentLength", "--output", "text"],
                          check=True, capture_output=True, text=True, timeout=180).stdout.strip()
    if size != str(row["size"]):
        raise ValueError("R2 object size differs from lock: " + row["key"])
    subprocess.run(cli + ["get-object"] + locator + ["--range", "bytes=0-" + str(row["size"] - 1),
                                                     str(target)],
                   check=True, stdout=subprocess.DEVNULL, timeout=900)


def cached_bundle(cache, row, fetch=download):
    target = cache / (row["sha256"] + ".zip")
    if verified(target, row):
        print("R2 source cache hit:", row["key"], flush=True)
        return target
    if target.is_symlink():
        raise ValueError("Unsafe source cache entry")
    # A failed download or wrong checksum cannot become a cache hit.
    with tempfile.TemporaryDirectory(dir=cache) as tmp:
        candidate = Path(tmp) / "bundle.zip"
        fetch(row, candidate)
        if not verified(candidate, row):
            raise ValueError("R2 source SHA-256 or size mismatch: " + row["key"])
        candidate.replace(target)
    print("Verified R2 source:", row["key"], flush=True)
    return target


def member_limit(info):
    name = info.filename
    if (info.is_dir() or stat.S_ISLNK(info.external_attr >> 16)
            or info.flag_bits & 1):
        raise ValueError("Unsupported R2 ZIP member: " + name)
    if MANIFEST_PATTERN.fullmatch(name):
        return MAX_MANIFEST
    if PART_PATTERN.fullmatch(name):
        return MAX_PART
    raise ValueError("Unexpected R2 ZIP member: " + name)


def extract_bundle(archive, staging):
    with zipfile.ZipFile(archive) as bundle:
        infos = bundle.infolist()
        if not 2 <= len(infos) <= 1024:
            raise ValueError("Invalid R2 ZIP entry count")
        if sum(info.file_size for info in infos) > MAX_BUNDLE + MAX_MANIFEST:
            raise ValueError("R2 ZIP expanded size exceeds limit")
        names = set()
        for info in infos:
            limit = member_limit(info)
            if not 0 < info.file_size <= limit or info.filename in names:
                raise ValueError("Invalid or duplicate R2 ZIP member")
            names.add(info.filename)
            output = staging / info.filename
            # Exclusive creation rejects overlap between bundles.
            with bundle.open(info) as src, output.open("xb") as dst:
                shutil.copyfileobj(src, dst)
        if sum(bool(MANIFEST_PATTERN.fullmatch(name)) for name in names) != 1:
            raise ValueError("Each R2 bundle must contain one universal manifest")


def check_destination(source, destination):
    if destination.is_symlink():
        raise ValueError("Unsafe roster destination: " + destination.name)
    if destination.exists():
        if not destination.is_file() or digest(source) != digest(destination):
            raise ValueError("R2 bundle conflicts with existing roster file: " + destination.name)


def materialize(rows, packs, cache, fetch=download):
    if not rows:
        print("No active R2 sources; existing Git roster unchanged", flush=True)
        return
    if packs.is_symlink() or not packs.is_dir() or cache.is_symlink():
        raise ValueError("Unsafe source directory")
    cache.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=packs.parent) as tmp:
        staging = Path(tmp)
        for row in rows:
            extract_bundle(cached_bundle(cache, row, fetch), staging)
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
    return {"key": "test.zip", "size": path.stat().st_size, "sha256": digest(path)}


def require_rejection(action):
    try:
        action()
    except (ValueError, FileExistsError):
        return
    raise AssertionError("Unsafe R2 source accepted")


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
        assert not (root / "escape.part").exists()
    print("R2 source cache, corruption, collision and ZIP traversal selftests passed", flush=True)


if __name__ == "__main__":
    if sys.argv[1:] == ["enabled"]:
        print("true" if read_lock(LOCK) else "false")
    elif sys.argv[1:] == ["materialize"]:
        materialize(read_lock(LOCK), PACKS, CACHE)
    elif sys.argv[1:] == ["selftest"]:
        selftest()
    else:
        raise SystemExit("Usage: r2-character-sources.py enabled|materialize|selftest")
