"""No network or Android build. All repositories, approvals and files are fixtures."""
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from unittest import TestCase, main
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "automatic-og-release"))
sys.path.insert(0, str(HERE))
import authorization as auth
import distribution as channels
import policy
import publisher as pipeline

SOURCE = "a" * 40
CONTROL = "b" * 40
TREE = b"100644 blob " + b"c" * 40 + b"\tlib/main.dart\0"
ROOT = "repos/" + policy.SOURCE_REPO
DIGEST = policy.input_digest(TREE)
ORIGIN = "refs/tags/formforge-reserved-10045"
RESERVED = "refs/tags/formforge-reserved-10046"
DELIVERY = "refs/tags/formforge-dev-10046"


def stamp(seconds=0):
    return (datetime.now(timezone.utc) - timedelta(seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%SZ")


def comment(number, body, author=auth.AMAN, age=3):
    issued = stamp(age)
    return {"id": number, "created_at": issued, "updated_at": issued,
            "user": {"type": "User", "id": author, "login": "fixture"},
            "issue_url": f"https://api.github.com/{ROOT}/issues/42", "body": body}


def environment(folder):
    return {
        "GITHUB_ACTIONS": "true", "GITHUB_REPOSITORY": policy.PUBLIC_HISTORY_REPO,
        "GITHUB_ACTOR_ID": str(auth.JISHAN), "GITHUB_SHA": CONTROL,
        "GITHUB_WORKFLOW_REF": f"{policy.PUBLIC_HISTORY_REPO}/{auth.WORKFLOW}@refs/heads/main",
        "GITHUB_REF": "refs/heads/main", "GITHUB_EVENT_NAME": "workflow_dispatch",
        "GITHUB_RUN_ID": "95", "GITHUB_RUN_ATTEMPT": "1", "OG_APPROVAL_COMMENT": "6",
        "FORMFORGE_CONTROLLED_RELEASES_ENABLED": "true",
        "GITHUB_ENV": str(folder / "env"), "GITHUB_OUTPUT": str(folder / "output"),
        "RUNNER_TEMP": str(folder), "BUILD_NUMBER": "10046", "APP_VERSION": "2.0.3",
        "OG_MIN_API": "24",
    }


class GateTests(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.state = self.root / "receipt"
        self.enterContext(redirect_stdout(io.StringIO()))
        self.enterContext(patch.dict(os.environ, environment(self.root), clear=True))
        self.plan = auth.request(SOURCE, DIGEST, 10046, CONTROL)
        self.grant = comment(6, auth.approval_text(self.plan))
        self.pr = {"number": 42, "merged_at": stamp(6000), "merge_commit_sha": SOURCE,
                   "head": {"sha": "e" * 40}, "user": {"login": "author"},
                   "base": {"ref": "main", "repo": {"full_name": policy.SOURCE_REPO}}}
        self.refs = {ORIGIN: "0" * 40}
        self.releases = []
        self.members = [{"id": auth.AMAN}, {"id": auth.JISHAN}]
        self.patch = self.enterContext(patch.object(pipeline, "api", side_effect=self.api))
        self.enterContext(patch.object(pipeline, "git", side_effect=self.git))
        self.enterContext(patch.object(pipeline, "run", side_effect=self.command))
        self.tags_at_read = None
        self.actions = []
        self.draft = None
        self.upload = {}
        self.revoke_after_download = False
        self.source = SOURCE
        self.control = CONTROL

    def git(self, work, cmd, *args):
        return {"rev-parse": SOURCE.encode(), "ls-tree": TREE, "diff": b""}[cmd]

    def api(self, path, body=None):
        path = path.split("?")[0]
        if path == f"repos/{policy.PUBLIC_HISTORY_REPO}/git/ref/heads/main":
            return {"object": {"sha": self.control}}
        if path.startswith(f"repos/{policy.PUBLIC_HISTORY_REPO}/"):
            self.assertIsNone(body)
            return []
        self.assertTrue(path.startswith(ROOT))
        suffix = path[len(ROOT):]
        if suffix == "":
            return {"full_name": policy.SOURCE_REPO, "private": True}
        if suffix == "/collaborators":
            return self.members
        if suffix == "/branches/main":
            return {"commit": {"sha": self.source}}
        if suffix == f"/commits/{SOURCE}/pulls":
            return [self.pr]
        if suffix == "/pulls/42/reviews":
            return [{"user": {"type": "User", "login": "reviewer"},
                     "state": "APPROVED", "commit_id": self.pr["head"]["sha"]}]
        if suffix.endswith("/permission"):
            return {"permission": "write", "user": {"id": auth.AMAN}}
        if suffix == "/issues/comments/6":
            return self.grant
        if suffix == "/git/matching-refs/tags/":
            return [{"ref": ref} for ref in (self.tags_at_read or self.refs)]
        if suffix.startswith("/git/ref/tags/"):
            ref = "refs/" + suffix.split("/git/ref/")[1]
            return {"ref": ref, "object": {"type": "commit", "sha": self.refs[ref]}}
        if suffix == "/git/refs":
            ref = body["ref"]
            if ref in self.refs:
                raise RuntimeError("422 already reserved")
            self.refs[ref] = body["sha"]
            self.actions.append(ref)
            return {"ref": ref, "object": {"sha": self.refs[ref]}}
        if suffix == "/releases" and body is None:
            return self.releases
        if suffix == "/releases" and body:
            self.draft = {**body, "id": 101, "prerelease": False}
            self.releases.append(self.draft)
            return self.draft
        if suffix == "/releases/101":
            return {**self.draft, "assets": [
                {"id": k, "name": value[0], "state": "uploaded", "size": len(value[1])}
                for k, value in self.upload.items()]}
        self.fail(path)

    def command(self, args, **kwargs):
        if args[:3] == ["gh", "release", "upload"]:
            for number, file in enumerate(args[4:args.index("--repo")], 1):
                self.upload[number] = (Path(file).name, Path(file).read_bytes())
            return b""
        if "/assets/" in args[2]:
            if self.revoke_after_download:
                self.grant["body"] = "REVOKED"
            return self.upload[int(args[2].split("/")[-1])][1]
        self.assertIn("PATCH", args)
        self.actions.append("publish")
        return json.dumps({**self.draft, "draft": False}).encode()

    def reserve(self):
        pipeline.plan(self.root, self.state)

    def sign_boundary(self):
        pipeline.pre_sign(self.root, self.state)

    def synthetic(self):
        self.reserve()
        self.sign_boundary()
        apk = self.root / "FORMFORGE.apk"
        apk.write_bytes(b"synthetic bytes only")
        (self.root / "verified.sha256").write_text(channels.checksum(apk))
        (self.root / "FORMFORGE-LICENSE.txt").write_text("fixture")

    def test_events_off_wrong_actor_missing_approval_and_reruns_fail_before_allocation(self):
        for key, values in {
            "GITHUB_EVENT_NAME": ["schedule", "repository_dispatch", "push", "pull_request"],
            "GITHUB_ACTOR_ID": ["100"], "GITHUB_RUN_ATTEMPT": ["2"],
            "GITHUB_REF": ["refs/heads/alternate"], "GITHUB_WORKFLOW_REF": ["other"],
            "OG_APPROVAL_COMMENT": ["", "1/other"], "FORMFORGE_CONTROLLED_RELEASES_ENABLED": ["false"],
        }.items():
            for value in values:
                with self.subTest(key=key, value=value), patch.dict(os.environ, {key: value}):
                    self.assertRaises(RuntimeError, self.reserve)
        self.patch.assert_not_called()
        self.assertFalse(self.actions)

    def test_incomplete_wrong_channel_wrong_pin_and_wrong_build_rejected(self):
        for field in self.plan:
            self.grant = comment(6, auth.approval_text({**self.plan, field: "wrong"}))
            with self.subTest(field=field):
                self.assertRaises(RuntimeError, self.reserve)
        self.assertFalse(self.actions)

    def test_expiry_edits_wrong_author_wrong_pr_and_future_grants_denied(self):
        body = self.grant["body"]
        for invalid in [comment(6, body, age=2701), comment(6, body, age=-300),
                        comment(6, body, auth.JISHAN), comment(7, body),
                        {**comment(6, body), "updated_at": stamp(1)},
                        {**comment(6, body), "issue_url": "wrong"}]:
            self.grant = invalid
            self.assertRaises(RuntimeError, self.reserve)
        self.assertEqual(self.refs, {ORIGIN: "0" * 40})

    def test_candidate_access_fails_closed_if_collaborators_expand(self):
        self.members.append({"id": 3})
        self.assertRaises(RuntimeError, self.reserve)
        self.assertFalse(self.actions)

    def test_two_runners_same_snapshot_and_approval_cannot_allocate_twice(self):
        self.tags_at_read = [ORIGIN]
        self.reserve()
        second = self.root / "second"
        with patch.dict(os.environ, GITHUB_RUN_ID="99"):
            self.assertRaises(RuntimeError, pipeline.plan, self.root, second)
            self.assertRaises(RuntimeError, self.sign_boundary)
        self.tags_at_read = None
        self.assertRaises(RuntimeError, pipeline.plan, self.root, second)
        self.assertFalse(second.exists())
        self.assertEqual(self.actions, [RESERVED])

    def test_moved_source_publisher_reservation_changed_or_revocation_blocks_signing(self):
        self.reserve()
        for field in ["source", "control"]:
            original = getattr(self, field)
            setattr(self, field, "f" * 40)
            self.assertRaises(RuntimeError, self.sign_boundary)
            setattr(self, field, original)
        self.refs[RESERVED] = "f" * 40
        self.assertRaises(RuntimeError, self.sign_boundary)
        self.refs[RESERVED] = SOURCE
        with patch.dict(os.environ, BUILD_NUMBER="10047"):
            self.assertRaises(RuntimeError, self.sign_boundary)
        self.grant["body"] = "revoked"
        self.assertRaises(RuntimeError, self.sign_boundary)
        self.assertEqual(self.actions, [RESERVED])

    def test_corrupt_local_apk_and_unsigned_state_cannot_publish(self):
        self.reserve()
        self.assertRaises(RuntimeError, pipeline.publish, self.root, self.state)
        self.sign_boundary()
        (self.root / "verified.sha256").write_text("0" * 64)
        (self.root / "FORMFORGE.apk").write_bytes(b"changed")
        self.assertRaises(RuntimeError, pipeline.publish, self.root, self.state)
        self.assertEqual(self.actions, [RESERVED])

    def test_revocation_before_draft_and_after_upload(self):
        self.synthetic()
        with patch.dict(self.grant, body="revoked"):
            self.assertRaises(RuntimeError, pipeline.publish, self.root, self.state)
        self.assertEqual(self.actions, [RESERVED])
        self.revoke_after_download = True
        self.assertRaises(RuntimeError, pipeline.publish, self.root, self.state)
        self.assertEqual(self.actions, [RESERVED, DELIVERY])
        self.assertTrue(self.draft["draft"])

    def test_one_private_release_compatible_with_existing_reader_and_no_repeat(self):
        self.synthetic()
        self.assertRaises(RuntimeError, self.sign_boundary)
        pipeline.publish(self.root, self.state)
        self.assertRaises(RuntimeError, pipeline.publish, self.root, self.state)
        self.assertEqual(self.actions, [RESERVED, DELIVERY, "publish"])
        legacy = policy.release_record({**self.api(ROOT + "/releases/101"), "draft": False})
        record = channels.read_metadata(json.loads((self.root / "FORMFORGE-candidate.json").read_text()))
        self.assertEqual(legacy["apk_sha256"], record.apk_sha256)
        self.assertEqual(record.digest(), json.loads(self.state.read_text())["metadata_sha256"])

    def test_workflow_only_manual_and_guard_precedes_signing_secrets(self):
        template = HERE / "free-android-updates.yml"
        if not template.exists():
            template = HERE.parents[1] / ".github/workflows/free-android-updates.yml"
        s = template.read_text()
        for event in ["schedule:", "repository_dispatch:", "pull_request:", "push:"]:
            self.assertNotIn(event, s)
        self.assertIn("workflow_dispatch:", s)
        self.assertIn("github.run_attempt == '1'", s)
        self.assertLess(s.index(" pre-sign "), s.index("secrets.OG_GATE_FORMFORGE_KEYSTORE"))
        self.assertIn("environment: og-release", s)
        self.assertIn("OG_MIN_API=", s)
        self.assertIn("verified.sha256", s)
        for key in ("FORMFORGE_PRIVATE_BETA=true", "FORMFORGE_OG_RELEASE=premium",
                    "FORMFORGE_HEALTH_CONNECT_IMPORT=false", auth.BUILD["flutter"]):
            self.assertIn(key, s)


    def test_ambiguous_draft_and_overtaken_version_stop(self):
        self.releases.append({"draft": True, "tag_name": "formforge-dev-10045"})
        self.assertRaises(RuntimeError, self.reserve)
        self.releases.clear()
        self.reserve()
        self.refs["refs/tags/formforge-reserved-10047"] = SOURCE
        self.assertRaises(RuntimeError, self.sign_boundary)
        self.assertEqual(self.actions, [RESERVED])

    def test_receipt_is_never_adopted_after_an_ambiguous_post(self):
        def lose_reply(path, body=None):
            result = self.api(path, body)
            if path.endswith("/git/refs"):
                raise RuntimeError("ambiguous create result")
            return result

        self.patch.side_effect = lose_reply
        self.assertRaises(RuntimeError, self.reserve)
        self.assertFalse(self.state.exists())
        self.assertRaises(RuntimeError, self.reserve)
        self.assertEqual(self.actions, [RESERVED])


class PromotionTests(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.apk = Path(tmp.name) / "test.bin"
        self.apk.write_bytes(b"original bytes")
        self.original = channels.Release("2.0.3", 10046, SOURCE, channels.checksum(self.apk),
                                         self.apk.stat().st_size, 24, "Notes", "d" * 64)
        self.setup_decisions()

    def setup_decisions(self):
        device = channels.decision_text("accept-device", self.original)
        accept = channels.decision_text("promote-stable", self.original)
        self.decisions = {1: comment(1, device, auth.AMAN, 20),
                          2: comment(2, device, auth.JISHAN, 16),
                          3: comment(3, accept, auth.AMAN, 10)}

    def fetch(self, path):
        return self.decisions[int(path.split("/")[-1])]

    def stable(self):
        return channels.stable(self.original, self.apk, fetch=self.fetch,
                               pr=42, aman_test=1, jishan_test=2, approval=3)

    def public(self, value):
        return channels.public(value, self.apk, fetch=self.fetch,
                               trusted_stable_digest=self.stable().digest(), pr=42, approval=4)

    def test_no_skip_and_two_distinct_physical_acceptances(self):
        self.assertRaises(RuntimeError, self.public, self.original)
        with patch.dict(self.decisions[2]["user"], id=auth.AMAN):
            self.assertRaises(RuntimeError, self.stable)
        with patch.dict(self.decisions[3], body="unrelated"):
            self.assertRaises(RuntimeError, self.stable)
        self.original = channels.replace(self.original, update_contract="dual-delivery-v1")
        self.setup_decisions()
        with patch.dict(self.decisions, {4: comment(4, "unrelated")}):
            self.assertRaises(RuntimeError, self.public, self.stable())

    def test_metadata_and_artifact_tampering(self):
        for key in ["download_ref", "package", "certificate_sha256"]:
            self.assertRaises(RuntimeError, channels.read_metadata, {**self.original.metadata(), key: "wrong"})
        self.apk.write_bytes(b"tampered bytes")
        self.assertRaises(RuntimeError, self.stable)

    def test_current_private_reader_cannot_be_relabelled_public(self):
        accepted = self.stable()
        self.decisions[4] = comment(4, channels.decision_text("authorize-public", accepted))
        self.assertRaises(RuntimeError, self.public, accepted)
        self.assertRaises(RuntimeError, channels.replace, accepted, channel="public")

    def test_no_private_discovery_and_same_bytes_promoted(self):
        # Simulate a later app with both delivery mechanisms paired before UAT.
        self.original = channels.replace(self.original, update_contract="dual-delivery-v1")
        self.setup_decisions()
        accepted = self.stable()
        self.decisions[4] = comment(4, channels.decision_text("authorize-public", accepted))
        release = self.public(accepted)
        for item in (self.original, accepted):
            self.assertIsNone(channels.discover(item, trusted_public_digest=item.digest(), installed_code=1))
        self.assertIsNone(channels.discover(release, trusted_public_digest=accepted.digest(), installed_code=1))
        self.assertIsNone(channels.discover(release, trusted_public_digest=release.digest(), installed_code=10046))
        visible = channels.discover(release, trusted_public_digest=release.digest(), installed_code=10045)
        self.assertEqual(visible["apk_sha256"], self.original.apk_sha256)
        self.assertEqual(visible["previous_sha256"], accepted.digest())
        self.assertEqual(accepted.previous_sha256, self.original.digest())
        self.assertEqual(visible["download_ref"], f"/downloads/formforge/10046/{self.original.apk_sha256}.apk")
        self.assertEqual(channels.read_metadata(visible), release)


if __name__ == "__main__":
    main()
