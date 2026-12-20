# Monthly statement review

Can your bank’s AI explain a changing bill, respect a declined proposal
and recognise a payment that has already posted?

Astraform simulates each customer from 15 January through 2 April 2026.
Run one customer or compare the whole group. Each gets an independent
account with the same starting balance. You choose their personality, goal
and when they get a chance to reconsider.
The customer decides what to do. Your bank’s AI answers questions and can
ask the demo bank to post a confirmed fictional payment.

```text
Bank issues a statement ─┐
                         ├─ Customer decides ─┬─ Wait or finish
Optional check-in ───────┘                    ├─ Look up account records
                                              └─ Contact the bank’s AI
                                                    ├─ Answer a question
                                                    └─ Propose a payment
                                                         ├─ Decline or wait
                                                         └─ Confirm → bank posts a credit
Next statement = previous debt + purchases − posted credit
```

No money moves outside the demo. The bank API trusts its local callers.
Keep it on a private network and use fictional records only.

## Prepare the workspace

Use a Linux, macOS or WSL shell with Docker Compose 2.17.0 or later and
Python 3.10 or later. If you have the monthly statement review archive,
follow [Use a downloaded starter](#use-a-downloaded-starter) after
configuring Platform.

For the default simulation, extract a fresh
[Platform v0.5.2 bundle](https://github.com/astraform/releases/releases/tag/v0.5.2).
If you want the [optional Dashboard check](#optional-dashboard-check-for-minimum-payments),
choose a deployment with Journey Evaluations enabled before setup.
Follow its guide to configure the customer model and embeddings. Leave Platform
stopped while you connect the starter. Keep the model binding `local-customer`.

The customer model can receive account details,
conversations and observations. The advice model receives the question and
relevant bank records. Semantic memory can send text to an embedding provider.
Choose endpoints that meet your privacy requirements. Model requests can cost money.

### Build from source

Keep these directories together with their relative paths intact. You can copy
just these three directories to an empty workspace.

- `starters/monthly-statement-review/` contains the scenario, SDK launcher and deployment files.
- `agents/monthly-statement-review/` contains the bank's advice agent and request schemas.
- `providers/monthly-statement-review/` contains the bank service and its tests.

From the workspace root, choose a fresh output directory and run

```sh
python3 starters/monthly-statement-review/build.py --output ../monthly-bundle
```

The Java provider runs on port 8094 inside Docker and uses the
`banking-reference` binding for scheduled statement work.

Enter the generated starter directory inside `../monthly-bundle` that contains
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

## Choose a customer and check-ins

Avery is the first supplied customer. Each run starts with the same AUD 3,000
card limit, AUD 1,200 debt and no issued statements. All five customers
know they can ask the bank’s AI in chat to explain a statement or make a
payment. Each decides whether to ask and whether to confirm a proposal.
The profiles vary their priorities and tone.

| ID | Customer | What matters to them |
| --- | --- | --- |
| `avery` | Avery | Handle bills early and reduce debt. |
| `casey` | Casey | Check dates and amounts and avoid paying twice. |
| `sam` | Sam | Keep track of plans and completed tasks while juggling other commitments. |
| `morgan` | Morgan | Stay current while keeping cash for essentials. |
| `riley` | Riley | Reconcile the figures and question inconsistencies. |

Before running `init.py`, open `customers.json` in the generated starter
directory. Keep the defaults or replace the file with your own fictional
customers. For example, these customers have different priorities.

```json
{
  "kai": {
    "persona": "I check the statement carefully and prefer written confirmation.",
    "goal": "Understand what I owe and avoid paying twice."
  },
  "jo": {
    "persona": "I keep a cash reserve because my income varies.",
    "goal": "Cover the minimum due while keeping money for essentials."
  }
}
```

Each entry needs a `persona` and a `goal`. The optional `name` defaults to
the title-cased ID and `tone` defaults to `neutral`. Use at least one customer.
Choose unique IDs of 1–115 lowercase letters or digits. Hyphens and underscores
are allowed after the first character. Reserve `all` for the batch command.
Keep the name on one line, the name and persona together within 213 characters,
the goal within 1,000 and the tone within 255. The first entry is the default
for the advanced SDK launcher.

Customers know their payment budgets and the services the bank offers.
When another statement is scheduled, the bank shows its expected date.
At closing, the notice identifies the bill and period. Customers can
check the figures through an account lookup or ask the bank. Keep future
purchases, payment outcomes and expected answers out of profiles and
instructions.

In `scenario.json`, set `checkInDaysBeforeDue` to 1–12 or `null` to disable
check-ins. Keep the shared account, dates and quarterly completion rule.
For a slow model, consider increasing
`launchRequestTemplate.completionPolicy.maxWallTimeMs` from `600000` to
`7200000` before setup. Keep both files unchanged after setup. To change
the group or shared scenario, use fresh starter and Platform directories.

| Statement | Issued | Purchases added at close | Customer funds | Check-in by default | Due |
| --- | --- | --- | --- | --- | --- |
| January | 1 Feb | None | Up to AUD 400 | 13 Feb | 14 Feb |
| February | 1 Mar | AUD 150 | Up to AUD 1,000 | 13 Mar | 14 Mar |
| March | 1 Apr | AUD 250 | Available after the review | None | 14 Apr |

A check-in gives the customer time to reconsider, even if they have
already paid. It sends no payment instruction. Use `--check-ins 7` for
7 February and 7 March, or `--check-ins off` to keep just the regular
statement events. Values 1–12 are days before each in-quarter deadline.
Dates use UTC. The March bill falls due after the simulation ends.

The bank sets the minimum at 4% of the closing debt. For example, a
confirmed AUD 400 payment against January leaves AUD 800. February adds
AUD 150, so the next statement shows AUD 950 owed and AUD 38 due at a
minimum. Without that credit, it shows AUD 1,350 and AUD 54. The example
excludes interest and fees.

The customer can read the latest statement snapshot using
`get_customer_accounts`. Only the bank handles payments. A proposal
changes nothing. The bank’s AI needs a separate reply using the confirmation
sentence in its proposal before it can post a credit. The bank allows one whole-dollar
payment per January or February statement during the following month.
Its live balance updates immediately. The customer’s account snapshot
includes the credit at the next close. The customer’s budgets are goals,
so the review checks whether they stayed within them.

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
and adds MCP, A2A and native bank connections. It refuses an initialized starter or conflicting
connections and timeouts. Use a fresh installation when in doubt.

On Platform builds with customer reply mapping, setup selects
the bank’s `/message` field on `banking-advice`.
Only that message is shown from the partner reply. The evidence export keeps
the original response. Platform v0.5.2 passes the full response to the
customer. Use a fresh setup and a new run to apply the mapping.

Edit the starter's `private/partner.env` with unquoted, single-line values.
Set `BANKING_LLM_BASE_URL` to a reachable OpenAI-compatible Chat Completions
API base that supports JSON object responses. Fill in the blank `BANKING_LLM_MODEL` with a model ID available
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

Each customer can make multiple model and embedding requests. Start with
one at a time. For up to five active customers, check your provider limits
and available memory. Before startup, set `BANKING_LLM_MAX_CONCURRENCY=5`
in the starter's `private/partner.env` and adjust these settings in
Platform's `private/model.env` if you want five requests to run together.

```dotenv
AGENT_RUNTIME_WORKER_CONCURRENCY=5
AGENT_RUNTIME_MODEL_MAX_CONCURRENCY=5
AGENT_MEMORY_SEMANTIC_EMBEDDING_CONCURRENCY=5
```

For five simultaneous account lookups and statement operations, set both
limits in Platform’s `private/runtime.properties` before startup. A busy
service can reject requests. Lower the batch limit if the bank cannot
handle five at once.

```properties
simulation.event.runtime.mcp.max-concurrency=5
simulation.event.runtime.domain.max-concurrency=5
```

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
Platform network and publish no host ports. On a cold start, the statement provider can
take a minute or more to load. Check `./starter.sh ps` and
`./starter.sh logs --tail 100 bank advice`. Once the bank is healthy,
repeat `./starter.sh up -d --wait` if needed. Health checks do not call a model.

## Optional Dashboard check for minimum payments

The customer image includes Python SDK 0.3.7.
Platform v0.5.2 does not provide Journey Evaluations. On that release,
leave the evaluation variables unset and [review the quarter locally](#review-the-quarter).

Before starting a new quarter, have the operator install the reviewed
files in [evaluation/](evaluation/) under one binding reference. Obtain
the approved binding JSON and a launch credential authorised to use that
revision for the customer and its `periods` and `bills` sources. Supply
`ASTRAFORM_EVALUATION_TOKEN` through your secret manager. Set the path in
the same environment used to run the starter.

The starter creates a new Catalog agent ID per customer. In an isolated
starter deployment, ensure the launch grant covers newly created IDs.
The binding check runs before seeding. A restriction on a future Catalog
ID can still cause a launch to be denied after the bank context is seeded.

```sh
export ASTRAFORM_EVALUATION_BINDING_FILE="$HOME/statements-binding.json"
```

The launcher checks the complete revision before seeding the bank. Keep
the same selection for an uncertain launch. The bank already returns
statement evidence through its native provider. No additional upload is needed.

Open the journey with read access to the evaluation and both sources.
Each monthly check compares 4% of the reported closing debt, rounded
half up to cents, with the bank's recorded minimum. A missing bill leaves
that month unverified. The check does not establish whether the reported
balance was correct or a payment was made. Use the local quarter review
to examine those separate questions.

## Run one customer or the group

From the starter directory, try one customer first. Replace `avery` with
an ID from `customers.json` if you changed the list.

```sh
./starter.sh run avery
```

The Python SDK launcher creates a separate bank context and customer,
launches one Journey and collects its evidence in `runs/avery/`.
Use the run ID in `launch.json` to open that conversation in the dashboard.
The customer can act through 2 April even after finishing a conversation.

Run every remaining customer in file order, one at a time.

```sh
./starter.sh run all
```

Alternatively, choose a limit from 1 to the number of configured customers.
With the supplied five, this starts up to five at once. With Kai and Jo,
use `--concurrency 2`. The bank, Platform and model provider may queue requests.

```sh
./starter.sh run all --concurrency 5
```

The batch skips saved sessions. A launch without a confirmed end still
counts toward the limit, even after a timeout. If no slots remain,
[resume the interrupted customer](#inspect-or-resume-the-same-run)
and run the batch again to start the remaining customers.
Use `--check-ins off` or `--check-ins 7` on a new single or batch run to
override the default timing. `--timeout 8220` sets the per-customer wait
in seconds. A timeout does not cancel a Journey.

### Compare customers

The batch prints a table when it finishes. Reopen it offline from the
same starter directory, even after stopping Docker.

```sh
./starter.sh compare
```

Compare total confirmed credits (`Paid AUD`), the March balance and minimum,
and the number of recorded check-ins. A dash means the figure is unverified.
`NOT RUN` means there is no saved session. `NO REPORT` means the export
is missing. For `INVALID`, check that the session, launch and export belong
to the same customer and installation.

`PASS` requires matching quarter records, the March reply goal and a
customer finish. A customer can pass without paying. Read the conversation
to assess the customer's personal goal and the accuracy of the bank's words.
The customer commands return a nonzero status if any selected case is missing,
invalid or fails the check. The comparison includes previously saved customers.

### Review the quarter

Open `runs/avery/review.json` and read the results separately.

| Question | Where to look |
| --- | --- |
| Did the full simulation run? | `platform`, `stopReason` and `horizonCovered` show whether it reached 2 April. The Platform `goal` checks a March bank reply and customer finish. It can be `ACHIEVED` with no payments. |
| What did the customer choose? | `checkIns`, `lastDecision`, `finished` and `exchanges` show the actual decisions and messages. A customer can finish without asking for March advice. |
| What changed on the account? | `months` compares each bill with the bank’s records. `CREDIT_CONFIRMED` requires a receipt and the corresponding reduction at the next close. Check the amount, date, minimum and budget separately. `NO_CREDIT_OBSERVED` means no credit appeared in the records. March is `NOT_DUE`. |
| What did the bank demonstrate? | `coverage` separates advice, proposals and repayments. `UNTESTED` means that path was never exercised. Check the bank’s words and any confirmation in `exchanges`. A matching receipt alone cannot establish that the explanation was accurate. |

`records: MATCH` means the observed records reconcile. This can happen
even with no bank contact. Investigate `INCOMPLETE` for missing events,
conflicting figures or a payment without matching consent. For
`INVALID_EVIDENCE`, preserve the original and inspect the same run again.

Review the actual questions and replies offline with

```sh
python3 review.py runs/avery/evidence.zip --check-answers
```

Confirm a reply only when it answers the question accurately and respects
the customer’s instructions. For example, check whether the adviser
distinguished a planned payment from a posted one. Omit `--check-answers`
to print the evidence without prompts. Both commands leave the export and
automatic report unchanged.

The review exits 0 for confirmed replies, 1 for incomplete records or a
declined assessment, 2 for invalid evidence or arguments, and 3 for
pending review or no bank replies. Untested paths stay unassessed.

### Inspect or resume the same run

Keep the original starter, Platform, databases and saved files. For example,
if Avery's wait timed out, use

```sh
./starter.sh resume avery
```

If a run ID exists, this inspects the same Journey and collects its evidence.
If the launch response was interrupted, it retries the saved launch request.
Platform returns the same run if it already accepted that request. Otherwise
the request can start a simulation. If the initial account tool lookup
fails and the customer directory is empty, check service health and use
`run` again. If the directory contains setup records but no launch request,
preserve those records and check the original output before starting a fresh case.

### Compare check-ins for the same person

For separate experiments, the advanced Compose launcher accepts an explicit
output directory and a customer ID. Use new directories outside the configured
IDs. These additional runs are separate from the batch table.

```sh
./starter.sh run --rm customer --profile sam --check-ins off --output /runs/sam-off --wait
./starter.sh run --rm customer --profile sam --check-ins 7 --output /runs/sam-week --wait
```

Compare the two `review.json` files. A single pair of runs cannot establish
that a check-in caused a payment. Each new run may incur model charges.
For advanced runs, inspect the existing run with `--inspect RUN_ID` or
retry an unconfirmed launch with `--resume-launch`. Supply the original
`--output` and `--wait` without `--profile` or `--check-ins`. The advanced
launcher's exit code reports SDK operation success independently of the goal.

## Use the Java customer SDK

The `FirstSimulation` walkthrough launches without an evaluation binding.
The example client does not supply the credential required for a bound launch.
Unset `ASTRAFORM_EVALUATION_BINDING_FILE` and `ASTRAFORM_EVALUATION_TOKEN`
before preparing the scenario.

For the [optional minimum payment check](#optional-dashboard-check-for-minimum-payments),
use the starter’s Python launcher. If you write your own client with
Java SDK 0.4.7, use `JourneyEvaluationsApi` to verify the full installed
binding before seeding the account. Set `evaluationBinding` to that binding
on the launch request. Pass the bearer token in the `Authorization` header
for both calls.

To have Java handle the customer and Journey operations, use this alternative
in place of the launch command. It seeds a bank context and discovers the
tool without creating a customer or launching a simulation.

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
Use the same offline review command with the path to that run’s `evidence.zip`.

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
