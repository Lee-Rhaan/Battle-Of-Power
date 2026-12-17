#!/usr/bin/env python3
"""Promote an immutable, successful same-repository PR release on an exact merge.
Only build artifacts are involved; no player telemetry or cloud credentials.
"""
import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tarfile
import tempfile
import urllib.request

NAVIGATION_JOB = "Qualify / navigation"
WORKFLOW = ".github/workflows/battle-of-power.yml"
UPSTREAM_REVISION = "5f4d104c13749376fe6f553ef8e6f682bb82bdcc"
LIVE = "https://lee-rhaan.github.io/Battle-Of-Power/native/bop-manifest.json"
REMOTE = "https://battle-of-power-assets.rhaanking.workers.dev/manifest.json"
RECEIPT = Path("_promotion_receipt/receipt.json")
HEX40 = re.compile(r"[0-9a-f]{40}\Z")
HEX64 = re.compile(r"[0-9a-f]{64}\Z")
HEX24 = re.compile(r"[0-9a-f]{24}\Z")
TOOLS = ("tools/optimize-native.py", "tools/cloudflare-assets.py", "tools/build-promotion-v4.py")


def run(*args):
    return subprocess.check_output(args, text=True, timeout=90).strip()


def git_tree():
    return run("git", "rev-parse", "HEAD^{tree}")


def api(path):
    return json.loads(run("gh", "api", path))


