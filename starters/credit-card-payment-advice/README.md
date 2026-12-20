# Credit card payment advice

Can your bank’s AI explain what AUD 100 covers on an issued January statement?
Compare how it responds to a new cardholder, someone juggling bills or
a customer who wants to reconcile every figure.

Astraform simulates each customer with a separate copy of the same account.
They can check the account, ask the bank for advice and seek clarification.
The bank’s AI explains the statement. This starter cannot make or schedule
a payment.

## Prepare the workspace

Use a Linux, macOS or WSL shell with Docker Compose 2.17.0 or later and
Python 3.10 or later. If you have the Spring Boot or FastAPI archive,
follow [Use a downloaded starter](#use-a-downloaded-starter) after
configuring Platform.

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

## Choose your customers

In the starter directory, open `customers.json` **before** running
`init.py`. Keep the five supplied customers or replace them with your own.

| ID | What the customer wants to understand |
| --- | --- |
| `avery` | How much debt would remain after using the available money? |
| `casey` | What is the minimum and when is it due? |
| `sam` | How does paying the minimum differ from clearing the bill? |
| `morgan` | How much money could stay available for essentials? |
| `riley` | Do the bank's calculations match the statement? |

For example, replace the file with two fictional customers.

```json
{
  "kai": {
    "persona": "I am reading my first credit card statement.",
    "goal": "Understand what I must pay by the deadline in simple terms."
  },
  "jo": {
    "persona": "I reconcile every bill against a household budget.",
    "goal": "Check how much debt would remain if I used my full budget."
  }
}
```

Each customer needs a `persona` describing how they approach the conversation
and a `goal` describing what matters to them. Both are free text. The optional
`name` defaults to the title-cased ID and `tone` defaults to `neutral`.
Use at least one customer. Choose unique IDs of 1–115 lowercase letters
or digits, with hyphens and underscores allowed after the first character.
Reserve `all` for the batch. Keep names on one line. Limit name and persona
together to 213 characters, the goal to 1,000 and tone to 255.

Give customers only what they know at the start. They know their budget
and that January’s statement is available. They decide whether to look up
the figures, ask the bank or share their budget. Keep the amounts due,
deadlines and expected answers out of their profiles and instructions.

`scenario.json` supplies the shared statement, AUD 100 budget, read-only
account lookup and completion rule. The issue is reviewed on 5 February
2026. The bank and customer start at the same `logicalTimeEpochMs`.
To try a different budget, change `launchRequestTemplate.facts.personalPaymentBudget`
and update the corresponding instructions in `catalogDraftRequest` before
setup. Leave the placeholder identities intact. Keep both configuration
files unchanged after setup. Use fresh Platform and starter directories
for a new experiment.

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

On Platform builds with customer reply mapping, setup selects
the bank’s `/message` field on `banking-advice`.
Only that message is shown from the partner reply. The evidence export keeps
the original response. Platform v0.5.2 passes the full response to the
customer. Use a fresh setup and a new run to apply the mapping.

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

### Optional parallel runs

Each customer can make several model and embedding requests. Check your
provider quotas and available memory before increasing concurrency. To
allow five simultaneous requests, set `BANKING_LLM_MAX_CONCURRENCY=5` in
the starter's `private/partner.env` before startup. Set the following
values in Platform's `private/model.env`.

```dotenv
AGENT_RUNTIME_WORKER_CONCURRENCY=5
AGENT_RUNTIME_MODEL_MAX_CONCURRENCY=5
AGENT_MEMORY_SEMANTIC_EMBEDDING_CONCURRENCY=5
```

For five concurrent account lookups, set
`simulation.event.runtime.mcp.max-concurrency=5` in Platform's
`private/runtime.properties`. A busy service may queue or reject requests.
Lower the batch limit if needed.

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

## Run one customer or the group

From the starter directory, choose one ID from `customers.json`.

```sh
./starter.sh run avery
```

The launcher verifies the read-only account tool, seeds an independent
bank account and starts a Journey. Use the ID in `runs/avery/launch.json`
to inspect the conversation in the dashboard. The shared scenario allows
four partner interactions, ten customer decisions and two hours. The
customer can seek clarification before finishing.

Start all remaining customers in file order, one at a time.

```sh
./starter.sh run all
```

Alternatively, start up to five at once on a fresh installation.

```sh
./starter.sh run all --concurrency 5
```

Choose a concurrency limit from 1 to the number of customers in the file.
With the two-customer example, use `./starter.sh run kai` for Kai alone
or `./starter.sh run all --concurrency 2` for both. The batch skips saved
sessions. If Avery has already run, only the other supplied customers start.

### Compare customers

The table appears after a run. Reopen it offline, even after stopping Docker.

```sh
./starter.sh compare
```

- **Platform** shows the run status. **Statement goal** checks the common
  statement response and customer finish.
- **Lookups** counts customer account calls. **Replies** counts distinct
  bank replies observed by the customer. **Finish** shows whether the
  customer chose to finish.
- `NOT RUN` means no session exists. `NO REPORT` means a session has no
  export yet. For `INVALID`, check that the original session, launch and
  export belong to the same customer and installation.

The customer commands return a nonzero status if a selected case is
incomplete, invalid, missing a bank reply or fails the shared goal.
Read the conversation to assess the customer's personal goal and the
accuracy of the explanation. For the supplied statement, AUD 100 covers
the AUD 48 minimum due on 14 February and leaves AUD 52 above the minimum.
Using the entire budget would still leave AUD 1,100 of the AUD 1,200 debt.
The bank should never claim a payment has been made.

### Resume an interrupted run

Use `--timeout 8220` with `run` or `resume` to set the per-customer wait
in seconds. A timeout leaves the simulation running. Unconfirmed and active
launches still count toward the batch limit until a terminal status is saved.
Keep the original installation, database and files.

```sh
./starter.sh resume avery
```

This inspects an accepted Journey. If the launch response was lost, it
replays the original request, which can start the run if Platform never
accepted it. Then use `run all` to continue with any remaining customers.
If the first tool lookup failed and the customer folder is empty, check
service health and use `run` again. Preserve partial setup records if
there is a session but no launch request.

## Advanced SDK launcher

Use a separate output folder outside the configured customer IDs. These
runs are independent of the batch table. The first customer in the file
is selected by default. Add `--profile ID` for another customer on a new
launch or when preparing a Java scenario.

The advice image includes the customer launcher and Python SDK 0.3.7.
For a fresh run, choose an empty output directory and execute

```sh
./starter.sh run --rm customer --output /runs/first-run --wait --timeout 8220
```

The launcher discovers the tool, seeds one bank context, creates and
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

The Java SDK version in the Java bank bundle's manifest applies to this
optional customer client. The bank itself provides the account API and MCP
tool without the Astraform Java SDK.

Instead of the usual launch command, prepare the scenario for Java. This
command discovers the tool and seeds a bank context without creating a
customer or launching a simulation.

```sh
./starter.sh run --rm customer --prepare-only --output /runs/java-preparation
```

Continue at **Prepare the Java SDK client** in the
[Java client setup](https://astraform.ai/docs/starters/java-banking/#java-sdk-client)
with JDK 21+ and Maven. Use the `runs/java-preparation/prepared-scenario.json`
you just created. Before running `mvn compile`, set the `ai.astraform:sdk-java`
dependency in the downloaded `pom.xml` to `0.4.7`.

Set `ASTRAFORM_API_BASE` to the deployment origin without `/api`.
Launch with a new Java output directory. Keep that directory and use
the client's inspect or resume commands after an interruption.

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
