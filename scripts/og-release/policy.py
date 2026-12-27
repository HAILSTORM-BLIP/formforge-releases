"""Pure policy for the proposed automatic private OG publisher."""
import hashlib
import json
import re

SOURCE_REPO = "HAILSTORM-BLIP/fitness_app"
PUBLIC_HISTORY_REPO = "HAILSTORM-BLIP/formforge-releases"
PACKAGE = "com.example.fitness_app"
CERTIFICATE = "AD69937F5D98E9030944CD71CB7E37B382153648D748BB288A51901E9734BE01"
MARKER = "FORMFORGE_PRIVATE_RELEASE_V1="


def next_version(identifiers):
    highest = 10043
    for name in identifiers:
        match = re.fullmatch(r"(?:refs/tags/)?formforge-(?:dev|preview|reserved)-([0-9]+)", name)
        if match:
            highest = max(highest, int(match[1]))
        elif name.startswith(("formforge-", "refs/tags/formforge-")):
            raise ValueError("Unrecognized version identifier requires review")
    if highest >= 2100000000:
        raise ValueError("Android version space exhausted")
    return highest + 1


def app_input(path):
    # Unknown inputs rebuild conservatively. Server SQL is never executed.
    return not (path.lower().endswith(".md") or path.startswith(
        ("docs/", "test/", "scripts/", "supabase/", ".github/")))


def input_digest(tree):
    entries = []
    for entry in tree.split(b"\0"):
        if not entry:
            continue
        header, path = entry.split(b"\t", 1)
        if app_input(path.decode("utf-8")):
            entries.append(header + b"\t" + path)
    if not entries:
        raise ValueError("No application inputs")
    return hashlib.sha256(b"\0".join(sorted(entries))).hexdigest()


def approved_main(pr, reviews, revision):
    if not (re.fullmatch(r"[0-9a-f]{40}", revision)
            and pr.get("merged_at") and pr.get("merge_commit_sha") == revision
            and pr.get("base", {}).get("ref") == "main"
            and pr.get("base", {}).get("repo", {}).get("full_name") == SOURCE_REPO):
        return False
    head = pr.get("head", {}).get("sha")
    if not re.fullmatch(r"[0-9a-f]{40}", head or ""):
        return False
    decisions = {}
    for review in sorted(reviews, key=lambda x: (x.get("submitted_at") or "", x.get("id", 0))):
        state = review.get("state")
        user = review.get("user", {})
        if state in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED") and user.get("login"):
            decisions[user["login"]] = review
    return any(r.get("state") == "APPROVED" and r.get("commit_id") == head
               and r.get("user", {}).get("type") == "User"
               and login != pr.get("user", {}).get("login")
               for login, r in decisions.items())


def release_record(release):
    if release.get("draft") is not False or release.get("prerelease") is not False:
        return None
    try:
        lines = [line[len(MARKER):] for line in (release.get("body") or "").splitlines()
                 if line.startswith(MARKER)]
        if len(lines) != 1:
            return None
        record = json.loads(lines[0])
        assert record["schema"] == 1 and record["channel"] == "private-og"
        assert record["package"] == PACKAGE and record["certificate_sha256"] == CERTIFICATE
        assert record["profile"] == "premium" and record["advanced_capabilities"] is False
        assert type(record["version_code"]) is int and 10043 < record["version_code"] <= 2100000000
        assert release["tag_name"] == "formforge-dev-" + str(record["version_code"])
        assert re.fullmatch(r"[0-9a-f]{40}", record["source_commit"])
        assert re.fullmatch(r"[0-9a-f]{64}", record["input_sha256"])
        assert re.fullmatch(r"[0-9a-f]{64}", record["apk_sha256"])
        assert type(record["apk_bytes"]) is int and record["apk_bytes"] > 0
        assets = release.get("assets", [])
        assert any(a.get("name") == "FORMFORGE.apk" and a.get("state") == "uploaded"
                   and a.get("size") == record["apk_bytes"] for a in assets)
        assert any(a.get("name") == "FORMFORGE-update.json" and a.get("state") == "uploaded"
                   and a.get("size", 0) > 0 for a in assets)
        return record
    except (AssertionError, KeyError, ValueError, TypeError):
        return None


def already_delivered(releases, revision, digest):
    records = [r for release in releases if (r := release_record(release))]
    if any(r["source_commit"] == revision for r in records):
        return True
    # Compare inputs with the latest working release only. An approved revert
    # to older inputs must still ship under a NEW monotonic version.
    latest = max(records, key=lambda r: r["version_code"], default=None)
    return latest is not None and latest["input_sha256"] == digest
