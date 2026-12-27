# Private automatic OG publisher — M03.7B

Prepared from accepted application engineering commit
`718df04de50e7230dbdd55016cc8b6d1c0d910ac` on `feature/m03-og-first`.
Portable policy/publisher sources were initially copied byte-for-byte from that
source, with the test workflow lookup adapted to the real deployment path.
The M03.8A correction and extended regression evidence are recorded below.
The original publisher main is `2d34a27e23542500334a89816d020a3a9e8587fb`;
its workflow blob is `4c32ad8df65fad34969cd6a79a8e4f0887bfefe7`.
This PR does not merge application PR #13 or enable automatic releases.

## Verified setup state

- The current credential has push permission on both repositories, without admin.
- Legacy publisher workflow 433756814 is `disabled_manually`; no active runs.
- Both main branches report `protected: true`. Jishan's accepted M03.7A report
  supplies administrator rule verification; this credential cannot independently
  read classic rule details. No protections are replaced or weakened here.
- Publisher variables list is empty. Therefore
  `FORMFORGE_AUTOMATIC_RELEASES_ENABLED` is unset, and both workflow and runner
  deny release execution. Preserve that state (or explicitly false).
- Existing signing/source/client configuration secret names are present. Their
  values were neither retrieved nor changed. The new private publisher token is
  not provisioned. The broker and its read token remain undeployed/unprovisioned.
- Both version-code records were read without allocation. 10042/10043 remain
  reserved. 10044 is provisional until the next serialized reservation check.

The small verification workflow runs mocked Python policy tests with a read-only
job token, no signing secrets and no production connection. It cannot build,
sign, reserve versions or publish. The replacement publisher itself has no PR
or push trigger and still checks repository, main ref and the closed setup flag.

## Broker selection and exact configuration

Use the existing original Supabase project's Edge Functions service. The mobile
reader already pins its origin; another provider would add an unnecessary
service and require another application change. No database or Storage bucket,
table, policy, trigger or migration is needed. No paid plan is approved.

Proposed function: `private-og-update`, original project
`mmjqaylstfbnmijcpfkl`, with `verify_jwt=true`. Reviewed files are in the private
application repository at `scripts/automatic-og-release/private-channel/`:
`index.ts`, `handler.mjs`, `deployment.toml`. Copy only those function sources to
the separately approved deployment workspace. Do not deploy the application
repository wholesale or enable Supabase branch/migration deployment.

Public mobile routes:

```text
GET https://mmjqaylstfbnmijcpfkl.supabase.co/functions/v1/private-og-update
GET https://mmjqaylstfbnmijcpfkl.supabase.co/functions/v1/private-og-update/download/<current-code>
```

Both require the current user JWT in Authorization and the existing publishable
client key in apikey. The handler also validates the live Auth user and a strict
server-side allowlist. Public registration alone never permits updates. Keep
gateway JWT validation; any actual incompatibility requires separate review.

Server settings, entered privately in the project's Edge secret configuration:

| Setting | Required value/source |
| --- | --- |
| SUPABASE_URL | Existing platform-provided exact original project URL |
| SUPABASE_ANON_KEY | Existing platform-provided low-privilege client key |
| FORMFORGE_PRIVATE_UPDATE_CHANNEL_ENABLED | false until authorized activation |
| FORMFORGE_PRIVATE_BETA_USERS | Fresh approved developer Auth UUIDs, comma-separated, provided privately by owner |
| FORMFORGE_GITHUB_RELEASE_READ_TOKEN | New private-repository contents-read-only credential |

Never request tokens or account UUIDs in PRs/chat. Never use a service-role key,
database password, signing key or the current broad desktop token for this
broker. Do not include an old retired identity. If the second developer has no
fresh account yet, retain only the verified fresh developer until a separately
confirmed allowlist update; do not broaden access to all authenticated users.

The broker verifies the private repository and latest complete release record,
then streams the exact APK. A signed CDN redirect stays server-side; GitHub
credentials are stripped on the redirect. Neither tokens nor signed asset URLs
reach the client, URLs or logs. Metadata/bytes are not cached publicly. Older or
unapproved versions and arbitrary asset routes are refused.

Supabase documents 256 MB worker memory and a 150-second Free worker lifetime.
This implementation streams rather than buffers an APK, and bounds the asset
fetch to 120 seconds. Owner must confirm existing free quota/egress headroom and
no paid overage before deployment. Actual gateway streaming, cold-start timing,
slow-link interruption and both-user authorization remain live deployment
checks. If free-tier delivery cannot meet them, stop for a scoped decision;
do not upgrade a plan, change provider or relax integrity checks automatically.

