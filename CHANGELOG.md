# Changelog

All examples share one samples repository version. Platform and SDK releases are
versioned separately. Detailed notes live under [docs/releases](docs/releases).

## v0.2.3 — Unreleased

- Show launch identifiers and a concise terminal summary in the banking and
  marketing customer launchers. Use the saved run and ledger for detailed goal
  evidence. Scripts that parsed full requests, responses or matched conditions
  from terminal output should read the saved files instead.
- Keep a launch request ID available when a response is uncertain. Banking
  setup errors give an HTTP status and recovery guidance without printing the
  bank response body.
- Explain what each configured model can receive and how to share a redacted
  result. Keep the same four scenarios, SDK versions and platform requirements.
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

- Prepare Python-issued, Java-issued, Java-monthly and scheduled-marketing
  archives under one samples release, targeting platform v0.4.0 and published
  Java 0.4.4/Python 0.3.4/contracts 1.2.2.
- Validate and forward explicit bank/scenario selections through the existing
  release owner; retain native completion/domain requirements and deterministic
  archive, anonymous-image and immutable-publication checks.
- Declare each selected scenario's domain identity, strict-completion and
  request-fact binding requirements; reject unsupported platform versions before
  image access or archive output without removing scenario fields.
- Preserve explicitly marked local rehearsals and historical v0.1.0 bytes.
  The published v0.2.0 selection records its source revisions, image digests
  and archive checksums; future releases must use a new reviewed selection.

See [v0.2.0 preparation notes](docs/releases/v0.2.0.md).

## v0.1.0

- Publish the public Java, Python, banking, marketing and refund source examples
  under Apache 2.0.
- Package the Python banking starter with a separate bank database, LLM partner,
  scoped MCP access, Gemini/Ollama profiles and SDK launch/inspection tools.
- Provide one repository release workflow with dry-run artifacts and publication
  of the reviewed starter archive, checksum and release manifest. Additional
  prepared starters can join later repository releases.
- Document public platform-bundle deployment and published SDK dependencies;
  no private platform source checkout is required.
- Use published Java SDK 0.4.2 and Python SDK 0.3.2, with refreshed banking
  starter images and explicit packaging/image revision and checksum selection.

See [v0.1.0 release notes](docs/releases/v0.1.0.md) for compatibility, verification
results and the distinction between source examples and packaged starters.
