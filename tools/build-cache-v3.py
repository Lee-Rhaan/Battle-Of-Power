#!/usr/bin/env python3
"""Build-only exact cache identities and conservative qualification dependencies."""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

ASSET_PATH = "native/asset-blobs"
MANIFEST_NAME = "bop-manifest.json"
ROSTER_NAME = "roster-status.json"
SITE_PATH = Path("_site")
NATIVE_PATH = Path("_bop-native")
INVENTORY_PATH = Path("_asset-inventory.json")
VALUE_ASSET_BLOBS = "asset-blobs"
VALUE_EXPANSION = "expansion"
VALUE_PLAN = "plan"
HEX = re.compile(r"[0-9a-f]{64}\Z")
BASELINE = {"pain", "mihawk", "zoro", "luffy", "training"}
MEDIA = {".sff", ".snd", ".png", ".jpg", ".jpeg", ".webp", ".ogg", ".wav", ".mp3"}
REPORTS = {"bop-audio-report.json", "bop-network-report.json", "bop-storage-report.json", "version.txt"}

def digest(data):
    return hashlib.sha256(data).hexdigest()

def filehash(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()

def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()

def read(path):
    return json.loads(path.read_text())

def engine_key(root):
    # Hash the actual patched Go build tree, not the character archive or the
    # Python patcher's source. Include all engine files except the three
    # content-only directories explicitly zipped by upstream build/wasm.sh.
    engine = root / "engine"
    records = []
    for p in sorted(engine.rglob("*")):
        rel = p.relative_to(engine)
        if rel.parts[0] in {"data", "external", "font", ".git"}:
            continue
        if p.is_symlink():
            raise ValueError("Unexpected symlink in engine build inputs: " + str(p))
        if p.is_file():
            records.append([rel.as_posix(), filehash(p)])
    env = dict(os.environ, GOOS="js", GOARCH="wasm", GOEXPERIMENT="arenas")
    go = subprocess.check_output(["go", "env", "-json"], cwd=engine, env=env)
    # Tool locations can vary between runners; preserve compilation-relevant
    # settings rather than transient GOPATH/cache directories.
    g = json.loads(go)
    keys = ("GOVERSION", "GOOS", "GOARCH", "GOEXPERIMENT", "GOFLAGS", "CGO_ENABLED",
            "GOTOOLCHAIN", "GOPROXY", "GOSUMDB", "GOWASM", "GOAMD64")
    return digest(canonical([records, filehash(root / "build/wasm.sh"),
                             {k: g.get(k) for k in keys},
                             filehash(Path("/etc/os-release"))]))

def media_entry(e):
    path = e.get("parent") or e["path"]
    if path.endswith(".boprange"):
        path = path[:-len(".boprange")]
    return Path(path).suffix.lower() in MEDIA

def fighter_groups(manifest):
    return {g["id"]: g for g in manifest["groups"] if g["kind"] == "fighter"}

def partition_entries(manifest, groups):
    owners = {}
    for name, group in groups.items():
        for path in group["paths"]:
            owners.setdefault(path, set()).add(name)
    # Scripts and ambiguous ownership remain shared dependencies.
    shared = []
    scoped = {name: [] for name in groups}
    for entry in manifest["entries"]:
        names = owners.get(entry["path"], owners.get(entry.get("parent"), set()))
        if len(names) == 1 and media_entry(entry):
            scoped[next(iter(names))].append(entry)
        else:
            shared.append(entry)
    return shared, scoped

def shell_identity(web):
    result = []
    for p in sorted(web.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(web)
        if VALUE_ASSET_BLOBS in rel.parts or p.name in REPORTS or p.name == MANIFEST_NAME:
            continue
        result.append([rel.as_posix(), filehash(p)])
    return result

def selected_fighters(job, groups, expansion):
    group = job["group"]
    selected = set(BASELINE)
    if group == VALUE_EXPANSION:
        selected |= expansion
    elif group == "extended":
        selected |= {"shanks", "fujitora"}
    elif group == "universal":
        selected |= {job["fighter"], job["opponent"]} - {""}
    else:
        selected |= set(groups)
    if not {"pain", "mihawk"} <= set(groups) or not (selected - BASELINE) <= set(groups):
        selected = set(groups)
    return sorted(selected & set(groups))

def qualification_plan(site, native, matrix, optimizer, helper):
    manifest = read(native / MANIFEST_NAME)
    status = read(native / ROSTER_NAME)
    groups = fighter_groups(manifest)
    shared, scoped = partition_entries(manifest, groups)
    global_manifest = {k: v for k, v in manifest.items()
                       if k not in {"entries", "total", "buildId", "remoteAssets"}}
    common = [global_manifest, status, shared, shell_identity(native),
              filehash(optimizer), filehash(helper), filehash(site / "index.html"),
              filehash(site / "native/bop-assets.js"), filehash(site / "native/bop-worker.js")]
    expansion = {r["id"] for r in status.get(VALUE_EXPANSION, []) if r.get("wave") == "one-piece-01"}
    for job in matrix["include"]:
        selected = selected_fighters(job, groups, expansion)
        job["dependency"] = digest(canonical([common, job, [(name, scoped[name]) for name in selected]]))
        job["dependencies"] = ",".join(selected)
    return matrix

def navigation_assets(site, out):
    # The full site is already validated. Supply the independent browser
    # runner with every non-block asset and only the large archives it opens.
    manifest = read(site / "native" / MANIFEST_NAME)
    entries = manifest["entries"]
    archives = [e for e in entries if e.get("ranges")]
    keep = set()
    if archives:
        smallest = min(archives, key=lambda e: e["rangeBytes"])
        retry = next((e for e in archives if len({r["sha"] for r in e["ranges"]}) > 1), smallest)
        keep.update((smallest["path"], retry["path"]))
    fighters = [g for g in manifest["groups"] if g["kind"] == "fighter"]
    for g in fighters:
        if g in fighters[:2] or g["id"] in BASELINE:
            keep.update(g["paths"])
    skip = {e["sha"] for e in entries if e.get("parent") and e["parent"] not in keep}
    # The same SHA can be used by more than one fighter.
    skip.difference_update(e["sha"] for e in entries if not e.get("parent") or e["parent"] in keep)
    skip.discard(manifest["engine"]["gzipSha"])
    for pack in [manifest.get("corepack"), *manifest.get("scriptpacks", {}).values()]:
        if pack:
            skip.discard(pack["sha"])
    if any(not HEX.fullmatch(h) for h in skip):
        raise ValueError("Invalid navigation exclusion")
    out.write_text("".join(f"_site/{ASSET_PATH}/{h}.bin\n" for h in sorted(skip)))


def inventory(site, out):
    blobs = site / ASSET_PATH
    records = {}
    for p in sorted(blobs.iterdir()):
        h = p.stem
        if p.suffix != ".bin" or not HEX.fullmatch(h) or not p.is_file() or p.is_symlink():
            raise ValueError("Unexpected asset file: " + str(p))
        records[p.name] = p.stat().st_size
    if not records:
        raise ValueError("Empty asset inventory")
    out.write_bytes(canonical(records))

def restore(site, native, inventory_path):
    # A hit must be byte-identical to the immutable build handoff. Fall back
    # to the original full artifact if anything is missing or corrupt.
    expected = read(inventory_path)
    source = native / VALUE_ASSET_BLOBS
    target = site / ASSET_PATH
    if not isinstance(expected, dict) or not expected:
        raise ValueError("Invalid asset inventory")
    for directory in (site, native, source, target.parent, target):
        if directory.is_symlink():
            raise ValueError("Symlink not allowed in asset restore")
    with tempfile.TemporaryDirectory(prefix=".bop-restore-", dir=target.parent) as tmp:
        staging = Path(tmp) / "blobs"
        staging.mkdir()
        for name, size in expected.items():
            if not re.fullmatch(r"[0-9a-f]{64}\.bin", name) or (not isinstance(size, int) or isinstance(size, bool)) or size < 0:
                raise ValueError("Invalid asset inventory")
            h = name[:-4]
            src = source / name
            if src.is_symlink() or src.stat().st_size != size or filehash(src) != h:
                raise ValueError("Invalid cached asset: " + name)
            shutil.copyfile(src, staging / name)
        if target.exists():
            shutil.rmtree(target)
        staging.rename(target)
    print("Verified exact cached blobs:", len(expected), "bytes:", sum(expected.values()))

def selftest():
    assert media_entry({"path":"chars/a/a.sff.bopblock/000001","parent":"chars/a/a.sff"})
    assert media_entry({"path":"chars/a/a.sff.boprange"})
    assert not media_entry({"path":"chars/a/a.cns"})
    # Use an owner-only temporary directory inside the checked-out workspace,
    # not the operating system's shared temporary location.
    with tempfile.TemporaryDirectory(prefix=".bop-cache-test-", dir=Path.cwd()) as t:
        root = Path(t)
        site = root / "site"
        native = root / "native"
        (site / ASSET_PATH).mkdir(parents=True)
        (native / VALUE_ASSET_BLOBS).mkdir(parents=True)
        data = b"exact cache test"
        name = digest(data) + ".bin"
        (site / ASSET_PATH / name).write_bytes(data)
        (native / VALUE_ASSET_BLOBS / name).write_bytes(data)
        inv = root / "inventory.json"
        inventory(site, inv)
        restore(site, native, inv)
        assert (site / ASSET_PATH / name).read_bytes() == data
        (native / VALUE_ASSET_BLOBS / name).write_bytes(b"x" * len(data))
        try:
            restore(site, native, inv)
        except ValueError:
            pass
        else:
            raise AssertionError("Corrupt cache accepted")
        assert (site / ASSET_PATH / name).read_bytes() == data
        for unsafe in ("../escape.bin", "/" + "escape.bin", "..\\escape.bin"):
            inv.write_bytes(canonical({unsafe: len(data)}))
            try:
                restore(site, native, inv)
            except ValueError:
                pass
            else:
                raise AssertionError("Traversal accepted")
        # Fixture: unrelated media changes must not invalidate a targeted
        # shard; target media, shared scripts and engine changes must.
        groups = [{"id": n, "kind": "fighter", "paths": ["chars/"+n+"/x.sff"]}
                  for n in ("pain","mihawk","a","b")]
        entries = [{"path": g["paths"][0], "sha": digest(g["id"].encode())} for g in groups]
        entries.append({"path":"chars/b/shared.cns","sha":digest(b"code")})
        m = {"groups":groups,"entries":entries,"engine":{"sha":digest(b"engine")}}
        (native / MANIFEST_NAME).write_bytes(canonical(m))
        (native / ROSTER_NAME).write_bytes(canonical({VALUE_EXPANSION: []}))
        (site / "index.html").write_text("index")
        for n in ("bop-assets.js","bop-worker.js"):
            (site / "native" / n).write_text(n)
        def key():
            (native / MANIFEST_NAME).write_bytes(canonical(m))
            matrix = {"include":[{"name":"test","group":"universal","fighter":"a","opponent":""}]}
            return qualification_plan(site,native,matrix,Path(__file__),Path(__file__))["include"][0]["dependency"]
        first = key()
        entries[3]["sha"] = digest(b"new b media")
        assert key() == first
        entries[2]["sha"] = digest(b"new a media")
        second = key()
        assert second != first
        entries[4]["sha"] = digest(b"new shared code")
        third = key()
        assert third != second
        m["engine"]["sha"] = digest(b"new engine")
        assert key() != third
    print("Build cache and dependency self-tests passed")

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["engine-key",VALUE_PLAN,"inventory","restore","navigation","selftest"])
    p.add_argument("matrix", nargs="?")
    a = p.parse_args()
    # CLI actions select only fixed repository-local paths. No caller-supplied
    # filesystem path is accepted, including for recursive deletion or writes.
    if a.action != VALUE_PLAN and a.matrix is not None:
        p.error("This action does not accept arguments")
    if a.action == "engine-key":
        print(engine_key(Path("_fiiight")))
    elif a.action == VALUE_PLAN:
        if a.matrix is None:
            p.error("plan requires a JSON matrix")
        print(json.dumps(qualification_plan(SITE_PATH, NATIVE_PATH,
                        json.loads(a.matrix), Path("tools/optimize-native.py"),
                        Path(__file__)), separators=(",",":")))
    elif a.action == "navigation":
        navigation_assets(SITE_PATH, Path("_navigation-excludes"))
    elif a.action == "inventory":
        inventory(SITE_PATH, INVENTORY_PATH)
    elif a.action == "restore":
        restore(SITE_PATH, NATIVE_PATH, INVENTORY_PATH)
    else:
        selftest()
