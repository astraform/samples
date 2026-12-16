# Credit card payment advice

Avery has AUD 100 available. Ask the bank to explain what this covers
against the minimum payment and full balance on an issued January statement.
Avery can check the account, ask for advice and seek clarification. The
starter cannot make or schedule a payment.

## Prepare the workspace

Use Docker Engine or Docker Desktop with Compose v2 and Python 3.10 or later.
Extract a fresh [Platform v0.5.2 bundle](https://github.com/astraform/releases/releases/tag/v0.5.2).
Follow its guide to configure the customer model and embeddings. Leave Platform
stopped while you connect the starter. Keep the model binding `local-customer`.

Use fictional bank data. The customer model can receive account details,
conversations and observations. The advice model receives the question and
relevant bank records. Semantic memory can send text to an embedding provider.
Choose endpoints that meet your privacy requirements. Model requests can cost money.

### Build from source

Keep these directories together with their relative paths intact. You can copy
just these three directories to an empty workspace.

- `starters/credit-card-payment-advice/` contains the scenario, SDK launcher and deployment files.
- `agents/credit-card-payment-advice/` contains the bank's advice agent and request schemas.
- `providers/credit-card-payment-advice/` contains the bank service and its tests.

From the workspace root, choose a fresh output directory and run

```sh
python3 starters/credit-card-payment-advice/build.py --output ../payment-bundle
```

The default Spring Boot provider runs on port 8094 inside Docker. For the
FastAPI provider, add `--bank python` and use a fresh output directory. It runs on port
8092. The builder selects the matching provider identity in the packaged
scenario. Keep the resulting `domainId` for that bank.

Enter the generated starter directory inside `../payment-bundle` that contains
`release.env`. Run that copy on the same Docker engine. Skip pulling the
locally built images. Keep the source directories unchanged when configuring
a particular deployment.

### Use a downloaded starter

For a [published starter](https://github.com/astraform/samples/releases), download
the archive and its matching `.sha256` file. Set `archive` to the exact filename.

```sh
shasum -a 256 -c "$archive.sha256" &&
tar -xzf "$archive" &&
cd "${archive%.tar.gz}"
```

On Linux, use `sha256sum -c` if needed. Follow the guide included with that
archive. Keep `bundle-manifest.json`, `image-lock.json`, `release.env` and
`starter-config.json` in place.

## Connect the bank and configure the partner model

From the generated or extracted starter, replace the example Platform path with
the absolute path of your configured Platform directory.

```sh
platform=/absolute/path/to/astraform-platform-v0.5.2
python3 init.py --platform "$platform"
```

Initialization uses the Platform profile by default. Supply `--model ollama`
or `--model gemini` to choose another profile for the partner. The initializer
generates credentials, backs up `private/runtime.properties` from Platform,
and adds the MCP and A2A connections. It refuses an initialized starter or conflicting
connections and timeouts. Use a fresh installation when in doubt.

Edit the starter's `private/partner.env` with unquoted, single-line values.
Set `BANKING_LLM_BASE_URL` to a reachable OpenAI-compatible Chat Completions
API base. Fill in the blank `BANKING_LLM_MODEL` with a model ID available
from that endpoint. Use
`BANKING_LLM_API_KEY` for bearer authentication. Leave it empty for
`BANKING_LLM_AUTH_TYPE=none`. The initializer never copies customer
credentials. To use the same model for both roles, also set `AI_CHAT_MODEL`
in Platform's `private/model.env`.

| Partner profile | Model deadline | A2A request and poll deadlines |
| --- | --- | --- |
| Gemini | 60 seconds | 120 seconds each |
| Ollama | 840 seconds | 900 seconds each |

The templates request high reasoning effort and up to 32,768 tokens. With
Ollama, install the selected model, configure at least 65,536 context tokens
on the server and check connectivity from Docker. A loopback-only listener
may be unreachable from a container. The advice agent attempts generation
once. Its deadline includes queueing. Allow at least 60 additional seconds
for bank reads and response handling within the 900-second A2A limit.

For later partner model or generation changes, finish active runs first.
Change `BANKING_LLM_BINDING_REVISION` and match the new value in Platform's
`simulation.event.runtime.a2a.targets.banking-advice.binding-revision`.
Check both timeouts and recreate `advice` and `agent-runtime`. Follow the
Platform guide for customer model revisions.

## Start the services

Use the same shell where you set `platform`. For a downloaded starter, run
`./starter.sh pull` before starting the bank.

```sh
(cd "$platform" && ./astraform.sh up -d --wait)
./starter.sh config --quiet
./starter.sh up -d --wait
```

If Platform was already running when you initialized the starter, load the
new connections with `(cd "$platform" && ./astraform.sh up -d --force-recreate --wait agent-runtime)`.

The bank keeps records in its own PostgreSQL volume. The database only joins
the starter's internal network. The bank and advice agent also join the
Platform network and publish no host ports. On a cold start, the Spring Boot provider can
take a minute or more to load. Check `./starter.sh ps` and
`./starter.sh logs --tail 100 bank advice`. Once the bank is healthy,
repeat `./starter.sh up -d --wait` if needed. Health checks do not call a model.

## Configure the customer and scenario

Review `scenario.json` before launching. The customer's purpose, goals,
constraints and tool allowance are in `catalogDraftRequest.draft`. Use
`bankCustomerSeed` for the bank records and `launchRequestTemplate` for
the customer's initial facts, timing and completion policy. The bank and
customer must start at the same `logicalTimeEpochMs`. Leave the placeholder
identities intact. The launcher generates fresh IDs and binds the
customer-scoped `get_customer_accounts` tool through MCP.

To explore another budget, edit
`launchRequestTemplate.facts.personalPaymentBudget` and review the customer's
instructions for consistency. This case starts and ends on 5 February 2026.
The statement is already issued. No scheduled statement generation is needed.

The scenario allows up to 4 partner interactions, 10 customer decisions,
3 repeated exchanges and 2 hours of wall time. After the bank returns the
required statement evidence, `requireCustomerFinish: true` lets the customer
ask for clarification before finishing.

## Launch once and inspect the same run

The advice image contains a customer launcher with Python SDK 0.3.6.
For a fresh run, choose an empty output directory and execute

```sh
./starter.sh run --rm customer --output /runs/first-run --wait --timeout 8220
```

The launcher seeds one bank context, discovers the tool, creates and
publishes a customer, launches one Journey and collects evidence. The
observation timeout is separate from the scenario and model deadlines.

Read the summary and `runs/first-run/run.json`. Compare the customer messages,
bank replies and account activity in `evidence.zip` against the bank records.
Check whether the advice explains the AUD 48 minimum due on 14 February,
the AUD 1,200 balance and what the AUD 100 budget covers. Matching structured
statement fields alone cannot establish whether the explanation was correct.

An exit code of 0 indicates a successful SDK operation even if the customer's
goal failed. Exit 1 signals a client or API error, 2 invalid arguments and 3
an observation timeout. If the wait expired after acceptance, replace
`RUN_ID` with the ID in `runs/first-run/manifest.json` and inspect the same run.

```sh
./starter.sh run --rm customer --inspect RUN_ID --output /runs/first-run --wait --timeout 8220
```

If a launch response was interrupted and you have `launch-request.json` but
no `launch.json`, resume with the original deployment, database and files.

```sh
./starter.sh run --rm customer --resume-launch --output /runs/first-run --wait --timeout 8220
```

This submits the saved request. If Platform already accepted it, Platform
returns the existing run. Otherwise the request can start a simulation.
A failure during tool discovery precedes launch. Check service health before
starting again in a fresh directory. Keep all prior output for diagnosis.

## Use the Java customer SDK

To have Java handle the customer and Journey operations, use this alternative
in place of the launch command. It seeds a bank context and discovers the
tool without creating a customer or launching a simulation.

```sh
./starter.sh run --rm customer --prepare-only --output /runs/java-prepared
```

Follow the [Java client setup](https://astraform.ai/docs/starters/java-banking/#java-sdk-client)
with JDK 21+, Maven and `ai.astraform:sdk-java:0.4.6`. Set `ASTRAFORM_API_BASE`
to the deployment origin without `/api`. For `FirstSimulation launch SCENARIO OUTPUT`,
use the absolute host path to `runs/java-prepared/prepared-scenario.json` and
a separate Java output directory that does not yet exist. Preserve the Java
output and use the client's inspect or resume commands after an interruption.

## Stop and preserve data

Run `./starter.sh down` before stopping Platform. This retains the bank
database and `runs/`. Keep `.env`, `private/`, logs, saved requests, exports
and Java output private. To disconnect permanently, remove this starter's
marked block in Platform's `private/runtime.properties`. Only restore the
initializer's backup if there are no later connection changes to preserve.

## License

The [Apache License 2.0](LICENSE) and [NOTICE](NOTICE) cover Astraform's
sample code and documentation. Third-party dependencies and Platform retain
their own terms.
