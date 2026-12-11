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

def qualification_plan(site, native, matrix, optimizer, helper):
    web = native
    m = read(web / "bop-manifest.json")
    status = read(web / "roster-status.json")
    groups = {g["id"]: g for g in m["groups"] if g["kind"] == "fighter"}
    owners = {}
    for name, group in groups.items():
        for path in group["paths"]:
            owners.setdefault(path, set()).add(name)
    # All global files and all character scripts are dependencies of every
    # shard: scripts can contain common-state or cross-character references.
    # Only group-owned media is eligible for selective reuse.
    shared = []
    scoped = {name: [] for name in groups}
    for e in m["entries"]:
        names = owners.get(e["path"], owners.get(e.get("parent"), set()))
        if len(names) != 1 or not media_entry(e):
            shared.append(e)
        else:
            scoped[next(iter(names))].append(e)
    # Retain all roster ordering, resource paths and non-media scriptpacks.
    global_manifest = {k: v for k, v in m.items()
                       if k not in {"entries", "total", "buildId", "remoteAssets"}}
    shell = []
    for p in sorted(web.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(web)
        if "asset-blobs" in rel.parts or p.name in REPORTS or p.name == "bop-manifest.json":
            continue
        shell.append([rel.as_posix(), filehash(p)])
    common = [global_manifest, status, shared, shell, filehash(optimizer), filehash(helper),
              filehash(site / "index.html"), filehash(site / "native/bop-assets.js"),
              filehash(site / "native/bop-worker.js")]
    expansion = {r["id"] for r in status.get("expansion", []) if r.get("wave") == "one-piece-01"}
    # Include the training fixture and all known baseline choices, plus all
    # stages, fonts, common code and non-roster files (in shared).
    for job in matrix["include"]:
        group = job["group"]
        selected = set(BASELINE)
        if group == "expansion":
            selected |= expansion
        elif group == "extended":
            selected |= {"shanks", "fujitora"}
        elif group == "universal":
            selected |= {job["fighter"], job["opponent"]} - {""}
        else:
            selected |= set(groups)
        # Missing expected fixture or unexpected roster layout: full key.
        if not {"pain", "mihawk"} <= set(groups) or not (selected - BASELINE) <= set(groups):
            selected = set(groups)
        job["dependency"] = digest(canonical([common, job, [(name, scoped[name])
                                    for name in sorted(selected & set(groups))]]))
        job["dependencies"] = ",".join(sorted(selected & set(groups)))
    return matrix

def inventory(site, out):
    blobs = site / "native/asset-blobs"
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
    source = native / "asset-blobs"
    target = site / "native/asset-blobs"
    if not isinstance(expected, dict) or not expected:
        raise ValueError("Invalid asset inventory")
    for directory in (site, native, source, target.parent, target):
        if directory.is_symlink():
            raise ValueError("Symlink not allowed in asset restore")
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        staging = Path(tmp) / "blobs"
        staging.mkdir()
        for name, size in expected.items():
            if not re.fullmatch(r"[0-9a-f]{64}\.bin", name) or type(size) != int or size < 0:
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
    with tempfile.TemporaryDirectory() as t:
        root = Path(t)
        site = root / "site"
        native = root / "native"
        (site / "native/asset-blobs").mkdir(parents=True)
        (native / "asset-blobs").mkdir(parents=True)
        data = b"exact cache test"
        name = digest(data) + ".bin"
        (site / "native/asset-blobs" / name).write_bytes(data)
        (native / "asset-blobs" / name).write_bytes(data)
        inv = root / "inventory.json"
        inventory(site, inv)
        restore(site, native, inv)
        assert (site / "native/asset-blobs" / name).read_bytes() == data
        (native / "asset-blobs" / name).write_bytes(b"x" * len(data))
        try:
            restore(site, native, inv)
        except ValueError:
            pass
        else:
            raise AssertionError("Corrupt cache accepted")
        assert (site / "native/asset-blobs" / name).read_bytes() == data
        for unsafe in ("../escape.bin", "/tmp/escape.bin", "..\\escape.bin"):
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
        (native / "bop-manifest.json").write_bytes(canonical(m))
        (native / "roster-status.json").write_text('{"expansion":[]}')
        (site / "index.html").write_text("index")
        for n in ("bop-assets.js","bop-worker.js"):
            (site / "native" / n).write_text(n)
        def key():
            (native / "bop-manifest.json").write_bytes(canonical(m))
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
    p.add_argument("action", choices=["engine-key","plan","inventory","restore","selftest"])
    p.add_argument("matrix", nargs="?")
    a = p.parse_args()
    # CLI actions select only fixed repository-local paths. No caller-supplied
    # filesystem path is accepted, including for recursive deletion or writes.
    if a.action != "plan" and a.matrix is not None:
        p.error("This action does not accept arguments")
    if a.action == "engine-key":
        print(engine_key(Path("_fiiight")))
    elif a.action == "plan":
        if a.matrix is None:
            p.error("plan requires a JSON matrix")
        print(json.dumps(qualification_plan(Path("_site"), Path("_bop-native"),
                        json.loads(a.matrix), Path("tools/optimize-native.py"),
                        Path(__file__)), separators=(",",":")))
    elif a.action == "inventory":
        inventory(Path("_site"), Path("_asset-inventory.json"))
    elif a.action == "restore":
        restore(Path("_site"), Path("_bop-native"), Path("_asset-inventory.json"))
    else:
        selftest()
