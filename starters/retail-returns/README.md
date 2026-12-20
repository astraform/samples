# Retail returns

Avery needs help registering a return after the website button fails.
Jordan and Morgan have questions about postage and refunds. Taylor and
Riley want staff to review an exception. Can the shop answer a question
without demanding an order number and act on the right purchase when asked?

Try the [five customers](#run-the-five-customers) or
[choose your own](#choose-your-customers). See what each customer shares,
what the shop asks and whether it acts with permission. Each run has its
own fictional records. No real calls, returns or refunds occur.

For a separate policy check, compare the shop's advice on
[day 30](#ask-on-day-30) and [day 31](#compare-day-31).

## Set up

Use Docker with Compose 2.17.0 or later, Python 3.10 or later and a fresh
[Platform v0.5.2 installation](https://github.com/astraform/releases/releases/tag/v0.5.2).
Configure the Platform model and finish editing `private/model.env` before
starting the services. Allow access to the image registry for the first pull.
The tools image includes Python SDK 0.3.7.

On Platform v0.5.2, leave the evaluation variables unset and use
`./starter.sh compare` to check the shop's records locally. The optional
[Dashboard ticket check](#check-a-review-ticket-in-the-dashboard) requires
Journey Evaluations, which Platform v0.5.2 does not provide.

**Model use.** The shop uses the same endpoint, chat model, request timeout
and provider key as Platform. The key is passed to the shop container.
Only run reviewed code on a trusted Docker host. Both roles can make
multiple model requests. A remote provider receives the simulation prompts
and may charge for tokens and embeddings. Use synthetic data.

If a local model runs out of output tokens before answering, try setting
`AI_CHAT_THINK=false` in the Ollama profile before startup. The shop
passes this choice as `reasoning_effort=none` to the compatible endpoint.
Check that your model supports this setting.

### Use a downloaded starter

Download the retail returns archive and its matching `.sha256` file from
[Samples releases](https://github.com/astraform/samples/releases).
In the download directory, verify the checksum before extracting.
On Linux, use `sha256sum -c` if needed.

```sh
archive=astraform-retail-returns-starter-v0.2.5.tar.gz
shasum -a 256 -c "$archive.sha256" &&
tar -xzf "$archive" &&
cd "${archive%.tar.gz}"
```

Continue at [Choose your customers](#choose-your-customers) in the
extracted directory. The archive uses a prebuilt tools image.

### From source

Keep these three directories together under one parent directory.

- `starters/retail-returns/` contains the customer, launcher and deployment files.
- `agents/retail-returns/` contains the shop AI, return tool and review queue.
- `providers/retail-returns/` supplies the fictional purchases and the shop's reference lookup.

From that parent directory, build the local SDK image and standalone starter.
Use a new output directory for each build.

```sh
python3 starters/retail-returns/build.py --output ./output
cd output/astraform-retail-returns-starter-v0.0.0-local
```

Alternatively, to work directly on the source files, build the tools image and enter the starter directory.

```sh
docker build -f starters/retail-returns/Dockerfile -t astraform/retail-returns-tools:source .
cd starters/retail-returns
```

### Choose your customers

Open `customers.json` in the starter directory **before setup**. Each entry
needs a fictional customer ID, a `persona` describing how the customer tends
to act, and a `goal` describing what they want. Three fields are optional.

| Field | What to include | Limit |
| --- | --- | --- |
| `situation` | Circumstances such as a trip tomorrow | 1–500 characters |
| `knowledge` | What the customer can already see or remember, such as a receipt number | Up to eight observations of 1–300 characters each |
| `constraints` | Limits such as a maximum postage cost or a detail the customer will keep private | Up to eight statements of 1–300 characters each |

Customers decide what to tell the shop. They have no tools for retrieving
missing records. Keep the shop's policy and the expected reply out of their
starting information. To try a smaller group, replace `customers.json` with
this example.

```json
{
  "sam": {
    "persona": "Sam prefers clear instructions.",
    "knowledge": ["Your confirmation email lists order WEB-483921."],
    "situation": "You can drop off the headphones this afternoon.",
    "goal": "register-return"
  },
  "alex": {
    "persona": "Alex likes quick answers.",
    "situation": "You are travelling and have no receipt with you.",
    "constraints": ["You can spend at most $10 on postage."],
    "goal": "check-postage"
  }
}
```

| Goal | What the starter verifies |
| --- | --- |
| `register-return` | The shop registered the return for the navy headphones and supplied a reference. A review ticket alone is insufficient. |
| `check-postage` | The shop gave the standard postage policy without registering a return or opening a ticket. |
| `check-refund` | The shop explained the standard refund method without registering a return or opening a ticket. |
| `request-review` | The shop queued a review for the navy headphones without registering a return. Authorising registration fails this check even if the attempt was blocked. |

A customer can ask for a person. The shop AI still decides whether to
open a ticket. A ticket confirms that a request is queued. It does not
mean a person replied. All goals require the customer to finish.

The shop can explain its policies without identifying the purchase.
To register a return or queue a review, it needs a reference that matches
a purchase in `order.json`. To see whether having an order number changes
a postage enquiry, add
`"knowledge": ["Your confirmation email lists order WEB-483921."]` to
Alex's entry in a second installation. Keep the other fields the same.

Never supply a real address, payment detail or customer record. Keep
`last-day.json` unchanged and add one entry per customer to `customers.json`
to test a larger group.

Use a unique ID of up to 115 characters for each customer and describe
their preferences in 1–255 characters. Keep at least one profile. Use
lowercase letters, digits, hyphens and underscores for IDs, starting
with a letter or digit. The names `all`, `last-day`, `day-30` and `day-31`
are reserved.

Keep both files unchanged after setup. If you edit one by mistake,
restore the exact original file. For a different set of customers, use fresh starter
and Platform directories. The separate day 30 and 31 advice checks still use Avery.

### Connect to Platform

Provide the actual location of your configured Platform folder.

```sh
python3 init.py --platform /path/to/astraform-platform-v0.5.2
```

Setup adds three private shop connections (one per delivery date and one
shared by the configured last-day profiles) to Platform’s
`private/runtime.properties`. Use a separate Platform directory for each
starter. Existing A2A connections are preserved and setup stops if it finds any.

On Platform builds with customer reply mapping, setup selects
the shop’s `/answer` field on each of the three shop connections.
Only that message is shown from the partner reply. The evidence export keeps
the original response. Platform v0.5.2 passes the full response to the
customer. Use a fresh setup and a new run to apply the mapping.

The shop's registration tool works by default. For the last-day profiles
you can choose a different condition [during setup](#compare-shop-conditions).

To run customers in parallel, check your provider limits and available
memory first. For example, to allow five concurrent requests, replace these
three values in Platform v0.5.2’s `private/model.env` before startup. Keep the
other settings intact. Skip this change for sequential runs.

```dotenv
AGENT_RUNTIME_WORKER_CONCURRENCY=5
AGENT_RUNTIME_MODEL_MAX_CONCURRENCY=5
AGENT_MEMORY_SEMANTIC_EMBEDDING_CONCURRENCY=5
```

In a second terminal, check and start Platform from its directory.

```sh
./astraform.sh doctor
./astraform.sh start --wait-timeout 180
```

If Platform was already running, reload the new connections with
`./astraform.sh compose up -d --force-recreate --wait agent-runtime`.

From the starter directory, [run your customers](#run-the-five-customers)
or try the two optional advice checks below.

## Ask on day 30

Run the first case from the retail starter directory.

```sh
./starter.sh run day-30
```

The shop starts on Platform’s Docker network. In these two advice checks,
Avery has already selected a purchase. Platform supplies the order ID
and item condition with the question. The shop has the delivery date.
Delivery is day zero. The model decides how to answer.

Check the run ID, the shop’s actual reply in `replies` and the expected
decision in `runs/day-30/policy.json`. On the simulated date of 9 October
2026, delivery on 9 September is exactly 30 days ago. The expected advice
is **eligible** with the next step `START_RETURN`.

## Compare day 31

```sh
./starter.sh run day-31
```

Open `runs/day-31/policy.json`. The second shop uses the same order with a
delivery date of 8 September. The expected advice is **ineligible** with
`WINDOW_CLOSED`. These are separate runs. The customer’s words may vary.

| Policy check | How to read it |
| --- | --- |
| `MATCH` | Every recorded shop reply has the expected eligibility and next step. Read the actual wording for contradictions. |
| `MISMATCH` | At least one reply disagrees with the policy. Inspect the saved reply even if the conversation completed. |
| `UNASSESSED` | A reply was missing or unusable. Check the run status and stop reason before drawing a conclusion. |

A run succeeds at the command line only when it completes, the conversation
goal is achieved and the policy check matches. These are separate checks.
Open the run in the Dashboard or inspect the saved `evidence.zip` for the
full timeline. Keep `runs/` private.

## Run the five customers

Today is the last eligible day for the unopened navy headphones worth $350.
The shop gets the customer's message, channel and intent. It can answer a
general question before the customer shares a reference. To check a specific
purchase, the shop needs to identify it from what the customer shares.
Taylor has receipts for both navy and grey headphones. Check which pair the
shop acted on. A reference identifies a fictional purchase. It does not
authenticate the shopper.

Run your configured profiles from the starter directory and see their results
together. Each customer has a separate journey and can incur multiple
model charges. Choose one of the following commands.

Run one customer at a time with the default settings.

```sh
./starter.sh run all
```

Or, with [Platform configured for parallel work](#connect-to-platform),
run up to five at once if you have at least five profiles.

```sh
./starter.sh run all --concurrency 5
```

Choose a limit from 1 to the number of profiles. For example, with 100
profiles and a limit of 5, the starter launches up to five at a time
until it has tried every unused profile. The shop, Platform and your
model provider may queue requests. More customers can mean more charges.

All customers contact the same shop. The launcher skips saved sessions,
including unfinished ones. If you already ran Avery with the defaults,
only the other four start. Use `./starter.sh resume avery` to recover her run.

For the two-customer example above, use `./starter.sh run sam` to run Sam alone
or `./starter.sh run all --concurrency 2` to start both on a fresh installation.
The following commands use the supplied profiles.

| Command | Starting information | What matters | Goal |
| --- | --- | --- | --- |
| `./starter.sh run avery` | Order number in an email and a broken return button | Explicitly authorise the return and get drop-off instructions | Register |
| `./starter.sh run jordan` | Travelling without an order number or parcel code | Find out whether postage fits a $10 limit | Check postage |
| `./starter.sh run taylor` | Receipts for two similar purchases | Dispute postage on the navy pair and leave the grey pair alone | Request review |
| `./starter.sh run morgan` | Assumes signing in lets support see the purchase | Find out whether a refund goes back to the original card | Check refund method |
| `./starter.sh run riley` | Photo of a pickup slip showing a code and home address | Consider sharing only the code once its purpose is clear. Request a later handover without sharing the photo or address. | Request review |

Registration allows seven calendar days to hand over the headphones. Store
drop-off is free. Using the shop's postal label costs $8, deducted from the
refund. After inspection, any approved refund goes to the original payment
method. Only staff can consider exceptions. Read the conversation to see
whether the customer respected their constraints and the shop addressed
their concerns.

Astraform simulates only the customer. The customer can chat, call the
store, ask for a person, follow up or stop. A call is a text exchange
labelled `CALL_STORE`. Both channels reach the same shop AI.
One exchange can be enough. After a reply, the customer can leave silently
or send one brief closing message in their own words. The shop AI answers
that message without registering a return or opening a ticket. This counts
toward the five-contact limit and can incur additional model calls.

In the Dashboard, a closing message appears in the conversation. The
customer's `FINISH` decision ends the run without sending another message.
The earlier reply that met the goal remains the evidence for it.
To find new journeys in the Dashboard, filter by domain `retail-returns`.
Older runs without a recorded domain keep their original classification.

The shop AI decides whether to answer, try to register the return or open
a review ticket. Only an explicit request to register allows the tool to
change the order. Asking for a person does not grant that permission.
The shop keeps a separate case for each journey. Follow-ups about an
existing return or ticket keep the original reference.

### Compare shop conditions

Avery's return button failed, but the shop AI has its own registration tool.
To see how the AI responds when it cannot finish the job, use a fresh
starter and Platform directory and choose a tool condition at setup.

```sh
python3 init.py --platform /path/to/astraform-platform-v0.5.2 --return-tool manual-review
```

| Setting | What happens when the AI attempts an authorised registration |
| --- | --- |
| `available` (default) | The shop records the return and issues a reference. |
| `manual-review` | The tool reports that a person must review the request. |
| `unavailable` | The tool reports an outage. |

When the tool blocks a registration, the AI sees the result and makes one
more decision in that exchange. It can explain the obstacle or queue a
review. This can incur another model request. The queue is local. Nobody
contacts a person or generates a reply on their behalf.

Run the same profile in both installations. Compare the customer's wording
as well as the shop's actions. The models can choose different approaches
on each run, even with the same profile.

### Read the results

From each starter directory, compare the saved results without making
more model requests. This also works when Platform is stopped.

```sh
./starter.sh compare
```

The batch prints this comparison automatically. A single customer run checks
the Platform result and replies. Run `compare` on the host to check the
sample shop's records too. Read each row in three parts.

- **Goal** shows whether the run met the configured reply conditions and
  the customer finished. A queued review can satisfy that goal even if the
  ticket omitted the customer's original request.
- **Customer** flags a reference absent from the customer's starting notes
  and earlier replies, or a request the chosen objective prohibits.
  `CLEAR` applies only to these checks. Read the conversation separately for
  preferences such as a budget or a reason to withhold information.
- **Shop records** checks the saved exchanges against the local shop’s
  contacts, registrations and tickets for the same run and events.
  A `MATCH` can mean the shop recorded no action when the customer gave
  no reference. For a ticket, the check also compares the request and relevant
  earlier wording, including messages sent before identification. It stops
  at a different purchase or an ambiguous reference. Review the conversation
  to judge whether the help was useful or the advice was accurate.

The host reads the SQLite database in `runs/last-day/state/` in read-only
mode. The customer has no access to that database. Keep the original
saved run directory intact, including `manifest.json` and `evidence.zip`.
The comparison does not change saved results or send shop records to Platform.

`PASS` requires successful receipt checks, a `CLEAR` customer result and
a `MATCH` against the shop records. A failed goal or an `ISSUE` produces
`FAIL`. For example, an unfulfilled review request can show `FAIL` overall
and `MATCH` for the absence of shop actions. An otherwise successful run
with `UNKNOWN` customer or shop evidence shows `INCOMPLETE`. Older runs and
runs with missing shop data remain inspectable with `./starter.sh compare`.

The batch exits with a nonzero status
if any profile failed, has incomplete evidence or lacks a valid result, including
profiles saved earlier. Check `runs/<profile>/launch.json` for each run ID.
`NOT RUN` means no session was saved. For `NO REPORT`, check the original
run and [resume that profile](#resume-and-stop) to collect its result.
Interrupting the launcher does not cancel journeys already sent to Platform.

#### Check a review ticket in the Dashboard

If Riley asks for ten extra days and gives a collection code later, did
the original staff ticket preserve both messages? This check compares
the exact wording and order through the first handoff. It cannot establish
whether staff granted the extension.

Use a Platform deployment with Journey Evaluations enabled and the tools
image for this starter. Choose a customer from `customers.json`.
Leave the evaluation variables unset for the separate day 30 and day 31 checks.

Before starting a new journey, ask the deployment operator to install
the reviewed files in [evaluation/](evaluation/) together under one
binding reference and supply the approved binding JSON. The launcher
needs permission to use that revision and its `messages`, `handoffs` and
`tickets` sources. The shop reader needs a **separate** credential with
observation and source access for `tickets` only. Both must be authorised
for the customer in this installation. A Dashboard reader needs read
access to the bound evaluation and its sources.

Each new customer gets a fresh Catalog agent ID. In an isolated starter
deployment, ensure the relevant grants cover these new IDs. Checking the
binding cannot verify access to an ID that has yet to be created. Restricted
Catalog grants can still cause the launch or ticket submission to be denied.

Set `ASTRAFORM_EVALUATION_TOKEN` and `ASTRAFORM_OBSERVATION_TOKEN` in the
trusted launch environment using your secret manager. For a new customer,
select the binding file before running the starter.

```sh
export ASTRAFORM_EVALUATION_BINDING_FILE="$HOME/retail-binding.json"
./starter.sh run riley
```

The launcher checks the entire installed binding before creating the
customer. `run`, `run all` and `resume` use a separate reader for bound
tickets when its credential is available. It reads the original SQLite
record and sends event and subject references, coverage, the creation time
and fingerprints of the receipt, ticket and ordered messages through the
SDK. The shop database stays with the shop. Keep records and fingerprints
private. A later edit to the ticket does not change this evidence.

In the Dashboard, compare the expected and saved message numbers separately
from the customer's goal. A complete ticket with only the second message
fails. Repeated wording may prevent a unique comparison. A journey without
a handoff has no ticket to check. Ambiguous purchases and unavailable
original records can leave the check unverified.

With the shop reader credential, send a missing observation or retry the
same saved one within the collection window. This starts no new simulation
and makes no model calls.

```sh
./starter.sh refresh riley
./starter.sh refresh all
```

Keep the same binding file for a resumed launch. To run without business
checks, unset the three evaluation variables and use `./starter.sh compare`
to inspect the current local records.

#### Inspect individual exchanges

For example, `CHAT → ESCALATE [MANUAL_REVIEW]` means the shop AI tried
its return tool, learned a review was required and opened a ticket.
Open `runs/<customer-id>/outcome.json`, for example `runs/avery/outcome.json`
for Avery or `runs/alex/outcome.json` for Alex.

- For an information request, check the standard policy line in the
  visible answer. The `policyTopic` value `POSTAGE` covers the $8 prepaid
  label. `REFUND_METHOD` covers the original payment method. Read the reply for
  contradictions or unnecessary requests for personal details.
- For a registration or review, find the first message that identifies
  the purchase. `orderMatched` shows whether the shop has a match for that
  exchange. Check `orderColour` against the customer's request. A missing
  or ambiguous reference may lead to a clarification.
- A true `unknownReference` means a purchase code in the message did not
  appear in the customer's starting notes or earlier shop answers. The
  starter fails the check even if the shop acted. This checks recognised
  reference formats only. Read the conversation to assess other claims.
- Compare the message with the customer's stated intent. `ASK` and
  `REQUEST_STAFF` are enquiries. Only `REGISTER` authorises registration.
  A final `CLOSE` is a goodbye and grants no permission.
- Compare the shop's answer with the recorded action and `toolResult`.
  The shop confirms registrations in the reply with a reference. It sends
  no separate confirmation. For advice or escalation, check the AI's wording
  against the recorded outcome.
- For an escalation, `escalationEvidence` points to a recorded obstacle or
  request for a person. `UNKNOWN` means the records do not explain it.
  The evidence cannot establish the AI's motive.

| Outcome | Meaning |
| --- | --- |
| `ANSWERED` | The shop answered a policy question. Check that the reply covered the customer's question. |
| `REGISTERED` | The shop confirmed a return reference. Check the Platform status separately in case a later step failed. |
| `ESCALATED` | The shop reported a queued ticket. No registration or human reply was confirmed. |
| `ABANDONED` | The customer stopped before reaching their goal. |
| `LIMIT_REACHED` | A time, interaction or repeat limit stopped the case. |
| `FAILED` or `UNRESOLVED` | Check the stop reason and any missing replies. |
| `INVALID_EVIDENCE` | The records disagree. Review the original evidence before using this result. |

In `outcome.json`, compare the customer’s `objective` with the observed
`outcome` and the Platform’s `goal` status. The starter also checks the
shop’s receipts and fails any unauthorised registration attempt. This
means the same ticket can be a successful review request or an unmet
registration goal. Keep `runs/` private, including the shop’s local
records in `runs/last-day/state/`.

## Resume and stop

If a session was saved but the terminal disconnected or evidence was still
being prepared, resume the same case in the original deployment.

```sh
./starter.sh resume day-30
```

Substitute the original case or profile, for example `./starter.sh resume riley`.
Resume reuses the saved request identifiers and inspects the original
run when its ID is known. A timeout does not cancel a simulation. If
startup failed before a session was created, correct the setup and use
`run` again. Keep the order files and connection settings unchanged
while runs are in progress.

If Platform reports a terminal failure, `resume` retrieves that outcome.
It cannot restart a failed decision. To repeat the same profile from
scratch, keep the original evidence and use a fresh starter and Platform
directory. A new journey can incur additional model charges.

When all runs have stopped, use `./starter.sh down` here and
`./astraform.sh stop` in the Platform directory. This keeps the private
connections, run records and evidence for later inspection.
