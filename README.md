# Astraform Samples

**Can Avery return these unopened headphones?** Start with [retail returns](starters/retail-returns/README.md).
Compare the shop’s advice on the last day of a 30-day return window and one day later.
The shop reads a fictional order and cannot issue a refund.

## Choose your first simulation

Each row is a complete example. Use the starter to launch the customer, the
agent to change the partner’s response, and the provider to adapt the records
or services behind that response.

| Business question | Starter | Agent | Provider |
| --- | --- | --- | --- |
| Can I return an unopened purchase? | [Retail returns](starters/retail-returns/README.md) | [Shop](agents/retail-returns/) | [Fictional order](providers/retail-returns/) |
| What does my AU$100 budget cover on this credit card statement? | [Credit card payment advice](starters/credit-card-payment-advice/README.md) | [Payment adviser](agents/credit-card-payment-advice/) | [Java or Python bank](providers/credit-card-payment-advice/) |
| What do I owe across three monthly statements? | [Monthly statement review](starters/monthly-statement-review/README.md) | [Statement adviser](agents/monthly-statement-review/) | [Java bank](providers/monthly-statement-review/) |
| Why is the campaign blocked at its scheduled check? | [Campaign launch readiness](starters/campaign-launch-readiness/README.md) | [Creative agency](agents/campaign-launch-readiness/) | [Campaign operations](providers/campaign-launch-readiness/) |

## Run one example from source

