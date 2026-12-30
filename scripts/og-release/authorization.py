"""Authorization for one reviewed private OG build. No release actions here."""
from datetime import datetime, timezone
import json
import re

from policy import CERTIFICATE, PACKAGE, PUBLIC_HISTORY_REPO, SOURCE_REPO

# Immutable GitHub account IDs. Logins are not used to establish identity.
AMAN = 337268132
JISHAN = 182644042
WORKFLOW = ".github/workflows/free-android-updates.yml"
TTL_SECONDS = 45 * 60
BUILD = {
    "flavor": "production", "mode": "release", "profile": "premium",
    "private_beta": True, "private_updates": True, "public_feed": False,
    "update_contract": "private-broker-v1",
    "advanced_capabilities": False, "isolated_test": False,
    "step_rehearsal": False, "health_connect_import": False,
    "flutter": "6a19cca56475dbfba1478ee68d7bd0c2ef891da1",
}


def require(ok):
    if not ok:
        raise RuntimeError("Release authority missing, expired or inconsistent")


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def utc(value):
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def positive(value):
    require(isinstance(value, str) and re.fullmatch(r"[1-9][0-9]{0,18}", value))
    return int(value)


def context(env):
    require(env.get("GITHUB_ACTIONS") == "true"
            and env.get("GITHUB_REPOSITORY") == PUBLIC_HISTORY_REPO
            and env.get("GITHUB_REF") == "refs/heads/main"
            and env.get("GITHUB_WORKFLOW_REF") == f"{PUBLIC_HISTORY_REPO}/{WORKFLOW}@refs/heads/main"
            and env.get("FORMFORGE_CONTROLLED_RELEASES_ENABLED") == "true"
            and env.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
            and env.get("GITHUB_RUN_ATTEMPT") == "1"
            and env.get("GITHUB_ACTOR_ID") in (str(AMAN), str(JISHAN)))
    require(re.fullmatch("[0-9a-f]{40}", env["GITHUB_SHA"]))
    return {"run": positive(env["GITHUB_RUN_ID"]),
            "approval": positive(env["OG_APPROVAL_COMMENT"]),
            "publisher": env["GITHUB_SHA"]}


def request(revision, digest, version, publisher):
    require(type(version) is int and 10043 < version <= 2100000000 and
            re.fullmatch("[0-9a-f]{40}", revision) and
            re.fullmatch("[0-9a-f]{40}", publisher) and
            re.fullmatch("[0-9a-f]{64}", digest))
    return {"action": "authorize-reserve-sign-publish-v1", "repository": SOURCE_REPO,
            "source_commit": revision, "input_sha256": digest,
            "package": PACKAGE, "certificate_sha256": CERTIFICATE,
            "publisher_commit": publisher, "build": dict(BUILD), "version_code": version,
            "channel": "private-og", "delivery": "closed"}


def approval_text(data):
    return "FORMFORGE OG PRIVATE RELEASE v1\n" + canonical(data)


def verify_comment(comment, number, pr, expected, now):
    author = comment["user"]
    require(comment["id"] == number and author["type"] == "User"
            and author["id"] == AMAN and not comment.get("performed_via_github_app")
            and comment["issue_url"] == f"https://api.github.com/repos/{SOURCE_REPO}/issues/{pr['number']}"
            and comment["created_at"] == comment["updated_at"]
            and pr["merge_commit_sha"] == expected["source_commit"]
            and utc(pr["merged_at"]) <= utc(comment["created_at"])
            and 0 <= (now - utc(comment["created_at"])).total_seconds() < TTL_SECONDS
            and comment["body"].replace("\r\n", "\n") == approval_text(expected))


def verify_live(api, env, pr, plan):
    """Never trust dispatch text, a saved response, or a prior gate decision."""
    ctx = context(env)
    require(plan["authority"] == ctx)
    expected = request(plan["revision"], plan["input_sha256"], plan["version"], ctx["publisher"])
    require(api(f"repos/{PUBLIC_HISTORY_REPO}/git/ref/heads/main")["object"]["sha"] == ctx["publisher"])
    comment = api(f"repos/{SOURCE_REPO}/issues/comments/{ctx['approval']}")
    verify_comment(comment, ctx["approval"], pr, expected, datetime.now(timezone.utc))
    login = comment["user"]["login"]
    require(re.fullmatch("[A-Za-z0-9-]+", login))
    permission = api(f"repos/{SOURCE_REPO}/collaborators/{login}/permission")
    require(permission["user"]["id"] == AMAN and
            permission["permission"] in ("admin", "maintain", "write"))


def verify_reservation(api, plan):
    name = f"tags/formforge-reserved-{plan['version']}"
    ref = api(f"repos/{SOURCE_REPO}/git/ref/{name}")
    require(ref["ref"] == f"refs/{name}" and ref["object"]["type"] == "commit"
            and ref["object"]["sha"] == plan["revision"])
