import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("policy", HERE / "policy.py")
policy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(policy)
sys.modules["policy"] = policy
spec = importlib.util.spec_from_file_location("automatic_publisher", HERE / "publisher.py")
publisher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(publisher)
REVISION = "a" * 40
HEAD = "b" * 40
TREE = b"100644 blob " + b"c" * 40 + b"\tlib/main.dart\0"


def pr():
    return {"merged_at": "2026-12-27T00:00:00Z", "merge_commit_sha": REVISION,
            "base": {"ref": "main", "repo": {"full_name": policy.SOURCE_REPO}},
            "head": {"sha": HEAD}, "user": {"login": "author"}}


def review(state="APPROVED", commit=HEAD, login="reviewer", order=1):
    return {"id": order, "submitted_at": str(order), "state": state,
            "commit_id": commit, "user": {"login": login, "type": "User"}}


def release():
    record = {"schema": 1, "channel": "private-og", "source_commit": REVISION,
              "input_sha256": policy.input_digest(TREE), "version_code": 10044,
              "version_name": "2.0.3", "package": policy.PACKAGE,
              "certificate_sha256": policy.CERTIFICATE, "profile": "premium",
              "advanced_capabilities": False, "apk_sha256": "d" * 64, "apk_bytes": 12}
    return {"draft": False, "prerelease": False, "tag_name": "formforge-dev-10044",
            "body": policy.MARKER + json.dumps(record), "assets": [
                {"name": "FORMFORGE.apk", "state": "uploaded", "size": 12},
                {"name": "FORMFORGE-update.json", "state": "uploaded", "size": 500}]}