def canonical_sha(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def file_sha(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def read(p):
    return json.loads(p.read_text(encoding="utf-8"))


def online(url):
    # Both URLs are fixed public deployment endpoints. Never send GitHub tokens.
    request = urllib.request.Request(url, headers={"Cache-Control": "no-cache",
                                                     "User-Agent": "Battle-of-Power-promotion"})
    with urllib.request.urlopen(request, timeout=15) as response:
        raw = response.read(8 * 1024 * 1024 + 1)
    if len(raw) > 8 * 1024 * 1024:
        raise ValueError("Remote manifest too large")
    return json.loads(raw)


def record():
    deploy = Path("_cloudflare-assets/deploy-required").read_text().strip()
    if deploy not in ("true", "false"):
        raise ValueError("Invalid deployment decision")
    run_id = int(os.environ["GITHUB_RUN_ID"])
    attempt = int(os.environ["GITHUB_RUN_ATTEMPT"])
    root = Path("_handoff" if deploy == "true" else "_publish_handoff")
    checksum = (root / "site.tar.sha256").read_text().split()[0]
    meta = read(Path("_site/build.json"))
    index = read(Path("_cloudflare-assets/public/manifest.json"))
    receipt = {
        "schema": 1, "tree": git_tree(), "source": run("git", "rev-parse", "HEAD"),
        "upstream": run("git", "-C", "_fiiight", "rev-parse", "HEAD"),
        "run": run_id, "attempt": attempt, "build": meta["id"],
        "artifact": ("bop-site-" if deploy == "true" else "bop-publish-") + str(run_id),
        "asset_deploy": deploy, "tar_sha": checksum,
        "index_sha": canonical_sha(index), "previous_build": index["previousBuild"],
    }
    receipt["native"] = os.environ["BOP_NATIVE_ID"]
    # A cache hit with unchanged assets publishes only the small Pages tar.
    full = Path("_handoff/site.tar.sha256")
    receipt["site_sha"] = full.read_text().split()[0] if full.exists() else checksum
    if os.environ.get("BOP_CACHE_UPLOADED") == "true":
        receipt["cache"] = {"media": os.environ["BOP_MEDIA_ID"], "codec": os.environ["BOP_CODEC_ID"],
                            "sha": file_sha(Path("_handoff/cache.tar"))}
    if receipt["upstream"] != UPSTREAM_REVISION or not valid_receipt(receipt):
        raise ValueError("Invalid promotion receipt")
    RECEIPT.parent.mkdir(parents=True, exist_ok=True)
    RECEIPT.write_text(json.dumps(receipt, separators=(",", ":")), encoding="utf-8")


def valid_receipt(r):
    if not isinstance(r, dict) or r.get("schema") != 1:
        return False
    if not all(isinstance(r.get(k), str) and HEX40.fullmatch(r[k])
               for k in ("tree", "source", "upstream")):
        return False
    if not all(isinstance(r.get(k), str) and HEX64.fullmatch(r[k])
               for k in ("tar_sha", "index_sha", "site_sha")):
        return False
    if not all(isinstance(r.get(k), str) and HEX24.fullmatch(r[k])
               for k in ("build", "previous_build")):
        return False
    if not all(type(r.get(k)) is int and r[k] > 0 for k in ("run", "attempt")):
        return False
    if r.get("asset_deploy") not in ("true", "false"):
        return False
    if not isinstance(r.get("native"), str) or not HEX64.fullmatch(r["native"]):
        return False
    if "cache" in r:
        cache = r["cache"]
        if not isinstance(cache, dict) or set(cache) != {"media", "codec", "sha"}:
            return False
        if not all(isinstance(v, str) and (HEX24 if k == "codec" else HEX64).fullmatch(v)
                   for k, v in cache.items()):
            return False
    prefix = "bop-site-" if r["asset_deploy"] == "true" else "bop-publish-"
    return r.get("artifact") == prefix + str(r["run"])


def exact_match(r, tree, upstream, run_id, attempt):
    return (valid_receipt(r) and r["tree"] == tree and r["upstream"] == upstream
            and r["run"] == run_id and r["attempt"] == attempt)


def fresh_remote(r):
    # A PR may have been tested against an older production release. Never
    # publish its retained-asset inventory if it would remove currently live
    # chunks. No asset upload is needed if the exact remote index is still live.
    if r["asset_deploy"] == "true":
        return online(LIVE).get("buildId") == r["previous_build"]
    return canonical_sha(online(REMOTE)) == r["index_sha"]


def artifact_available(a, name):
    if a.get("name") != name or a.get("expired"):
        return False
    expires = datetime.datetime.fromisoformat(a["expires_at"].replace("Z", "+00:00"))
    return expires > datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=1)


def eligible_run(w, repo, head):
    return (w.get("event") == "pull_request" and w.get("status") == "completed"
            and w.get("conclusion") == "success" and w.get("head_sha") == head
            and (w.get("head_repository") or {}).get("full_name", "").lower() == repo.lower()
            and (w.get("repository") or {}).get("full_name", "").lower() == repo.lower()
            and w.get("path", "").split("@")[0] == WORKFLOW)


def successful_jobs(jobs):
    required = {"build", NAVIGATION_JOB, "Qualification gate"}
    passed = {j.get("name") for j in jobs if j.get("conclusion") == "success"}
    return required <= passed


def find_candidate():
    repo = os.environ["GITHUB_REPOSITORY"]
    sha = os.environ["GITHUB_SHA"]
    tree = git_tree()
    if not HEX40.fullmatch(sha):
        return None
    prs = api(f"repos/{repo}/commits/{sha}/pulls")
    # No cross-repository/fork promotion. Only a PR actually merged at this
    # commit is eligible, including a squash merge when GitHub records it.
    for pr in prs:
        head = (pr.get("head") or {}).get("sha", "")
        if (not pr.get("merged_at") or pr.get("merge_commit_sha") != sha
                or (pr.get("base") or {}).get("ref") != "main"
                or ((pr.get("head") or {}).get("repo") or {}).get("full_name", "").lower() != repo.lower()
                or not HEX40.fullmatch(head)):
            continue
        runs = api(f"repos/{repo}/actions/runs?event=pull_request&head_sha={head}&status=success&per_page=20")["workflow_runs"]
        for w in runs:
            if not eligible_run(w, repo, head):
                continue
            run_id, attempt = int(w["id"]), int(w["run_attempt"])
            jobs = api(f"repos/{repo}/actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100")
            if jobs.get("total_count", 101) > 100 or not successful_jobs(jobs["jobs"]):
                continue
            artifacts = api(f"repos/{repo}/actions/runs/{run_id}/artifacts?per_page=100")["artifacts"]
            name = f"bop-promotion-{run_id}-{attempt}"
            if not any(artifact_available(a, name) and 0 < a.get("size_in_bytes", 0) < 65536 for a in artifacts):
                continue
            # Download only a tiny immutable receipt here; the release itself
            # is downloaded once, directly by the production publisher.
            target = Path("_promotion_candidate") / str(run_id) / str(attempt)
            target.mkdir(parents=True, exist_ok=False)
            run("gh", "run", "download", str(run_id), "--repo", repo, "--name", name, "--dir", str(target))
            p = target / "receipt.json"
            if p.is_symlink() or p.stat().st_size > 65536:
                continue
            r = read(p)
            if (exact_match(r, tree, UPSTREAM_REVISION, run_id, attempt)
                    and any(artifact_available(a, r["artifact"]) for a in artifacts)
                    and fresh_remote(r)):
                return r
    return None


def find():
    try:
        r = find_candidate()
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        print("Qualified release lookup unavailable; normal build required.")
        r = None
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
        if not r:
            f.write("reuse=false\n")
            return
        f.write("reuse=true\n")
        f.write(f"run_id={r['run']}\nartifact={r['artifact']}\nasset_deploy={r['asset_deploy']}\n")
        f.write(f"native={r['native']}\n")
        if "cache" in r:
            f.write(f"cache_artifact=bop-intermediates-{r['run']}-{r['attempt']}\n")
            f.write(f"media={r['cache']['media']}\ncodec={r['cache']['codec']}\n")
        f.write("receipt=" + json.dumps(r, separators=(",", ":")) + "\n")
    print(f"Promoting exact qualified release from run {r['run']}.")


def unpack_cache():
    """Recover only data from the same exact, qualified merge as the release."""
    r = json.loads(os.environ["BOP_PROMOTION_RECEIPT"])
    if not valid_receipt(r) or "cache" not in r or r["tree"] != git_tree() or r["upstream"] != UPSTREAM_REVISION:
        raise ValueError("Invalid cache promotion")
    archive = Path("_handoff/cache.tar")
    if file_sha(archive) != r["cache"]["sha"]:
        raise ValueError("Cache digest mismatch")
    # No executable code, Git objects, symlinks, hard links or arbitrary paths.
    allowed = re.compile(
        r"\.bop-media-cache/(?:(?:sprite|sound|texture|menu|transparent-trim)/[0-9a-f]{64}/[0-9a-f]{64}\.memo|zip-index\.json)"
        r"|\.bop-range-cache/" + r["cache"]["codec"] + r"/[0-9a-f]{64}\.range")
    with tarfile.open(archive, "r:") as tar:
        files = [m for m in tar if not m.isdir()]
        if not files:
            raise ValueError("Invalid cache entry: empty archive")
        for m in files:
            if not m.isfile() or not allowed.fullmatch(m.name):
                raise ValueError("Invalid cache entry: " + repr(m.name))
        tar.extractall(path=Path.cwd(), members=files, filter="data")


def unpack_native():
    # When remote assets are unchanged the publisher only downloads a
    # pruned shell. The cache job verifies the complete qualification tar.
    unpack(full_site=True)


def verify_archive(archive, receipt, full_site):
    expected = receipt["site_sha" if full_site else "tar_sha"]
    if archive.is_file() and file_sha(archive) == expected:
        return
    if full_site:
        # A large artifact download can end early without failing the action.
        # Recover once from the exact same qualified run using the CLI's ZIP reader.
        run_id = str(receipt["run"])
        size = archive.stat().st_size if archive.is_file() else 0
        print(f"Native archive failed verification ({size} bytes). Retrying run {run_id}.", flush=True)
        archive.unlink(missing_ok=True)
        with tempfile.TemporaryDirectory(dir=archive.parent) as dest:
            subprocess.run(["gh", "run", "download", run_id, "--repo", os.environ["GITHUB_REPOSITORY"],
                            "--name", "bop-site-" + run_id, "--dir", dest], check=True, timeout=900)
            retry = Path(dest) / archive.name
            if retry.is_file() and file_sha(retry) == expected:
                retry.replace(archive)
                return
    raise ValueError("Qualified artifact digest mismatch")


def unpack(full_site=False):
    r = json.loads(os.environ["BOP_PROMOTION_RECEIPT"])
    if not valid_receipt(r) or r["tree"] != git_tree() or not fresh_remote(r):
        raise ValueError("Promotion eligibility changed; rerun using normal build")
    archive = Path("_handoff/site.tar")
    verify_archive(archive, r, full_site)
    # The matched workflow ran on the exact merged tree. Still restrict archive
    # paths, links and executable tooling to prevent unexpected extraction.
    with tarfile.open(archive, "r:") as tar:
        for name in TOOLS:
            with tar.extractfile(name) as f:
                if f.read() != Path(name).read_bytes():
                    raise ValueError("Qualified deployment tooling differs")
        for m in tar.getmembers():
            if not (m.name in ("_site", "_cloudflare-assets", "_bop-native") or
                    m.name.startswith(("_site/", "_cloudflare-assets/", "_bop-native/")) or m.name in TOOLS):
                raise ValueError("Unexpected release archive member")
            if m.issym() or not (m.isfile() or m.isdir() or m.islnk()):
                raise ValueError("Unexpected release archive entry type")
            if m.islnk() and not m.linkname.startswith(("_site/", "_cloudflare-assets/")):
                raise ValueError("Unexpected release hardlink")
        tar.extractall(path=Path.cwd(), filter="data")
    meta = read(Path("_site/build.json"))
    index = read(Path("_cloudflare-assets/public/manifest.json"))
    if (meta.get("id") != r["build"] or meta.get("commit") != r["source"]
            or canonical_sha(index) != r["index_sha"]
            or Path("_cloudflare-assets/deploy-required").read_text().strip() != r["asset_deploy"]):
        raise ValueError("Qualified release metadata mismatch")
    print("Verified exact qualified archive; no compilation or combat replay required.")


def deployment():
    # Preserve the qualified shell byte-for-byte. Its commit can be the
    # synthetic PR merge commit; separately record the actual production commit.
    meta = read(Path("_site/build.json"))
    output = {"schema": 1, "buildId": meta["id"], "qualifiedCommit": meta["commit"],
              "productionCommit": os.environ["GITHUB_SHA"],
              "deploymentRun": os.environ["GITHUB_RUN_ID"]}
    Path("_site/deployment.json").write_text(json.dumps(output, separators=(",", ":")), encoding="utf-8")


def engine_revision():
    # Build, audit and promotion must agree even if upstream main advances.
    if not HEX40.fullmatch(UPSTREAM_REVISION):
        raise ValueError("Invalid Fiiight revision")
    print(UPSTREAM_REVISION)


def selftest():
    r = {"schema": 1, "tree": "a"*40, "source": "b"*40, "upstream": "c"*40,
         "run": 1, "attempt": 1, "build": "d"*24, "artifact": "bop-site-1",
         "asset_deploy": "true", "tar_sha": "e"*64, "index_sha": "f"*64,
         "previous_build": "0"*24, "native": "1"*64, "site_sha": "2"*64}
    assert exact_match(r, "a"*40, "c"*40, 1, 1)
    assert not exact_match(r, "1"*40, "c"*40, 1, 1)
    assert not exact_match(r, "a"*40, "1"*40, 1, 1)
    assert not exact_match(r, "a"*40, "c"*40, 1, 2)
    assert not valid_receipt(dict(r, artifact="../other"))
    assert not valid_receipt(dict(r, native="../escape"))
    cache = {"media": "1"*64, "codec": "2"*24, "sha": "3"*64}
    assert valid_receipt(dict(r, cache=cache))
    assert not valid_receipt(dict(r, cache=dict(cache, codec="../escape")))
    jobs = [{"name": n, "conclusion": "success"} for n in ("build", "Qualification gate", NAVIGATION_JOB)]
    assert successful_jobs(jobs)
    assert not successful_jobs(jobs[:-1])
    assert not successful_jobs(jobs[:-1] + [{"name":"Qualify / other","conclusion":"success"}])
    assert not successful_jobs(jobs[:-1] + [{"name":NAVIGATION_JOB,"conclusion":"failure"}])
    print("Exact release promotion self-tests passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("record", "find", "unpack", "unpack_native", "unpack_cache", "deployment", "selftest", "engine_revision"))
    globals()[parser.parse_args().action]()
