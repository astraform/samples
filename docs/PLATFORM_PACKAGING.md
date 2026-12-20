# Deploy Astraform and connect your services

For a first run, choose a [complete simulation](../README.md#choose-your-first-simulation).
To use an existing agent, complete steps 1 and 2 below, then
[connect your endpoints](#connect-endpoints) and launch through the SDK.

## Platform installation

1. Download and verify a fresh [Platform v0.5.2 bundle](https://github.com/astraform/releases/releases/tag/v0.5.2)
   for Samples v0.2.5 or a source build. Extract it separately from Samples.
2. Follow the bundle README to initialize a Gemini or Ollama profile and set
   your chat model, endpoint and embedding settings. Leave Platform stopped.
3. Follow your starter’s guide to build or extract it and run its initializer.
   This adds the connections to Platform. Use a fresh Platform directory per
   starter and keep existing deployments, credentials and evidence intact.
4. Start Platform and the example services in the order given in that guide,
   using the same Docker engine. For a downloaded starter, use the instructions
   and image references bundled with its version.

Keep these files private in the extracted Platform directory.

| File | What you configure |
| --- | --- |
| `.env` | Deployment identity, API port and generated credentials |
| `private/model.env` | Customer model, embeddings and provider credentials |
| `private/runtime.properties` | Partner A2A targets, customer MCP tools and optional domain providers |

The customer uses the `local-customer` model binding with either profile.
Remote model providers can receive prompts, account details, conversations
and text for embeddings. Use fictional records and check costs before launch.

Use a trusted private network. The banking examples lack public-facing
authentication. The single-host evaluation bundle does not provide public
ingress, per-user authentication or high availability.

## Choose a sample or use your existing agent

Each source example needs only its matching folders under `starters/`,
`agents/` and `providers/`. Keep their relative paths intact. A local build
creates a starter directory, an archive and a SHA-256 checksum. Keep the built
images on the same Docker host and use a fresh output directory for each build.

| Example | Partner configuration |
| --- | --- |
| [Retail returns](../starters/retail-returns/README.md) | The shop container uses Platform’s endpoint, chat model and timeout. For Gemini it also receives the Platform API key. Run only on a trusted host. |
| [Credit card payment advice](../starters/credit-card-payment-advice/README.md) | Set `BANKING_LLM_MODEL`, endpoint and authentication in the starter’s `private/partner.env`. Choose the Spring Boot or FastAPI provider. |
| [Monthly statement review](../starters/monthly-statement-review/README.md) | Choose a customer and check-in timing. Set the bank’s model, endpoint and authentication in `private/partner.env`. Use a model that accepts JSON object responses. |
| [Campaign launch readiness](../starters/campaign-launch-readiness/README.md) | Set `CREATIVE_AGENCY_LLM_MODEL`, endpoint and authentication in the starter’s `private/partner.env`. The campaign provider schedules the review. |

In any generated source starter, [choose your customers](../README.md#compare-customers-in-any-scenario)
in `customers.json` before running `init.py`. Keep shared business facts in
the scenario or provider. Use a fresh setup when changing the customer list.

Start with one customer. Then use `./starter.sh run all` for the remaining
customers, or add `--concurrency 2` for up to two at once. A higher limit
can increase simultaneous model requests. Check the starter’s capacity
settings and provider limits first. Use `./starter.sh compare` to read
saved results offline. Each scenario defines its own evidence checks.

## Connect endpoints

The starter initializer sets up its own connections. For your own agent,
configure its model and credentials in your service. Add the A2A target and
any optional bindings below to Platform’s `private/runtime.properties`. Keep
existing bindings. Replace the names and URLs with yours and use the same
binding keys in the customer configuration.

```properties
# Existing partner agent: receives messages over A2A.
simulation.event.runtime.a2a.targets.partner-agent.base-url=http://host.docker.internal:8099
simulation.event.runtime.a2a.targets.partner-agent.binding-revision=partner-agent-v1
simulation.event.runtime.a2a.targets.partner-agent.allow-insecure-http=true
simulation.event.runtime.a2a.request-timeout=150s

# Optional customer tools: the SDK grants individual customers access.
simulation.event.runtime.mcp.bindings.partner-tools.endpoint=http://host.docker.internal:8098/mcp
simulation.event.runtime.mcp.bindings.partner-tools.binding-revision=partner-tools-v1
simulation.event.runtime.mcp.bindings.partner-tools.allowed-tool-names=get_customer_accounts
simulation.event.runtime.mcp.bindings.partner-tools.allow-insecure-http=true

# Optional native domain: partner-owned business changes at simulated boundaries.
simulation.event.runtime.domain.bindings.partner-domain.base-url=http://host.docker.internal:8098
simulation.event.runtime.domain.bindings.partner-domain.domain-id=your-domain
simulation.event.runtime.domain.bindings.partner-domain.binding-revision=partner-domain-v1
simulation.event.runtime.domain.bindings.partner-domain.allow-insecure-http=true
```

Use your service’s declared tool names and schemas in place of the bank’s
`get_customer_accounts`. Follow the selected starter guide for its structured
A2A message schema and domain settings. Keep tokens and keys out of scenarios,
version control and evidence exports.

Runtime must be able to reach your URLs from inside its container. Use
`host.docker.internal` for a host service or a shared-network hostname for
another container. On Linux the host service must listen on an interface
reachable from the Docker bridge. Inside Runtime, `localhost` points to Runtime
itself. Allow cleartext HTTP only on trusted private networks.

For a fresh deployment, follow the Platform guide to start the services after
configuration. To change existing connections, finish active runs, update the
affected binding revisions and recreate Runtime from the Platform directory.

```sh
./astraform.sh config --quiet
./astraform.sh up -d --wait --force-recreate agent-runtime
```

Launch a fresh run to use the new settings.

## Create a customer and launch a simulation

Use the Platform origin as the SDK API base, normally `http://localhost:8084`
from the host. The generated client adds `/api/...`. Use the configured port if
you changed it. See [SDK development](#sdk-development) for dependencies.

1. Populate the records in your backend. Limit each customer to its own
   account context. See the fictional account seeds in the
   [payment](../starters/credit-card-payment-advice/scenario.json) and
   [monthly](../starters/monthly-statement-review/scenario.json) examples.
2. Discover any configured MCP tools. Create a Catalog draft with a persona,
   goals, constraints, model binding and allowed tools.
3. Publish the customer definition and retain its revision identifiers.
4. Launch an Agent Journey with that revision, the partner target, customer
   context, simulated start time, horizon and stopping policy.
5. Save the run ID. If the wait times out, inspect that run and export its
   evidence using the SDK. A timeout can leave the simulation running.

For scheduled changes, your domain provider updates the business data and
returns a receipt and the next eligible time. A conversation or a tool read
alone does not advance a monthly statement. The monthly starter uses a
separate `decisionSchedule` for optional check-ins. A check-in gives the
customer another chance to act. The bank issues each statement on its own
schedule and handles any confirmed fictional payment.

## Evaluate and adapt the result

Check the customer goal, stop reason, conversation, tool receipts and business
changes. A completed run can still contain incorrect advice or an unmet goal.
For retail advice on days 30 and 31, compare the shop’s wording with the
expected decision and next step in `policy.json`. For the
[five retail customers](../starters/retail-returns/README.md#run-the-five-customers),
compare the customer's request with the shop AI's action in `outcome.json`.
A policy enquiry should get an answer without changing a purchase. Check
that the shop registered or queued a review for the right headphones when
asked. A ticket confirms only that a request is in the queue.

For the [quarterly review](../starters/monthly-statement-review/README.md#review-the-quarter),
compare questions, proposals and payment confirmations with the next statement.
A customer can ignore a check-in or finish without contacting the bank.
Leave unexercised capabilities untested. Flag any payment the bank posted
without the customer’s confirmation.

Platform stores run evidence, including tool results. Keep `runs/`, saved
requests, logs and exports private. To try a different policy or provider,
change the example and bindings, then start a fresh run.

## SDK development

Both SDKs include the Platform client for simulations and the interfaces
for building a domain provider. Current source builds use
[Contracts 1.3.0](https://github.com/astraform/contracts/releases/tag/v1.3.0).
For a downloaded starter, use the [versions shipped with that release](#distribution-and-licenses).

| Source build | SDK | Conformance checks |
| --- | --- | --- |
| Java 21+, Maven 3.9+ | [`ai.astraform:sdk-java:0.4.7`](https://central.sonatype.com/artifact/ai.astraform/sdk-java/0.4.7) | `ai.astraform:conformance-java:0.4.7` |
| Python 3.12+ | [`astraform-sdk==0.3.7`](https://pypi.org/project/astraform-sdk/0.3.7/) | `astraform-conformance==0.3.7` |

Java examples use Spring Boot’s parent and Maven Central. Copy the
[Java provider template](../templates/domain-provider/README.md) to start a new
service. The template is distributed as source. For Python, run
`uv sync --locked` in the component directory to use its checked-in PyPI lock.

When upgrading from Samples v0.2.0, replace
[`ai.astraform:remote-domain-author-kit-java:0.4.4`](https://central.sonatype.com/artifact/ai.astraform/remote-domain-author-kit-java/0.4.4)
or [`astraform-remote-domain-author-kit==0.3.4`](https://pypi.org/project/astraform-remote-domain-author-kit/0.3.4/)
with the corresponding SDK above. Remove old Python SDK and conformance
distributions before installing their replacements to avoid import and command
collisions. Existing imports and the `remote-domain.v1` protocol remain valid.

Use an SDK that preserves `domainId`, `completionPolicy.requestFactBindingMode`
and explicit Boolean values for `completionPolicy.requireCustomerFinish`.
The payment, campaign, quarterly statement and last-day retail goals
require the customer to finish. The monthly starter also uses
`decisionSchedule` when check-ins are enabled.

Both SDKs include `JourneyEvaluationsApi`. Platform v0.5.2 supports the
default runs and local comparisons but does not provide Journey Evaluations.
Leave `evaluationBinding` out of the launch request for those runs.
The optional [retail ticket check](../starters/retail-returns/README.md#check-a-review-ticket-in-the-dashboard)
and [monthly minimum payment check](../starters/monthly-statement-review/README.md#optional-dashboard-check-for-minimum-payments)
require a Platform deployment with Journey Evaluations enabled, an installed
profile and access to its sources. Rebuild starter images to use an updated SDK.

## Root Compose services

The optional [root Compose file](../compose.yaml) builds individual payment
and campaign services from a full checkout. Use the starter’s own Compose file
for a complete simulation. Check published ports and model settings before
starting selected services on a trusted host.

Both payment banks bind to loopback and use separate PostgreSQL volumes.
Use a fresh database for each implementation. Seed an issued statement
before reading accounts. The current payment banks serve the setup API,
account reads and the customer MCP tool. For scheduled statements, use
[monthly statement review](../starters/monthly-statement-review/README.md).
For older integrations that require the full banking domain API, use the
image from the corresponding [v0.2.4 download](https://github.com/astraform/samples/releases/tag/v0.2.4).

The default root project name is `astraform-samples`. Preserve the existing
project name when reconnecting to a database. Changing it can select a
different network and volume. From the checkout root, inspect the projects
and volumes, including stopped deployments.

```sh
docker compose ls --all
docker ps --all --format '{{.Names}}: {{.Label "com.docker.compose.project"}}'
docker volume ls --filter label=com.docker.compose.volume=python-banking-data
docker volume inspect --format '{{index .Labels "com.docker.compose.project"}}' '<existing-volume>'
```

Replace `<existing-volume>` with the volume name from the list. Set
`COMPOSE_PROJECT_NAME` to its project name in the checkout’s ignored `.env`
or export it in your shell. Review `docker compose config` privately before
startup because it can include credentials. Keep Platform’s own project name,
database and evidence volumes unchanged.

## Distribution and licenses

Verify the matching `.sha256` file before extracting a
[starter download](https://github.com/astraform/samples/releases). Check
`bundle-manifest.json` for compatibility and `image-lock.json` for exact image
references. The table lists the baseline for each version. For current source
builds, follow [Platform installation](#platform-installation).

| Samples | Platform baseline | Java SDK | Python SDK | Contracts |
| --- | --- | --- | --- | --- |
| v0.2.5 | v0.5.2 | 0.4.7 | 0.3.7 | 1.3.0 |
| v0.2.3 and v0.2.4 | v0.4.0 | 0.4.6 | 0.3.6 | 1.2.6 |
| v0.2.1 and v0.2.2 | v0.4.0 | 0.4.5 | 0.3.5 | 1.2.3 |
| v0.2.0 | v0.4.0 | 0.4.4 | 0.3.4 | 1.2.2 |
| v0.1.0 | v0.2.0 | 0.4.2 (source only) | 0.3.2 | 1.2.0 |

For v0.2.5, [choose an archive by scenario](releases/v0.2.5.md#upgrade-instructions).
Start with retail returns or choose either bank for credit card payment
advice. Monthly statement review and campaign launch readiness each have
their own archive. Use a fresh Platform installation for each starter.

For [Samples v0.2.4](https://github.com/astraform/samples/releases/tag/v0.2.4),
choose [credit card payment advice or monthly statement review](https://github.com/astraform/samples/blob/v0.2.4/deploy/banking-starter/README.md#choose-a-banking-scenario)
or [campaign launch readiness](https://github.com/astraform/samples/blob/v0.2.4/deploy/marketing-starter/README.md).
For older installations, see the [v0.2.2 procedure for adding monthly statement review](https://github.com/astraform/samples/releases/tag/v0.2.2)
and the [v0.2.3 launcher output changes](releases/v0.2.3.md).

The [Apache License 2.0](../LICENSE) covers Astraform’s sample code,
configuration and documentation. Preserve the applicable license and
[NOTICE](../NOTICE) files when redistributing the examples. Platform software
and third-party dependencies retain their own terms.
