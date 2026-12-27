"""Proposed GitHub runner entry point. Never run plan/publish during setup.

plan reserves a version. publish creates a PRIVATE release. Both require the
explicit setup-completion switch and a scoped token supplied through Actions.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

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
                        return
    raise RuntimeError("Current main lacks a merged PR and current-head approval by a trusted reviewer")


def git(work, *args):
    return run(["git", *args], cwd=work)


def digest_file(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for data in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(data)
    return h.hexdigest()


def plan(work, state):
    private_target()
    revision = git(work, "rev-parse", "HEAD").decode().strip()
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise RuntimeError("Invalid source revision")
    assert_approved(revision)
    digest = input_digest(git(work, "ls-tree", "-r", "-z", "--full-tree", "HEAD"))
    releases = pages("repos/" + SOURCE_REPO + "/releases")
    if already_delivered(releases, revision, digest):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
            out.write("build=false\n")
        print("Application inputs are already delivered; no APK build")
        return
    code = next_version(version_identifiers())
    # This tag is permanent, including after a failed build.
    api("repos/" + SOURCE_REPO + "/git/refs", {
        "ref": f"refs/tags/formforge-reserved-{code}", "sha": revision})
    state.write_text(json.dumps({"revision": revision, "input_sha256": digest, "version": code}), encoding="utf-8")
    with open(os.environ["GITHUB_ENV"], "a", encoding="utf-8") as out:
        out.write(f"BUILD_NUMBER={code}\n")
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
        out.write("build=true\n")
    print("Approved application inputs verified and new version durably reserved")


def publish(work, state):
    private_target()
    p = json.loads(state.read_text())
    assert_approved(p["revision"])
    if input_digest(git(work, "ls-tree", "-r", "-z", "--full-tree", "HEAD")) != p["input_sha256"]:
        raise RuntimeError("Build source drift")
    # Reject code overtaking or a duplicate source from another publisher.
    own = f"refs/tags/formforge-reserved-{p['version']}"
    ids = version_identifiers()
    if own not in ids or next_version([n for n in ids if n != own]) != p["version"]:
        raise RuntimeError("Version reservation changed or was overtaken")
    if already_delivered(pages("repos/" + SOURCE_REPO + "/releases"), p["revision"], p["input_sha256"]):
        raise RuntimeError("Source already delivered")
    apk = Path(os.environ["RUNNER_TEMP"]) / "FORMFORGE.apk"
    license_file = Path(os.environ["RUNNER_TEMP"]) / "FORMFORGE-LICENSE.txt"
    manifest = {
        "schema": 1, "channel": "private-og", "source_commit": p["revision"],
        "input_sha256": p["input_sha256"], "version_code": p["version"],
        "version_name": os.environ["APP_VERSION"], "package": PACKAGE,
        "profile": "premium", "advanced_capabilities": False,
        "certificate_sha256": CERTIFICATE, "apk_sha256": digest_file(apk),
        "apk_bytes": apk.stat().st_size,
    }
    tag = f"formforge-dev-{p['version']}"
    manifest_file = apk.with_name("FORMFORGE-update.json")
    manifest_file.write_text(json.dumps(manifest, sort_keys=True), encoding="utf-8")
    releases = "repos/" + SOURCE_REPO + "/releases"
    api("repos/" + SOURCE_REPO + "/git/refs", {"ref": "refs/tags/" + tag, "sha": p["revision"]})
    draft = api(releases, {
        "tag_name": tag, "target_commitish": p["revision"], "draft": True,
        "name": f"FORMFORGE {manifest['version_name']} ({p['version']})",
        "body": "Verified private OG update\n" + MARKER + json.dumps(manifest, sort_keys=True) + "\n",
    })
    release_id = draft["id"]
    if type(release_id) is not int or release_id <= 0:
        raise RuntimeError("Invalid draft ID")
    path = f"{releases}/{release_id}"

    def check_identity(entry):
        if entry["id"] != release_id or entry["draft"] is not True or entry["tag_name"] != tag:
            raise RuntimeError("Private draft identity mismatch")

    check_identity(draft)
    files = (apk, manifest_file, license_file)
    expected = {f.name: (f.stat().st_size, digest_file(f)) for f in files}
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
    private_target()
    assert_approved(p["revision"])
    if inventory() != ids:
        raise RuntimeError("Draft changed during verification")
    published = json.loads(run(["gh", "api", path, "--method", "PATCH", "--input", "-"],
                               data=json.dumps({"draft": False, "make_latest": "true"}).encode()))
    if published["id"] != release_id or published["draft"] is not False or published["tag_name"] != tag:
        raise RuntimeError("Check publication state manually")
    print("Verified APK made available in the private release channel")


if __name__ == "__main__":
    try:
        if os.environ.get("FORMFORGE_AUTOMATIC_RELEASES_ENABLED") != "true":
            raise RuntimeError("Setup gate is closed; signing and publication are unauthorized")
        if os.environ.get("GITHUB_REPOSITORY") != PUBLIC_HISTORY_REPO or os.environ.get("GITHUB_REF") != "refs/heads/main":
            raise RuntimeError("Wrong publisher identity")
        command, directory = sys.argv[1:]
        if command not in ("plan", "publish"):
            raise RuntimeError("Unknown operation")
        state = Path(os.environ["RUNNER_TEMP"]) / "formforge-private-plan.json"
        (plan if command == "plan" else publish)(Path(directory), state)
    except Exception:
        # GitHub output and subprocess failures can contain authenticated URLs.
        # Preserve state/drafts and fail without printing them or retrying.
        sys.exit("Private release stopped. Preserve releases, drafts and reservations; verify publication state before retrying. Do not reuse its version.")