class PolicyTests(unittest.TestCase):
    def test_reserved_private_pair_and_history(self):
        self.assertEqual(policy.next_version([]), 10044)
        self.assertEqual(policy.next_version(["formforge-preview-10049", "refs/tags/formforge-reserved-10052"]), 10053)
        with self.assertRaises(ValueError):
            policy.next_version(["formforge-dev-2100000000"])
        with self.assertRaises(ValueError):
            policy.next_version(["formforge-unknown-10099"])

    def test_documentation_tests_and_sql_do_not_rebuild(self):
        extra = (b"100644 blob " + b"e" * 40 + b"\tscripts/hybrid/M03.md\0"
                 + b"100644 blob " + b"f" * 40 + b"\tsupabase/migrations/future.sql\0")
        self.assertEqual(policy.input_digest(TREE), policy.input_digest(TREE + extra))
        for path in ("lib/main.dart", "android/app/build.gradle.kts", "assets/font.ttf",
                     "pubspec.yaml", "pubspec.lock", "unknown-build-input"):
            self.assertTrue(policy.app_input(path))
        self.assertNotEqual(policy.input_digest(TREE), policy.input_digest(TREE.replace(b"c" * 40, b"d" * 40)))

    def test_approved_merge_only(self):
        self.assertTrue(policy.approved_main(pr(), [review()], REVISION))
        self.assertFalse(policy.approved_main(pr(), [], REVISION))
        self.assertFalse(policy.approved_main(pr(), [review(commit="e" * 40)], REVISION))
        self.assertFalse(policy.approved_main(pr(), [review(login="author")], REVISION))
        self.assertFalse(policy.approved_main(pr(), [review(), review("DISMISSED", order=2)], REVISION))
        self.assertFalse(policy.approved_main(pr(), [review(), review("CHANGES_REQUESTED", order=2)], REVISION))
        for field in ("merged_at", "merge_commit_sha"):
            candidate = pr()
            candidate[field] = None
            self.assertFalse(policy.approved_main(candidate, [review()], REVISION))

    def test_last_valid_reviewer_decision(self):
        self.assertTrue(policy.approved_main(pr(), [review(), review("COMMENTED", order=2)], REVISION))
        self.assertTrue(policy.approved_main(pr(), [review("CHANGES_REQUESTED"), review(order=2)], REVISION))

    def test_no_draft_or_incomplete_feed(self):
        self.assertIsNotNone(policy.release_record(release()))
        for field in ("draft", "prerelease"):
            candidate = release()
            candidate[field] = True
            self.assertIsNone(policy.release_record(candidate))
        for assets in ([], [{"name": "FORMFORGE.apk", "state": "new", "size": 12}]):
            candidate = release()
            candidate["assets"] = assets
            self.assertIsNone(policy.release_record(candidate))

    def test_wrong_profile_package_signer_never_discovered(self):
        for field, value in (("profile", "restricted"), ("channel", "public"),
                             ("package", "com.example.fitness_app.dev"),
                             ("certificate_sha256", "0" * 64), ("advanced_capabilities", True)):
            candidate = release()
            record = json.loads(candidate["body"][len(policy.MARKER):])
            record[field] = value
            candidate["body"] = policy.MARKER + json.dumps(record)
            self.assertIsNone(policy.release_record(candidate))

    def test_duplicate_source_and_docs_only_input_skip(self):
        self.assertTrue(policy.already_delivered([release()], REVISION, "0" * 64))
        self.assertTrue(policy.already_delivered([release()], "e" * 40, policy.input_digest(TREE)))
        self.assertFalse(policy.already_delivered([release()], "e" * 40, "0" * 64))

    def test_approved_revert_is_delivered_as_new_version(self):
        newer = release()
        record = json.loads(newer["body"][len(policy.MARKER):])
        record.update(version_code=10045, source_commit="f" * 40, input_sha256="0" * 64)
        newer["body"] = policy.MARKER + json.dumps(record)
        newer["tag_name"] = "formforge-dev-10045"
        self.assertFalse(policy.already_delivered([newer, release()], "e" * 40, policy.input_digest(TREE)))

    def test_private_destination_fail_closed(self):
        with patch.object(publisher, "api", return_value={"full_name": policy.SOURCE_REPO, "private": False}):
            with self.assertRaises(RuntimeError):
                publisher.private_target()

    def test_outsider_approval_cannot_authorize_signing(self):
        candidate = pr()
        candidate["number"] = 1
        def api(path, body=None):
            return {"commit": {"sha": REVISION}} if path.endswith("/main") else {"permission": "read"}
        def pages(path):
            return [review()] if path.endswith("reviews") else [candidate]
        with patch.object(publisher, "api", side_effect=api), patch.object(publisher, "pages", side_effect=pages):
            with self.assertRaises(RuntimeError):
                publisher.assert_approved(REVISION)

    def test_duplicate_plan_never_reserves_version(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder)
            with patch.dict(os.environ, GITHUB_OUTPUT=str(target / "output")), \
                    patch.object(publisher, "private_target"), patch.object(publisher, "assert_approved"), \
                    patch.object(publisher, "git", side_effect=[REVISION.encode(), TREE]), \
                    patch.object(publisher, "pages", return_value=[release()]), \
                    patch.object(publisher, "api") as api:
                publisher.plan(target, target / "state")
                api.assert_not_called()
                self.assertEqual((target / "output").read_text(), "build=false\n")

    def test_workflow_setup_gate_and_private_policy(self):
        text = (HERE.parents[1] / ".github/workflows/free-android-updates.yml").read_text()
        self.assertIn("vars.FORMFORGE_AUTOMATIC_RELEASES_ENABLED == 'true'", text)
        self.assertIn("cancel-in-progress: false", text)
        self.assertIn("group: formforge-android-release", text)
        self.assertIn("contents: read", text)
        self.assertIn("FORMFORGE_OG_RELEASE=premium", text)
        self.assertIn("FORMFORGE_RELEASE_REPO: ''", text)
        self.assertIn("StrictHostKeyChecking=yes", text)
        self.assertNotIn("supabase db push", text)
        self.assertNotIn("--clobber", text)
        self.assertNotIn("PUBLISH_PUBLIC_APK", text)

    def test_corrupt_upload_never_advances_feed(self):
        self._publication(corrupt=True)

    def test_verified_upload_precedes_private_feed_switch(self):
        self._publication(corrupt=False)

    def _publication(self, corrupt):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            apk = root / "FORMFORGE.apk"
            apk.write_bytes(b"synthetic upload fixture")
            (root / "FORMFORGE-LICENSE.txt").write_text("fixture")
            state = root / "plan.json"
            state.write_text(json.dumps({"revision": REVISION, "version": 10044, "input_sha256": policy.input_digest(TREE)}))
            events = []
            def api(path, body=None):
                if path.endswith("formforge-dev-10044"):
                    return {"assets": [{"name": n, "state": "uploaded", "size": (root / n).stat().st_size}
                                       for n in ("FORMFORGE.apk", "FORMFORGE-update.json", "FORMFORGE-LICENSE.txt")]}
                return {}
            def run(args, **kwargs):
                events.append(args[:3])
                if args[:3] == ["gh", "release", "download"]:
                    name = args[args.index("--pattern") + 1]
                    downloaded = Path(args[args.index("--dir") + 1]) / name
                    downloaded.write_bytes(b"corrupt" if corrupt else (root / name).read_bytes())
                return b""
            with patch.dict(os.environ, RUNNER_TEMP=folder, APP_VERSION="2.0.3"), \
                    patch.object(publisher, "private_target"), patch.object(publisher, "assert_approved"), \
                    patch.object(publisher, "git", return_value=TREE), \
                    patch.object(publisher, "version_identifiers", return_value=["refs/tags/formforge-reserved-10044"]), \
                    patch.object(publisher, "pages", return_value=[]), \
                    patch.object(publisher, "api", side_effect=api), patch.object(publisher, "run", side_effect=run):
                if corrupt:
                    with self.assertRaises(RuntimeError):
                        publisher.publish(root, state)
                    self.assertNotIn(["gh", "release", "edit"], events)
                else:
                    publisher.publish(root, state)
                    self.assertEqual(events[-1], ["gh", "release", "edit"])
                    self.assertGreater(events.index(["gh", "release", "edit"]), events.index(["gh", "release", "download"]))


if __name__ == "__main__":
    unittest.main()