Install Docker with Compose v2 and Python 3.10 or later. Download and verify a
fresh [Platform v0.5.2 bundle](https://github.com/astraform/releases/releases/tag/v0.5.2)
and configure your model. Follow the starter guide to connect the services
before starting Platform. Use synthetic data. Model providers can charge for
customer and partner requests and embeddings.

Clone the repository, or copy just the three directories with the same name
into an empty workspace. Preserve the `starters/`, `agents/` and `providers/`
parent directories. From the workspace root, build the example you selected.

```sh
python3 starters/retail-returns/build.py --output ../retail-build
cd ../retail-build/astraform-retail-returns-starter-v0.0.0-local
```

Follow the extracted `README.md` to connect to Platform and run the customer.
Each build creates a directory, archive and matching SHA-256 checksum. Keep the
local images on that Docker host. Use a fresh output directory for each build.

For a different scenario, run the matching `build.py` instead. Credit card
payment advice uses Java by default. Append `--bank python` for the Python
bank. The monthly review uses a separate Java service with scheduled events.

A prebuilt download includes its own instructions and image references. The
[v0.2.4 downloads](https://github.com/astraform/samples/releases/tag/v0.2.4)
cover banking and scheduled marketing. Retail returns is available from source.

## Configure the platform, customer and partner

| Configuration | Where it belongs |
| --- | --- |
| Astraform customer model and memory | The extracted platform bundle's `private/model.env` |
| Partner A2A endpoint, customer MCP endpoint and optional domain provider | The bundle's `private/runtime.properties` |
| Customer persona, goals, permitted tools, scenario facts and stop limits | The sample scenario JSON, submitted through the SDK |
| Retail shop model and credentials | Shared with the customer through Platform’s `private/model.env` |
| Banking and marketing partner models and credentials | The partner service’s own configuration |
| Bank accounts or campaign state | The partner service/database |

Use `http://localhost:8084` as the SDK API base for the bundle's default port;
choose the actual configured port if different. Generated clients add `/api/...`.
The bundle's `local-customer` model binding works with either supplied model
profile. The retail starter reads the same model settings for the shop.
Banking and marketing configure their partners separately.

Runtime connects to partner URLs from inside a container. For host-run services,
the sample guides use `host.docker.internal`; Linux host services must listen on
an interface reachable from the Docker bridge. `localhost` inside Runtime refers
to Runtime itself. Keep these evaluation services on a trusted local/private
network; the sample banking routes do not implement public-facing authentication.

After changing connections, recreate `agent-runtime` from the extracted platform
bundle directory:

```sh
./astraform.sh up -d --wait --force-recreate agent-runtime
```

Update the affected binding revision and start a fresh run after configuration
changes. The SDK creates and publishes a customer definition, then launches an
Agent Journey. Astraform owns subsequent customer execution. Preserve the returned
run ID and inspect/export that run instead of launching again after a timeout.
Customer choices, partner mistakes and failed goals remain in the evidence; a
completed execution does not by itself mean the customer achieved its goal.

## Sample services

For a minimal provider template, see [Java Spring](starter-java-spring/README.md).
For a standalone A2A agent with deterministic and Ollama modes, see
[Refund Policy](refund-policy-agent/README.md). Both are separate from the four
customer simulations.

Banking partner records live separately from Astraform state and evidence.
Customers receive only their configured tool grants and account context. An A2A
conversation alone does not advance partner business data; monthly statements
and other scheduled changes require the optional native domain integration.
The banking and marketing guides describe those bindings and their limitations.

## SDK development

Each SDK includes both integration directions: domain interfaces for Astraform
to call your provider, and a platform client for configuring customers, launching
simulations and retrieving results. Use these dependencies for source builds.

- [Astraform SDK for Java](https://central.sonatype.com/artifact/ai.astraform/sdk-java/0.4.6) (`ai.astraform:sdk-java:0.4.6`) with Java 21 and Maven 3.9+.
- [Astraform SDK for Python](https://pypi.org/project/astraform-sdk/0.3.6/) (`astraform-sdk==0.3.6`) with Python 3.12+.
- Published [contracts 1.2.6](https://github.com/astraform/contracts/releases/tag/v1.2.6).

Java source builds resolve their dependencies from Maven Central. The Python
projects use checked-in PyPI registry locks with `uv sync --locked`; no editable
SDK installation or local wheel is required.
Java provider tests use `ai.astraform:conformance-java:0.4.6`. Python conformance
checks use `astraform-conformance==0.3.6`. Uninstall the old Python conformance
distribution first because both packages provide the same imports and command.
Java source providers use
Spring Boot's parent and do not inherit the SDK's `ai.astraform:sdk-java-parent`.

The published v0.2.0 starters continue to use
[`ai.astraform:remote-domain-author-kit-java:0.4.4`](https://central.sonatype.com/artifact/ai.astraform/remote-domain-author-kit-java/0.4.4)
and [`astraform-remote-domain-author-kit==0.3.4`](https://pypi.org/project/astraform-remote-domain-author-kit/0.3.4/).
The new names preserve Java/Python imports and public APIs. Replace the old
Python distribution rather than installing both: they provide the same import
packages. No separate platform-client package is required.

Domain providers implement the versioned `remote-domain.v1` protocol. Its
protocol IDs, routes, profile names and SDK imports retain their existing names;
the SDK package rename does not change the provider integration contract.

The native generated clients preserve `domainId`,
`completionPolicy.requestFactBindingMode` and an explicit
`completionPolicy.requireCustomerFinish` Boolean. The launchers reject older
unsupported SDKs before writes; they never drop or manually insert fields.
Strict completion and trusted bindings also require the supporting platform
implementation. New source pins do not upgrade existing images or archives.

The optional root `compose.yaml` builds individual payment and campaign services
from a complete checkout. Each standalone starter supplies its own Compose file.
The root configuration uses the Compose project `astraform-samples`.
Compose's standard `COMPOSE_PROJECT_NAME` environment setting overrides it.
Select the services required by your chosen guide and supply their model settings
before startup. Use the public platform bundle alongside it.
[Deployment and ownership](docs/PLATFORM_PACKAGING.md) explains the connection
model and how to replace a sample with your own agent or domain service.

For an existing deployment, keep its current project name before running Compose.
Project names determine the default network and volume names, so switching names
would select different database volumes. Inspect the actual labels, including
volumes whose containers have already stopped:

```sh
docker compose ls --all
docker ps --all --format '{{.Names}}: {{.Label "com.docker.compose.project"}}'
docker volume ls --filter label=com.docker.compose.volume=python-banking-data
docker volume inspect <existing-volume> --format '{{index .Labels "com.docker.compose.project"}}'
```

Set `COMPOSE_PROJECT_NAME=<existing-project-name>` in this checkout's ignored
local `.env`, or export it in the shell before every Compose command. Render
`docker compose config` to confirm the project and volume names before startup.
This reuses the existing volume namespace; no migration or volume removal is
needed. Keep the separate platform bundle's project and evidence-volume settings
unchanged as well.

## Releases

Each [samples release](https://github.com/astraform/samples/releases)
contains the source examples and lists the starter archives available for
that version. Download the archive you want and verify it against the matching
`.sha256` file before extracting it.

For v0.2.4, choose one of the [banking starters](https://github.com/astraform/samples/blob/v0.2.4/deploy/banking-starter/README.md#choose-a-banking-scenario)
for Python issued, Java issued or Java monthly statements, or use the
[scheduled marketing starter](https://github.com/astraform/samples/blob/v0.2.4/deploy/marketing-starter/README.md). Each
archive contains a scenario, setup commands, image lock and compatibility
manifest. Keep these together when installing or upgrading.

The [v0.2.2 release](https://github.com/astraform/samples/releases/tag/v0.2.2)
includes the procedure for adding Java monthly banking to an existing
marketing installation. It uses the same images as v0.2.1. Since
[v0.2.3](docs/releases/v0.2.3.md), the launchers print a summary. Use the
saved files for complete request and goal details.

The historical **v0.2.0** starters retain platform **v0.4.0**, Java SDK
**0.4.4**, Python SDK **0.3.4** and contracts **1.2.2**.
The historical **v0.1.0** Python banking starter retains platform **v0.2.0**,
Python SDK **0.3.2** and contracts **1.2.0**.

The generic [Java provider starter](starter-java-spring/README.md) is source-only
in this checkout. Build or copy it from samples; it is no longer a Maven Central
template artifact in the Java SDK release. It does not add a new image or starter
archive.

Download the [Astraform platform](https://github.com/astraform/releases/releases)
separately. Platform, sample and SDK versions are independent. Check the
starter's `bundle-manifest.json` for compatibility and `image-lock.json` for
its exact image references. Keep each archive with its matching guide.

See the [changelog](CHANGELOG.md) and [release notes by version](docs/releases/)
for changes and upgrade instructions.

## Example data

The banking personas for [payment advice](providers/credit-card-payment-advice/scenarios/demo/seeded-cohorts/README.md)
and [monthly review](providers/monthly-statement-review/scenarios/demo/seeded-cohorts/README.md)
are fictional. Keep real partner records and simulation exports out of this repository.

## License

All Astraform-authored code, configuration and documentation in this repository,
including the Java, Python, banking, marketing and refund examples, is licensed
under [Apache License 2.0](LICENSE); see [NOTICE](NOTICE). Partners may use,
modify and redistribute these examples under that license. Component-level
LICENSE/NOTICE copies are retained for standalone images and starter archives.
Third-party dependencies retain their own terms. This grant does not license
the separately distributed Astraform platform or its private source.