References: [Edge limits](https://supabase.com/docs/guides/functions/limits),
[Edge pricing](https://supabase.com/docs/guides/functions/pricing),
[Auth headers](https://supabase.com/docs/guides/functions/auth-headers).

## Publisher credentials and signing custody

Provision two separate limited credentials through the GitHub owner UI, outside
chat/Git/logs. Prefer expiring fine-grained credentials selected ONLY for the
private `HAILSTORM-BLIP/fitness_app` repository:

| Use | Repository permissions | Destination |
| --- | --- | --- |
| Publisher | Contents read/write, pull requests read, metadata read | Publisher Actions secret FORMFORGE_PRIVATE_RELEASE_TOKEN |
| Broker | Contents read, metadata read | Supabase Edge secret FORMFORGE_GITHUB_RELEASE_READ_TOKEN |

No administration, workflows-write, account or public-publisher write permission
is needed by either runtime token. Metadata read supports trusted-reviewer
permission checks. An owner's PAT or GitHub App installation credential must be
authorized for the selected private repository and any applicable organization
approval. Choose an expiry and custody/rotation owner; do not store either token
in an APK. Existing signing and read-only source deploy-key secrets stay intact.
The desktop account's new write access is not a substitute for provisioning these
service credentials. Changing secrets or setup variables needs the owner batch
approval below; no values have been created or imported by this PR.

## External deployment-hook clearance

Available application main check-runs, commit-status contexts and deployment
records contain no Netlify/Render/Vercel evidence. The application source has no
GitHub workflow directory. Those observations do NOT prove hooks are absent.
Both repositories' webhook APIs require admin:repo_hook and were denied. No
scope refresh or repeated privileged operation was attempted.

Jishan/owner must supply the accepted M03.7A hook-clearance evidence or inspect
GitHub Settings > Webhooks and Installed GitHub Apps for both repositories, then
the linked Netlify build/deploy settings, Render auto-deploy/build hooks, Vercel
Git integration/deploy hooks and Supabase Git/branch integrations. Identify any
main-triggered app deployment or SQL/migration command. Confirm they cannot
automatically modify this production backend. Document the result without hook
URLs or secrets. Any disabling/reconfiguration needs explicit authorization.
Do not treat an empty GitHub status list as clearance.

## Ordered owner approval batch

1. Review/approve this publisher PR through protected main. Do not merge the
   application PR #13. Keep workflow 433756814 disabled and the setup variable
   unset/false. A later publisher merge requires owner approval; creating this
   PR is not merge or release authorization.
2. Confirm hook clearance and existing no-cost quota. Authorize creation/storage
   of the two least-privilege runtime credentials and private fresh-user allowlist.
   Authorize deployment ONLY of the named broker function, initially closed,
   and subsequent controlled authentication/download verification. No DB/Storage
   mutation, historical migrations or public artifact distribution belongs here.
3. After pending M03 acceptance and application review, separately authorize
   PR #13/main integration and the first signed private bootstrap. Immediately
   before building, verify BOTH phones' installed OG codes and all concurrent
   reservations, draft/public/private releases and tags. Allocate the next code
   >=10044 once under the publisher lock; failed reservations are never reused.
4. Build the production OG premium essentialRelease from the explicitly
   approved source with PRIVATE_BETA=true, PRIVATE_UPDATES_ENABLED=true,
   ISOLATED_TEST=false, REHEARSAL_STEP_SYNC=false, HEALTH_CONNECT_IMPORT=false,
   OG_RELEASE=premium and the legacy public feed empty. All flag names have the
   FORMFORGE_ prefix. Preserve the original URL, Auth callback and package.
5. Verify non-debuggable `com.example.fitness_app`, exact allocated version,
   APK SHA-256 and sole original signing certificate:
   `AD69937F5D98E9030944CD71CB7E37B382153648D748BB288A51901E9734BE01`.
   Sign only through existing publisher custody. Premium 10042 cannot discover
   private updates, so authorize one manual in-place bootstrap installation on
   each separately identified eligible device using `adb install -r`.
   Do not uninstall or clear accepted personal data. Any remaining retired old
   account handling for Jishan is a separate pre-existing gate, not permission to
   clear a current account. Verify sessions, workout journals, user-confirmed
   installation, interruption/cancellation and two-account exclusion physically.
6. Only after owner acceptance, authorize enabling the replacement workflow and
   FORMFORGE_AUTOMATIC_RELEASES_ENABLED=true. Treat approved application main
   PRs as future release authorization; preserve the private channel, verification
   before feed advancement and manual control of backend changes. Keep the
   signing/publication gate closed until then. Never automatically replay SQL.

Remaining M03 acceptance includes Jishan's installation, nutrition goal saves
and physical two-account isolation. PR #12 remains draft, Core20 is deferred,
and the application UI remains frozen. No signing, APK build, release, broker
deployment, main merge, version allocation or data clearing was executed here.

## M03.8A independent-review correction

The owner-supplied `M038-publisher-9dba7f8.patch` has SHA-256
`845f57fdd63d0e9ceace716afa5925cbc22120e2ebad9922dc4b3caac777ebdc`.
It applies cleanly to publisher HEAD `9dba7f8e56e51894398ba0556d948d850c519197`
and addresses HAILSTORM-BLIP's review of that exact commit. This records the
supplied-file checksum and review provenance, not a cryptographic author signature.

Draft creation now captures the release ID. Verification checks that same draft
ID/tag/state, the exact three asset names, uploaded states and sizes, then
downloads each exact asset ID and checks its full size and SHA-256. The inventory
is rechecked for replacement after private-target/source approval checks, and
only that same release ID can be published. No published-tag lookup is used to
verify an unpublished draft. Version allocation and duplicate policy are unchanged.

The supplied correction is preserved; an additional stop-message correction
avoids claiming the feed is unchanged when the final publication response is
ambiguous. Such a result requires manual inspection by release ID, with no
automatic retry, deletion or version reuse. Failures before publication leave
the draft unpublished and retain prior releases and reservation evidence.

Twenty focused mocked publisher tests pass, including a tag route returning
404 until publication, draft/asset identity and size rejection, same-size byte
corruption and truncation for APK/manifest/license, replaced asset IDs and an
ambiguous final publication response. Python AST and diff checks pass. No real
API publication, code reservation, APK build or credential operation was run.
Fresh independent approval is required for this updated PR head before merge.
