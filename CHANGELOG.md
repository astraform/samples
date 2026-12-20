# Changelog

New [release notes](docs/releases/) group changes under the applicable [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) headings in this order — **Added**, **Changed**, **Deprecated**, **Removed**, **Fixed** and **Security**. When relevant, **Compatibility** and **Upgrade instructions** follow.

All examples share one Samples version. The platform and SDKs have separate versions. Check the platform and SDK requirements in the release notes for your starter before upgrading.

## v0.2.5

### Added

- Start with retail returns and five shoppers with different information,
  goals and constraints. Compare questions, registrations and review tickets.
- Configure customers in `customers.json` across all four scenarios. Run a
  group with a concurrency limit, resume a customer or compare saved results.
- Try optional payment check-ins over three monthly statements. Deployments
  with Journey Evaluations can also check retail tickets and monthly minimums.

### Changed

- Use Platform v0.5.2 for default runs, Java SDK 0.4.7, Python SDK 0.3.7
  and Contracts 1.3.0. Journey Evaluations requires a separate, compatible
  deployment.
- Build scenarios independently. Credit card payment advice and monthly
  statement review now have separate bank services.

### Removed

- The standalone refund policy agent is no longer included.

### Fixed

- Monthly statement review checks the March reply and customer finish
  separately from the quarter’s records.

See the [v0.2.5 release notes](docs/releases/v0.2.5.md) to choose an archive
and set up a fresh installation.

## v0.2.4

### Added

- Banking customers can resume an unconfirmed launch with
  `--resume-launch` and the original output directory.

### Fixed

- The Python and Java banking starters now use a statement month pattern
  that works with validators that reject lookahead. The accepted range is
  still `0001-01` through `9999-12`.
- Allow more time for Java bank startup and retry temporary banking tool
  discovery and launch preflight failures once.

See the [v0.2.4 release notes](docs/releases/v0.2.4.md) for instructions on
updating an existing banking connection.

## v0.2.3

- Update the Java SDK and conformance package to 0.4.6 and their Python
  equivalents to 0.3.6. Both SDKs use contracts 1.2.6.
- Show launch identifiers and a concise terminal summary in the banking and
  marketing customer launchers. Use the saved run and ledger for detailed goal
  evidence. Scripts that parsed full requests, responses or matched conditions
  from terminal output should read the saved files instead.
- Keep a launch request ID available when a response is uncertain. Banking
  setup errors give an HTTP status and recovery guidance without printing the
  bank response body.
- Explain what each configured model can receive and how to share a redacted
  result. Keep the same four scenarios and platform requirements.
- Simplify banking reports and diagnostics. Retired Python Scenario Lab
  operations omit the optional `details.migrationIssue` field. Use the error
  code and HTTP status when handling failures.
- Reduce packaged banking files by leaving build-time wheel archives out of
  the runtime images and including only the scenario files the Java bank reads.

See [v0.2.3 release notes](docs/releases/v0.2.3.md).

## v0.2.2

- Separate fresh-platform initialization from adding Java monthly banking to an
  existing marketing installation. Include the complete second-domain setup in
  the banking archive and link it from the marketing guide.
- Preserve existing bindings, credentials, deployment/network identity, shared
  A2A budgets and saved runs; document the required initial Runtime recreation
  for static connections and read-only native SDK checks before launch.
- Refresh archive names and download instructions while retaining platform
  v0.4.0 compatibility, Java SDK 0.4.5, Python SDK 0.3.5, contracts 1.2.3 and
  the existing image digests. Scenarios, services and model profiles are unchanged.

See [v0.2.2 release notes](docs/releases/v0.2.2.md).

## v0.2.1

- Move the generic Java/Spring provider starter into `starter-java-spring`, with
  a standalone Spring Boot build, lifecycle/catalog conformance and work replay
  checks. Distribute it as sample source instead of an SDK Maven artifact.
- Use published `ai.astraform:sdk-java:0.4.5` and `astraform-sdk==0.3.5` from
  Maven Central and PyPI, retaining imports and public APIs. Refresh the Python
  registry locks for the renamed SDK distribution.
- Use published contracts 1.2.3 and `ai.astraform:conformance-java:0.4.5` for Java
  provider tests. Python provider checks use `astraform-conformance==0.3.5`,
  preserving imports and the `remote-domain-conformance` command.
- Retain the four starter variants and platform v0.4.0 compatibility. Use new
  image digests and archive identities for this release; published v0.2.0
  artifacts retain their original dependencies and bytes.
- Refresh bundled download, compatibility and Java customer-client instructions
  for the renamed SDK packages.
- Unify marketing readiness advice and feedback on a customer-proposed handoff
  in one conversation. Retain scheduled/current timing variants and the existing
  receipt and customer-FINISH requirements; follow-up remains the customer's
  choice rather than a scripted sequence.

See [v0.2.1 release notes](docs/releases/v0.2.1.md).

## v0.2.0

- Choose Python issued banking, Java issued banking, Java monthly banking or
  scheduled marketing. These starters target platform v0.4.0 and use Java SDK
  0.4.4, Python SDK 0.3.4 and contracts 1.2.2.
- Each starter declares the platform features its scenario needs, including
  domain identity, strict completion and trusted request-fact binding where
  applicable. Check the compatibility manifest before installing.

See [v0.2.0 release notes](docs/releases/v0.2.0.md).

## v0.1.0

- Publish the public Java, Python, banking, marketing and refund source examples
  under Apache 2.0.
- Package the Python banking starter with a separate bank database, LLM partner,
  scoped MCP access, Gemini/Ollama profiles and SDK launch/inspection tools.
- Download the starter with its matching SHA-256 checksum and release
  manifest. The platform is distributed separately.
- Use Java SDK 0.4.2 and Python SDK 0.3.2 for this version.

See [v0.1.0 release notes](docs/releases/v0.1.0.md) for compatibility, setup
and the distinction between source examples and packaged starters.
