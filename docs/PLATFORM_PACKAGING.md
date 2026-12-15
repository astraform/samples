# Deploy Astraform and connect your services

A partner deployment has three parts: the Astraform platform, your services and
data, and a client that configures and launches simulations. Your services stay
outside Astraform and use public protocols. You do not need platform source to
build a domain provider or run a customer simulation.

## Platform installation

Choose a [platform release](https://github.com/astraform/releases/releases)
that supports the selected scenario. The original Python starter v0.1.0
uses [platform v0.2.0](https://github.com/astraform/releases/releases/tag/v0.2.0).
Strict customer FINISH requires v0.3.0 or later. The current banking domain
label and marketing trusted-fact binding require at least
[platform v0.4.0](https://github.com/astraform/releases/releases/tag/v0.4.0).
Upgrading the SDK alone does not add these server capabilities.

A delivered bundle contains image-only Compose deployment, locked image references,
initialization tools and operating instructions. Follow its included README to
verify the archive, initialize a Gemini or Ollama profile, configure your model
and start the services. The platform is distributed separately from these samples.

The initialized bundle gives you:

| File | What you configure |
| --- | --- |
| `.env` | Deployment identity, host API port and generated internal/database credentials |
| `private/model.env` | Customer model, embedding/memory configuration and provider credentials |
| `private/runtime.properties` | Partner A2A targets, customer MCP tools and optional native domain providers |

The SDK API base is the dashboard/gateway origin, `http://localhost:8084` by
default. Generated clients supply `/api/...`. Only that gateway is exposed by
the evaluation bundle; your client does not need a direct internal Runtime port.

Use the bundle's documented resource requirements and a trusted local/private
network. This single-host evaluation deployment does not supply public ingress,
per-user authentication, high availability or a production certification.

## Choose a sample or use your existing agent

Each scenario has matching folders under `starters/`, `agents/` and
`providers/`. Copy all three for your scenario or work from the full checkout.

- [Retail returns](../starters/retail-returns/README.md) checks a shop’s answer against the return window.
- [Credit card payment advice](../starters/credit-card-payment-advice/README.md) connects a Java or Python bank.
- [Monthly statement review](../starters/monthly-statement-review/README.md) adds scheduled statement events.
- [Campaign launch readiness](../starters/campaign-launch-readiness/README.md) connects a campaign provider and a creative agency.
- To use your own A2A agent, configure its target URL and create customers
  through the SDK. Add customer MCP tools or a native domain provider only when
  your scenario needs them.

Current Java provider builds use `ai.astraform:sdk-java:0.4.6` from Maven
Central. The Python bank and advice agent use `astraform-sdk==0.3.6` from
PyPI with the checked-in registry locks. Both SDKs use contracts **1.2.6**.
Each SDK includes its generated platform client and domain authoring interfaces;
no second platform-client package is needed. Customer launch/export uses that
generated client. Monthly banking omits `completionPolicy.requireCustomerFinish`;
issued banking and both current marketing templates explicitly require it.

The published samples v0.2.0 archives retain Java 0.4.4/Python 0.3.4 and the old
package identities. New package names preserve imports and APIs. Replace the old
Python SDK distribution instead of installing both because they supply the same
import packages. See [source dependency setup](../README.md#sdk-development).

Java 0.4.4/Python 0.3.4 preserve the native Boolean, including `false`, as well
as `domainId` and `completionPolicy.requestFactBindingMode`; launchers
reject older unsupported SDKs before writes. Strict stopping also needs the
supporting platform implementation. Check the versions in your starter's
manifest before switching platform or SDK versions.

## Connect endpoints

These are the implemented property names in the platform bundle's
`private/runtime.properties`. Replace the example names and endpoints with your
own, and preserve any existing bindings. Customer configuration in API requests
must refer to those exact binding keys.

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

The MCP tool name above is the banking example. Use your service's declared tool
names and schemas for another domain. The banking and marketing guides provide
their exact A2A request-schema and domain bindings; a target URL alone does not
supply a scenario's structured message contract.

URLs must be reachable from Runtime's container. `host.docker.internal` addresses
a host-run service; on Linux, that service must listen on an interface reachable
from the Docker bridge. For another container use a shared-network hostname.
Do not use `localhost` for a different service. Enable cleartext HTTP only on a
trusted local/private network. Keep tokens and provider credentials in deployment
configuration, outside scenario JSON, source control and exported evidence.

After changes, run from the extracted platform bundle directory:

```sh
./astraform.sh config --quiet
./astraform.sh up -d --wait --force-recreate agent-runtime
```

Give changed connection semantics a new binding revision and launch fresh runs.
Do not change bindings underneath an active run and assume it will safely adopt
the new settings. The platform bundle's README covers restart, backup and
configuration ownership.

## Create a customer and launch a simulation

The SDK workflow is:

1. Discover the configured customer tools and their descriptors when using MCP.
2. Create a Catalog draft with persona, purpose, goals, constraints, model binding
   and permitted tools.
3. Publish that customer definition and retain its revision identifiers.
4. Launch an Agent Journey with the revision, partner target, external customer
   context, logical start/horizon and bounded stopping policy.
5. Preserve the accepted run ID. Inspect its progress and export evidence through
   the SDK instead of submitting a replacement launch after a timeout.

For the bundle's customer profiles, `local-customer` is the model binding key for
either Gemini or Ollama. Configure a partner agent's model separately in its own
service. Sample scenario JSON contains editable persona, goal, facts, tool grants
and execution limits; the sample guides identify those exact fields.

Your backend owns account records, campaign state and other business data.
Populate the required records before launch. Astraform stores customer definitions,
execution state and evidence, including returned tool data; it does not become
your business database. Grant a customer access to its own external context,
rather than exposing an unrestricted customer/account selector to the model.

A2A and MCP alone do not move your business data through simulated time. For a
time-dependent scenario, implement the native domain provider contract. Astraform
coordinates a logical boundary; your provider performs and records the business
update and returns its receipt and next eligible boundary. The banking sample
uses this for monthly statements. The customer decides whether to act
at each opportunity.

## Evaluate and adapt the result

Inspect the customer goal, stop reason, conversations, actual tool receipts and
domain changes. An execution can finish with an unmet or abandoned goal. A
model's unhelpful answer is evidence to evaluate, not an installation failure to
hide. Service health and protocol conformance are useful separate checks, but
neither proves answer quality or capacity for thousands of customers.

To replace the sample, keep the same integration boundaries: your A2A agent
handles conversations, MCP exposes the customer tools you choose, and an optional
domain provider owns scheduled business updates. Change the scenario and bindings,
then launch a fresh customer/run. Astraform communicates over the declared APIs;
it does not import your provider code or access its storage directly.

## Distribution and licenses

The source-only [Java provider starter](../starter-java-spring/README.md) is the
minimal starting point for a new native domain provider. It builds independently
against the Java SDK and conformance packages and does not require an SDK source
checkout. It is distributed with samples source, without an additional Docker
image, deployment archive or Maven Central template artifact.

Download a starter and its matching checksum from the
[samples releases](https://github.com/astraform/samples/releases). Verify the
checksum before extracting. Follow the README included with that version and
keep the matching images, configuration and scripts together.

| Samples | Platform baseline | Java SDK | Python SDK | Contracts |
| --- | --- | --- | --- | --- |
| v0.2.3 and v0.2.4 | v0.4.0 | 0.4.6 | 0.3.6 | 1.2.6 |
| v0.2.1 and v0.2.2 | v0.4.0 | 0.4.5 | 0.3.5 | 1.2.3 |
| v0.2.0 | v0.4.0 | 0.4.4 | 0.3.4 | 1.2.2 |
| v0.1.0 | v0.2.0 | 0.4.2 (source only) | 0.3.2 | 1.2.0 |

The v0.1.0 starter covers Python banking. From v0.2.0, choose from
[Python issued, Java issued or Java monthly banking](https://github.com/astraform/samples/blob/v0.2.4/deploy/banking-starter/README.md#choose-a-banking-scenario)
and [scheduled marketing](https://github.com/astraform/samples/blob/v0.2.4/deploy/marketing-starter/README.md). Install only
the starters you need. Platform bundles are distributed separately.

All Astraform-authored examples, configuration and documentation in this
repository use [Apache License 2.0](../LICENSE); see [NOTICE](../NOTICE). The
standalone Python images and starter retain component license copies. This
grant excludes Astraform platform software and its private source. Third-party
dependencies retain their own terms.
