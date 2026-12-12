# Publish a samples release

All examples share one repository-wide `vX.Y.Z` release in `astraform/samples`.
The platform is released independently in `astraform/releases`; SDK versions
remain independent. Do not create per-language or per-starter tags.

## Compatibility and SDK prerequisites

Before preparing new images or starter archives from this checkout:

1. Resolve published `ai.astraform:sdk-java:0.4.5` and `astraform-sdk==0.3.5`
   from Maven Central/PyPI, plus their separate conformance packages at the
   matching versions. They use published contracts 1.2.3 and preserve existing
   imports and APIs.
2. Review `python-fastapi-banking/uv.lock` and `banking-advice-agent/uv.lock`
   and verify registry-only locked installs. Regenerate locks from PyPI when
   changing dependencies; do not commit local wheel paths or guessed registry
   URLs/hashes. Replace the old Python SDK distribution rather than
   installing both distributions into one environment.
3. Select new service images for v0.2.3. The banking providers, advice
   image and customer launchers have changed. Marketing uses the same advice
   image for its tools. Build all five services from one reviewed commit so
   every image in each starter matches its `sourceRevision`. Select the upstream
   PostgreSQL image separately by verified digest. No SDK upgrade is required.

The source packagers now declare the renamed SDKs. Reproducing published v0.2.0
uses the source revisions recorded in its manifest, rather than current source.

The generic `starter-java-spring` provider is part of samples source. Its
standalone Maven build runs in the existing Java CI job; it does not introduce
another image selector or deployment archive. The Java SDK release publishes
its parent, SDK and conformance artifacts separately from this sample.

## Published releases

Samples v0.2.1 and v0.2.2 target **platform v0.4.0** with
**Java SDK 0.4.5**, **Python SDK 0.3.5** and **contracts 1.2.3**. The two versions
share service image digests. Each has its own guides and archive checksums.
If you use a compatible later platform such as v0.5.0, use its actual
extracted folder name and preserve the selected archive's declared baseline.

The published samples v0.2.0 release targets **platform v0.4.0**,
**Java SDK 0.4.4**, **Python SDK 0.3.4** and **contracts 1.2.2**. Its archives and images are immutable. The historical samples v0.1.0/platform v0.2.0 pairing
retains its original bytes and compatibility. Do not overwrite that samples tag,
its images or its assets.

Their original manifests and source revisions reproduce those published bytes;
do not run current packagers against old image identities and call the result a
historical release.

## Prepare v0.2.3

Start with `publicationReady` set to `false` in `release.json`. Leave
`packagingRevision`, `sourceRevision`, image references and `archiveSha256`
unset (`null`) until the corresponding public commits, digests and archive
checksums are verified. Never reuse another version's archive checksums.
The release driver rejects an unready selection before fetching source,
running a packager or creating output.

| Starter | Packager | Explicit selectors | Archive for v0.2.3 |
| --- | --- | --- | --- |
| Python issued banking | `scripts/package-banking-starter.py` | `bank: python`, `scenario: issued` | `astraform-banking-starter-v0.2.3.tar.gz` |
| Java issued banking | `scripts/package-banking-starter.py` | `bank: java`, `scenario: issued` | `astraform-java-banking-issued-starter-v0.2.3.tar.gz` |
| Java monthly banking | `scripts/package-banking-starter.py` | `bank: java`, `scenario: monthly` | `astraform-java-banking-monthly-starter-v0.2.3.tar.gz` |
| Scheduled marketing | `scripts/package-marketing-starter.py` | `scenario: scheduled`, no `bank` | `astraform-marketing-scheduled-starter-v0.2.3.tar.gz` |

The common top-level `platformRelease` is `v0.4.0`. The release driver validates
all four selections, known packager paths, immutable revisions, digest pins,
unique archive identities and reviewed hashes before external preparation.
It passes only the supported selectors and `--platform-release`; arbitrary
packager arguments are not accepted. Historical v0.1.0 reproduction uses its
original committed manifest/packager and omits these newer arguments.

