"""Controlled OG private publisher. Run only from the reviewed release job."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from authorization import AMAN, JISHAN, canonical, context, request, require, verify_live, verify_reservation
from distribution import Release, checksum

from policy import (CERTIFICATE, MARKER, PACKAGE, PUBLIC_HISTORY_REPO, SOURCE_REPO,
                    already_delivered, approved_main, input_digest, next_version)


def run(args, *, cwd=None, data=None):
    env = dict(os.environ)
    env["GH_TOKEN"] = os.environ["FORMFORGE_PRIVATE_RELEASE_TOKEN"]
    result = subprocess.run(args, cwd=cwd, input=data, capture_output=True, env=env)
    if result.returncode:
        raise RuntimeError("Runner command failed; preserve the last working release")
    return result.stdout


def api(path, body=None):
    args = ["gh", "api", path]
    if body is not None:
        args += ["--method", "POST", "--input", "-"]
    return json.loads(run(args, data=json.dumps(body).encode() if body is not None else None))


def pages(path):
    items = []
    for page in range(1, 10001):
        chunk = api(path + ("&" if "?" in path else "?") + f"per_page=100&page={page}")
        if not isinstance(chunk, list):
            raise RuntimeError("Incomplete GitHub metadata")
        items.extend(chunk)
        if len(chunk) < 100:
            return items
    raise RuntimeError("Metadata pagination exceeded its bound")


def private_target():
    meta = api("repos/" + SOURCE_REPO)
    if meta.get("full_name") != SOURCE_REPO or meta.get("private") is not True:
        raise RuntimeError("Private artifact destination not verified")
    collaborators = pages(f"repos/{SOURCE_REPO}/collaborators")
    require(len(collaborators) == 2 and {user["id"] for user in collaborators} == {AMAN, JISHAN})


def version_identifiers():
    names = []
    for repo in (SOURCE_REPO, PUBLIC_HISTORY_REPO):
        names += [r["tag_name"] for r in pages("repos/" + repo + "/releases")]
        names += [r["ref"] for r in pages("repos/" + repo + "/git/matching-refs/tags/")]
    return names


def assert_approved(revision):
    main = api("repos/" + SOURCE_REPO + "/branches/main")
    if main["commit"]["sha"] != revision:
        raise RuntimeError("Reviewed main moved; check the new commit on the next synchronization")
    associated = pages("repos/" + SOURCE_REPO + "/commits/" + revision + "/pulls")
    for pr in associated:
        if not (pr.get("merged_at") and pr.get("merge_commit_sha") == revision):
            continue
        reviews = pages("repos/" + SOURCE_REPO + "/pulls/" + str(pr["number"]) + "/reviews")
        if approved_main(pr, reviews, revision):
            # An arbitrary outsider's approval must not authorize signing.
            for login in {r.get("user", {}).get("login") for r in reviews} - {None}:
                subset = [r for r in reviews if r.get("user", {}).get("login") == login]
                if approved_main(pr, subset, revision):
                    permission = api("repos/" + SOURCE_REPO + "/collaborators/" + login + "/permission")
                    if permission.get("permission") in ("admin", "maintain", "write"):
                        return pr
    raise RuntimeError("Current main lacks a merged PR and current-head approval by a trusted reviewer")


def git(work, *args):
    return run(["git", *args], cwd=work)


def verify_build(work, p):
    require(context(os.environ) == p["authority"])
    require(os.environ["BUILD_NUMBER"] == str(p["version"]))
    require(git(work, "rev-parse", "HEAD").decode().strip() == p["revision"])
    require(input_digest(git(work, "ls-tree", "-r", "-z", "--full-tree", "HEAD")) == p["input_sha256"])


def reserved_check(p, *, draft=False):
    private_target()
    pr = assert_approved(p["revision"])
    verify_reservation(api, p)
    code = p["version"]
    own = f"refs/tags/formforge-reserved-{code}"
    ids = version_identifiers()
    # The current draft and matching delivery tag exist only at the final check.
    ignored = {own}
    if draft:
        tag = f"formforge-dev-{code}"
        delivery = api(f"repos/{SOURCE_REPO}/git/ref/tags/{tag}")
        require(delivery["object"]["sha"] == p["revision"])
        ignored.update((tag, "refs/tags/" + tag))
    require(ids.count(own) == 1 and next_version(n for n in ids if n not in ignored) == code)
    releases = pages("repos/" + SOURCE_REPO + "/releases")
    require(not already_delivered(releases, p["revision"], p["input_sha256"]))
    verify_live(api, os.environ, pr, p)


def pre_sign(work, state):
    p = json.loads(state.read_text())
    require(p["phase"] == "reserved")
    verify_build(work, p)
    git(work, "diff", "--exit-code", "HEAD", "--")
    reserved_check(p)
    p["phase"] = "signing"
    state.write_text(canonical(p), encoding="utf-8")


def plan(work, state):
    authority = context(os.environ)
    require(not state.exists())
    private_target()
    revision = git(work, "rev-parse", "HEAD").decode().strip()
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise RuntimeError("Invalid source revision")
    pr = assert_approved(revision)
    digest = input_digest(git(work, "ls-tree", "-r", "-z", "--full-tree", "HEAD"))
    releases = pages("repos/" + SOURCE_REPO + "/releases")
    if already_delivered(releases, revision, digest):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
            out.write("build=false\n")
        print("Application inputs are already delivered; no APK build")
        return
    # An ambiguous previous upload requires reconciliation, never auto-retry.
    require(not any(r.get("draft") and r.get("tag_name", "").startswith("formforge-dev-")
                    for r in releases))
    code = next_version(version_identifiers())
    p = {"revision": revision, "input_sha256": digest, "version": code,
         "authority": authority, "phase": "reserved"}
    verify_live(api, os.environ, pr, p)
    # This tag is permanent, including after a failed build.
    # One create-only POST. On 409/422 or lost response stop without advancing
    # the code. A competing run cannot adopt this run's local receipt.
    name = f"refs/tags/formforge-reserved-{code}"
    created = api("repos/" + SOURCE_REPO + "/git/refs", {"ref": name, "sha": revision})
    require(created["ref"] == name and created["object"]["sha"] == revision)
    with state.open("x", encoding="utf-8") as receipt:
        receipt.write(canonical(p))
    with open(os.environ["GITHUB_ENV"], "a", encoding="utf-8") as out:
        out.write(f"BUILD_NUMBER={code}\n")
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
        out.write("build=true\n")
    print("Approved application inputs verified and new version durably reserved")


def publish(work, state):
    p = json.loads(state.read_text())
    require(p["phase"] == "signing")
    verify_build(work, p)
    reserved_check(p)
    apk = Path(os.environ["RUNNER_TEMP"]) / "FORMFORGE.apk"
    license_file = Path(os.environ["RUNNER_TEMP"]) / "FORMFORGE-LICENSE.txt"
    manifest = {
        "schema": 1, "channel": "private-og", "source_commit": p["revision"],
        "input_sha256": p["input_sha256"], "version_code": p["version"],
        "version_name": os.environ["APP_VERSION"], "package": PACKAGE,
        "profile": "premium", "advanced_capabilities": False,
        "certificate_sha256": CERTIFICATE, "apk_sha256": checksum(apk),
        "apk_bytes": apk.stat().st_size,
    }
    require(manifest["apk_sha256"] == apk.with_name("verified.sha256").read_text().strip())
    grant = request(p["revision"], p["input_sha256"], p["version"], p["authority"]["publisher"])
    candidate = Release(
        version_name=manifest["version_name"], version_code=p["version"],
        source_commit=p["revision"], apk_sha256=manifest["apk_sha256"],
        apk_bytes=manifest["apk_bytes"], min_android_api=int(os.environ["OG_MIN_API"]),
        update_contract=grant["build"]["update_contract"],
        release_notes=f"FORMFORGE {manifest['version_name']} ({p['version']})",
        build_sha256=hashlib.sha256(canonical(grant).encode()).hexdigest(),
    )
    record = apk.with_name("FORMFORGE-candidate.json")
    record.write_text(canonical(candidate.metadata()), encoding="utf-8")
    p.update(phase="publishing", metadata_sha256=candidate.digest())
    state.write_text(canonical(p), encoding="utf-8")
    tag = f"formforge-dev-{p['version']}"
    manifest_file = apk.with_name("FORMFORGE-update.json")
    manifest_file.write_text(json.dumps(manifest, sort_keys=True), encoding="utf-8")
    releases = "repos/" + SOURCE_REPO + "/releases"
    api("repos/" + SOURCE_REPO + "/git/refs", {"ref": "refs/tags/" + tag, "sha": p["revision"]})
    release_body = "Verified private OG update\n" + MARKER + json.dumps(manifest, sort_keys=True) + "\n"
    draft = api(releases, {
        "tag_name": tag, "target_commitish": p["revision"], "draft": True,
        "name": f"FORMFORGE {manifest['version_name']} ({p['version']})",
        "body": release_body,
    })
    release_id = draft["id"]
    if type(release_id) is not int or release_id <= 0:
        raise RuntimeError("Invalid draft ID")
    path = f"{releases}/{release_id}"

    def check_identity(entry):
        if (entry["id"] != release_id or entry["draft"] is not True or entry["tag_name"] != tag
                or entry["body"].replace("\r\n", "\n").strip() != release_body.strip()
                or entry["prerelease"] is not False):
            raise RuntimeError("Private draft identity mismatch")

    check_identity(draft)
    files = (apk, manifest_file, license_file, record)
    expected = {f.name: (f.stat().st_size, checksum(f)) for f in files}
    require(expected[record.name][1] == p["metadata_sha256"])
    require(json.loads(manifest_file.read_text()) == manifest)
    if expected[apk.name] != (manifest["apk_bytes"], manifest["apk_sha256"]):
        raise RuntimeError("APK changed after manifest creation")
    run(["gh", "release", "upload", tag, *map(str, files), "--repo", SOURCE_REPO])

    def inventory():
        entry = api(path)
        check_identity(entry)
        assets = entry["assets"]
        if len(assets) != len(expected) or {a["name"] for a in assets} != set(expected):
            raise RuntimeError("Unexpected private draft assets")
        result = {}
        for asset in assets:
            name, aid = asset["name"], asset["id"]
            if (type(aid) is not int or aid <= 0 or asset["state"] != "uploaded"
                    or asset["size"] <= 0 or asset["size"] != expected[name][0]):
                raise RuntimeError("Invalid private draft asset")
            result[name] = aid
        return result

    ids = inventory()
    for name, aid in ids.items():
        data = run(["gh", "api", f"{releases}/assets/{aid}", "-H", "Accept: application/octet-stream"])
        if (len(data), hashlib.sha256(data).hexdigest()) != expected[name]:
            raise RuntimeError("Private draft bytes differ")
        del data
    reserved_check(p, draft=True)
    if inventory() != ids:
        raise RuntimeError("Draft changed during verification")
    published = json.loads(run(["gh", "api", path, "--method", "PATCH", "--input", "-"],
                               data=json.dumps({"draft": False, "make_latest": "true"}).encode()))
    if published["id"] != release_id or published["draft"] is not False or published["tag_name"] != tag:
        raise RuntimeError("Check publication state manually")
    p.update(phase="published", release_id=release_id)
    state.write_text(canonical(p), encoding="utf-8")
    print("Verified APK made available in the private release channel")


if __name__ == "__main__":
    try:
        context(os.environ)
        command, directory = sys.argv[1:]
        state = Path(os.environ["RUNNER_TEMP"]) / "formforge-private-plan.json"
        {"plan": plan, "pre-sign": pre_sign, "publish": publish}[command](Path(directory), state)
    except Exception:
        # GitHub output and subprocess failures can contain authenticated URLs.
        # Preserve state/drafts and fail without printing them or retrying.
        sys.exit("Private release stopped. Preserve releases, drafts and reservations; verify publication state before retrying. Do not reuse its version.")
