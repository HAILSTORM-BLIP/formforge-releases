"""Offline channel policy. No release, website, broker or deployment calls."""
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import re

from authorization import AMAN, JISHAN, TTL_SECONDS, canonical, require, utc
from policy import CERTIFICATE, PACKAGE, SOURCE_REPO


def checksum(path):
    with Path(path).open("rb") as stream:
        digest = sha256()
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


@dataclass(frozen=True)
class Release:
    version_name: str
    version_code: int
    source_commit: str
    apk_sha256: str
    apk_bytes: int
    min_android_api: int
    release_notes: str
    build_sha256: str
    # Today's OG accepts only the private broker. A future compatible build
    # must declare dual delivery before testing, never by relabelling an APK.
    update_contract: str = "private-broker-v1"
    package: str = PACKAGE
    certificate_sha256: str = CERTIFICATE
    channel: str = "private-candidate"
    previous_sha256: str = ""
    schema: str = "formforge.og.distribution.v2"
    schema_version: int = 2
    released_at: str = field(default_factory=lambda: datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    minimum_supported_code: int | None = None

    def __post_init__(self):
        require(self.channel in ("private-candidate", "accepted-stable", "public")
                and self.update_contract in ("private-broker-v1", "dual-delivery-v1")
                and (self.channel != "public" or self.update_contract == "dual-delivery-v1")
                and self.schema == "formforge.og.distribution.v2"
                and type(self.schema_version) is int and self.schema_version == 2
                and utc(self.released_at) <= datetime.now(timezone.utc)
                and (self.minimum_supported_code is None or (
                    type(self.minimum_supported_code) is int and
                    0 < self.minimum_supported_code <= self.version_code))
                and self.package == PACKAGE and self.certificate_sha256 == CERTIFICATE
                and type(self.version_code) is int and 10043 < self.version_code <= 2100000000
                and type(self.min_android_api) is int and self.min_android_api > 0
                and type(self.apk_bytes) is int and 0 < self.apk_bytes <= 536870912
                and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", self.version_name)
                and re.fullmatch("[0-9a-f]{40}", self.source_commit)
                and re.fullmatch("[0-9a-f]{64}", self.apk_sha256)
                and re.fullmatch("[0-9a-f]{64}", self.build_sha256)
                and isinstance(self.release_notes, str) and 0 < len(self.release_notes.strip()) <= 2000)
        require(self.previous_sha256 == "" if self.channel == "private-candidate"
                else re.fullmatch("[0-9a-f]{64}", self.previous_sha256))

    def metadata(self):
        # Neither URLs supplied by an operator nor private download credentials.
        references = {
            "private-candidate": f"private-og:{self.version_code}",
            "accepted-stable": f"vault:sha256:{self.apk_sha256}",
            "public": f"/downloads/formforge/{self.version_code}/{self.apk_sha256}.apk",
        }
        return {**asdict(self), "download_ref": references[self.channel]}

    def digest(self):
        return sha256(canonical(self.metadata()).encode()).hexdigest()

    def verify(self, apk):
        require(Path(apk).stat().st_size == self.apk_bytes and checksum(apk) == self.apk_sha256)


def read_metadata(data):
    require(set(data) == set(Release.__dataclass_fields__) | {"download_ref"})
    values = dict(data)
    values.pop("download_ref")
    release = Release(**values)
    require(canonical(data) == canonical(release.metadata()))
    return release


def decision_text(action, release):
    require(action in ("accept-device", "promote-stable", "authorize-public"))
    return f"FORMFORGE OG {action} {release.digest()}"


def decision(fetch, comment_id, actor, pr_number, action, release, now):
    # fetch is a trusted private GitHub GET adapter, never a client-supplied
    # assertion. This reference adapter is used only by offline promotion tests.
    require(type(comment_id) is int and comment_id > 0 and type(pr_number) is int and pr_number > 0)
    item = fetch(f"repos/{SOURCE_REPO}/issues/comments/{comment_id}")
    require(item["id"] == comment_id and item["user"]["id"] == actor
            and item["user"]["type"] == "User" and not item.get("performed_via_github_app")
            and item["issue_url"] == f"https://api.github.com/repos/{SOURCE_REPO}/issues/{pr_number}"
            and item["updated_at"] == item["created_at"]
            and item["body"] == decision_text(action, release))
    created = utc(item["created_at"])
    limit = 7 * 86400 if action == "accept-device" else TTL_SECONDS
    require(0 <= (now - created).total_seconds() < limit)
    return created


def stable(candidate, apk, *, fetch, pr, aman_test, jishan_test, approval):
    require(candidate.channel == "private-candidate")
    candidate.verify(apk)
    now = datetime.now(timezone.utc)
    a = decision(fetch, aman_test, AMAN, pr, "accept-device", candidate, now)
    j = decision(fetch, jishan_test, JISHAN, pr, "accept-device", candidate, now)
    require(decision(fetch, approval, AMAN, pr, "promote-stable", candidate, now) >= max(a, j))
    return replace(candidate, channel="accepted-stable", previous_sha256=candidate.digest())


def public(accepted, apk, *, trusted_stable_digest, fetch, pr, approval):
    # trusted_stable_digest comes from the locked acceptance ledger.
    require(accepted.channel == "accepted-stable" and accepted.digest() == trusted_stable_digest
            and accepted.update_contract == "dual-delivery-v1")
    accepted.verify(apk)
    decision(fetch, approval, AMAN, pr, "authorize-public", accepted, datetime.now(timezone.utc))
    return replace(accepted, channel="public", previous_sha256=accepted.digest())


def discover(release, *, trusted_public_digest, installed_code):
    # The only future website/updater projection. Its trust anchor is external
    # to the candidate metadata. No fallback to "latest" in a GitHub feed.
    if (release.channel != "public" or release.digest() != trusted_public_digest
            or release.version_code <= installed_code):
        return None
    return release.metadata()