The shared release packages these four scenarios with the new service images.
Marketing uses one customer workflow: readiness advice, clarification and any
customer-proposed handoff feedback belong to the same conversation. Its
scheduled/current selectors choose the simulation start boundary; the scheduled
variant remains the release archive. The generic Java provider starter remains
source-only, without another image or deployment archive.

## Source, images and reviewed archives

Keep three source identities separate:

- **S — packaging commit:** the full public commit containing the reviewed
  packagers, bundled instructions, scenarios and versioned release notes.
- **C — image-source commit:** the commit in a starter's `sourceRevision`, matching
  that starter's selected sample-service image labels. All four v0.2.3
  starters must use the same image-source commit.
- **R — release-selection commit:** the later commit recording S, C, image digests
  and newly reviewed archive checksums in `release.json`.

S and C may differ. A documentation-only packaging commit does not change the
source revision of an already-published image. All sample-service images within
each starter must match its C; PostgreSQL retains its upstream provenance.

1. Obtain and verify the selected supporting platform bundle and exact image digests
   from [platform releases](https://github.com/astraform/releases/releases).
   Keep the v0.2.3 manifest's v0.4.0 baseline explicit when using a later release.
   A version declaration does not establish publication, strict-completion
   behavior or native retained-participation support. The old platform v0.2.0
   does not supply strict customer-FINISH behavior. Current banking domain labels
   and marketing `RESOLVE_TRUSTED` binding require v0.4.0 or later.
   Java 0.4.5/Python 0.3.5 preserve these fields but do not add that behavior to a
   platform image; do not publish a starter against an unsupported platform.
2. Review and merge sample source, packaging support and
   [versioned notes](releases/v0.2.3.md) to `main`. Record its full commit as **S**;
   require **Astraform Samples CI** on S. Keep `release.json` unready at this step.
3. For v0.2.3, select a reviewed image-build commit C with passing
   **Astraform Samples CI**. Using S as C keeps the source and images aligned.
   From that revision of `main`, dispatch the workflow with
   **Publish sample images to GHCR**. Enable all five image selectors for
   `java-spring-banking`, `marketing-ops-remote`, `marketing-ops-creative-agency`,
   `banking-starter-bank` and `banking-starter-advice`. The immutable tags are
   `sha-<full-commit>`. Use the promoted index digests for these tags.
   Push CI alone does not publish images. Publishing the images does not
   create a GitHub release.
4. Record actual registry digests and verify anonymous manifest/config access,
   Linux AMD64/ARM64 entries, OCI source labels equal to
   `https://github.com/astraform/samples`, revision labels equal to C and the
   installed SDK versions. Check Java SDK 0.4.5 in the Java bank and Marketing
   Ops provider, and Python SDK 0.3.5 in the Python bank and shared advice image.
   All sample services selected by an archive must have its recorded
   `sourceRevision`; packaging-only S must not replace that value. Package
   visibility and repository Actions write access are separate settings; neither
   should be inferred from repository visibility.
5. From the clean public packaging source S, prepare all four public-mode
   archives with Python 3.12+ and Docker Buildx. Use a fresh output per variant.
   Never use `--local-verification` for public assets.

For example, save the selected Java bank/advice/PostgreSQL digest references as
`java-banking-images.json` with `banking`, `advice` and `postgres` keys, then run:

```sh
python3 scripts/package-banking-starter.py \
  --version v0.2.3 --platform-release v0.4.0 \
  --bank java --scenario issued \
  --source-revision FULL_IMAGE_BUILD_COMMIT \
  --image-lock java-banking-images.json \
  --output /tmp/astraform-java-issued-v0.2.3-review
```

Use `--bank python --scenario issued` for Python banking and
`--bank java --scenario monthly` for the monthly case, with their matching image
maps. For marketing, save `domain`, `agency` and `tools` digests and run:

```sh
python3 scripts/package-marketing-starter.py \
  --version v0.2.3 --platform-release v0.4.0 --scenario scheduled \
  --source-revision FULL_IMAGE_BUILD_COMMIT \
  --image-lock marketing-images.json \
  --output /tmp/astraform-marketing-v0.2.3-review
```

In both commands, replace `FULL_IMAGE_BUILD_COMMIT` with the selected starter's
C, not S. Execute its packager from the clean public packaging checkout S.
The release driver performs that checkout automatically after final selection.

Public-mode preparation verifies digest, architecture and source metadata
anonymously. The declared `requiredPlatform.release` and capability fields
preserve the native completion/domain dependency; they do not independently
prove the selected platform is available. Local mode remains available for
installed-image rehearsals, marks `localVerificationOnly` and records local IDs.
Its archives must never be relabelled as public candidates.

Review each extracted archive, all file hashes/sizes, exact scenario/policy and
declared compatibility. Exercise changed setup instructions locally, without
model calls where possible. For a documentation-only release with unchanged
runtime inputs, retain the applicable prior workflow evidence and verify the
new archive contents/checksums; another model run is not required merely for new
archive wording or version names. When executable behavior, scenarios, model
profiles or required platform behavior changes, run the affected real
customer/partner flows against the matching platform and images, including due
work/later input for timed examples and the genuine Java preparation/client
route as well as Python. Preserve original outcomes and advice, same-run
inspection/export, restart limits and scoped cleanup. Keep detailed evidence
outside the repositories.
For v0.2.3, inspect terminal summaries and saved records separately. Confirm
that launch and run IDs still support recovery, that detailed goal evidence
stays in saved records and that unsuccessful goals remain visible. Compare
the configured scenario with the bundled example. Check both architectures
using the actual images. Architecture descriptors alone cannot verify runtime
behavior.

## Record the final selection and publish

1. Replace every null selection in `release.json` with its real reviewed value:
   full public `packagingRevision` S, actual image `sourceRevision` C, exact image
   digests and `archiveSha256` from each emitted checksum file. The release driver
   must reproduce those hashes. Keep the notes in R identical to those in S.
   Each packager embeds S's notes and the GitHub release uses R's copy.
2. Set `publicationReady:true` only after platform/image/archive review. Commit
   this release selection as **R** and require exact-main CI. R differs from S:
   the final artifact identities can only be recorded after S has built them.
3. Run Actions → **Publish Samples Release** from reviewed main R with
   **publish unchecked**. Download and review all four archives/checksums and the
   release manifest. This dry run fetches the immutable public packaging source,
   verifies anonymous images and reproduces the approved bytes. It publishes
   neither images nor tags/releases.
4. Run the same workflow from the same reviewed R with **publish checked**.
   The version is read from `release.json`; `publish` is the workflow's only
   input. It creates the repository-wide v0.2.3 draft, uploads all assets, reads
   them back and compares their bytes before publishing. Do not precreate the samples tag:
   the publisher refuses existing tags and releases. If main changes, repeat
   review for the selected revision; never silently replace an existing asset.
5. Verify anonymous downloads/checksums and all advertised image pulls. Only then
   update website availability and versioned download paths. Update Java
   helper/POM dependency pins only when those dependencies change. New onboarding
   workflows require independent public-route acceptance; an archive-only patch
   with unchanged behavior does not invalidate existing scoped acceptance.

The release contains four archives, four checksum files and
`release-manifest.json`. Repository notes supply the release description; each
archive embeds notes from its selected packaging revision. GitHub's automatic
source archives contain public samples, never private platform source.

## Public content and licensing

Workflow artifacts and logs in this public repository are public. Include only
reviewed examples, schemas, operator instructions and license files. Keep
credentials, customer exports, service logs, private release records, raw
verification reports and platform proof tooling out of the tree and artifacts.

All Astraform-authored examples and documentation use [Apache License 2.0](../LICENSE).
Preserve [NOTICE](../NOTICE) and component copies in standalone distributions.
The separately distributed platform is excluded; dependencies retain their terms.
