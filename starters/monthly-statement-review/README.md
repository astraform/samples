# Monthly statement review

Can your bank’s AI explain a changing bill, respect a declined proposal
and recognise a payment that has already posted?

Astraform simulates one customer from 15 January through 2 April 2026.
You choose their personality and when they get a chance to reconsider.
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

Use Docker Engine or Docker Desktop with Compose v2 and Python 3.10 or later.
Extract a fresh [Platform v0.5.2 bundle](https://github.com/astraform/releases/releases/tag/v0.5.2).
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

## Choose a customer and check-ins

The default customer is Avery. Each run starts with the same AUD 3,000
card limit, AUD 1,200 debt and no issued statements. All five customers
know they can ask the bank’s AI in chat to explain a statement or make a
payment. Each decides whether to ask and whether to confirm a proposal.
The profiles vary their priorities and tone.

| `--profile` | Customer | What matters to them |
| --- | --- | --- |
| `proactive` | Avery | Handle bills early and reduce debt. |
| `cautious` | Casey | Check dates and amounts and avoid paying twice. |
| `forgetful` | Sam | Keep track of plans and completed tasks while juggling other commitments. |
| `financially-stressed` | Morgan | Stay current while keeping cash for essentials. |
| `sceptical` | Riley | Reconcile the figures and question inconsistencies. |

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

### Adjust the defaults

In `scenario.json`, choose a `defaultProfile`, edit `customerProfiles`
or set `checkInDaysBeforeDue` to an integer from 1 to 12 or `null` for off.
Command-line selections affect only the new run. The launcher adds one
profile to `catalogDraftRequest.draft`, resolves the read-only MCP grant
and sets a native `decisionSchedule` when check-ins are enabled. It saves
the selection in `session.json`.

Keep the supplied account, amounts and dates for the built-in review.
The bank seed and `launchRequestTemplate` must start at the same
`logicalTimeEpochMs`. Leave placeholder IDs intact. The customer stays
eligible for events through 2 April, even after finishing an earlier
conversation. The scenario allows up to 12 partner interactions, 20
customer decisions and 3 repeated exchanges.

The default 10-minute wall-time limit may expire during one slow local
model call. Consider setting `launchRequestTemplate.completionPolicy.maxWallTimeMs`
to `7200000` before a fresh run if either role uses a slow model.

## Launch once and inspect the same run

The advice image contains a customer launcher with Python SDK 0.3.6.
For a fresh run, choose an empty output directory and execute

```sh
./starter.sh run --rm customer --output /runs/first-run --wait --timeout 8220
```

The launcher seeds one bank context, discovers the tool, creates and
publishes a customer, launches one Journey and collects evidence. The
observation timeout is separate from the scenario and model deadlines.

### Compare check-ins

To change only the timing, launch the same profile in separate bank
contexts. Each command starts a new simulation and may incur model costs.

```sh
./starter.sh run --rm customer --profile forgetful --check-ins off --output /runs/sam-off --wait
./starter.sh run --rm customer --profile forgetful --check-ins 7 --output /runs/sam-week --wait
```

Compare `runs/sam-off/review.json` with `runs/sam-week/review.json`.
Check what Sam did before each check-in and what changed afterwards.
Model choices can vary. A single pair of runs cannot establish that a
check-in caused a payment.

### Review the quarter

Open `runs/first-run/review.json` and read the results separately.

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
python3 review.py runs/first-run/evidence.zip --check-answers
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

The customer launcher's exit code of 0 indicates a successful SDK operation even if the customer's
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

Omit `--profile` and `--check-ins` when inspecting or resuming.
Resuming submits the saved request. If Platform already accepted it, Platform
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
