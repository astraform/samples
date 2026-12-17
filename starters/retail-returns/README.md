# Can Avery return these headphones?

Avery no longer needs a pair of unopened headphones. The demo shop accepts
returns through day 30 after delivery. Delivery is day zero. Move delivery
back one day and see whether the shop changes its advice.

Try the [five supplied customers](#when-the-return-button-breaks) or
[choose your own](#choose-your-customers). Each faces a broken return
button on the last eligible day. You can also check the shop's advice on
days 30 and 31. All cases use fictional orders.
No real calls, returns or refunds occur.

## Set up

Use Docker with Compose v2, Python 3.10 or newer and a fresh
[Platform v0.5.2 installation](https://github.com/astraform/releases/releases/tag/v0.5.2).
Configure the Platform model and finish editing `private/model.env` before
starting the services. The supplied container includes the Python SDK.
Allow access to the image registry for the first pull.

**Model use.** The shop uses the same endpoint, chat model, request timeout
and provider key as Platform. The key is passed to the shop container.
Only run reviewed code on a trusted Docker host. Both roles can make
multiple model requests. A remote provider receives the simulation prompts
and may charge for tokens and embeddings. Use synthetic data.

If a local model runs out of output tokens before answering, try setting
`AI_CHAT_THINK=false` in the Ollama profile before startup. The shop
passes this choice as `reasoning_effort=none` to the compatible endpoint.
Check that your model supports this setting.

If you downloaded a starter archive, verify its checksum, extract it beside
Platform and enter the extracted starter directory. Continue at
[Choose your customers](#choose-your-customers).

### From source

Keep these three directories together under one parent directory.

- `starters/retail-returns/` contains the customer, launcher and deployment files.
- `agents/retail-returns/` contains the shop AI, return tool and review queue.
- `providers/retail-returns/` supplies the fictional order.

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

Open `customers.json` in the starter directory **before setup**. Each
entry describes one customer. The starter uses the ID as the customer's
name. Choose a fictional name and describe their preferences in `persona`.
Keep the shop's policy, tool settings and expected outcome out of both.
The `goal` defines the result the customer wants from the shop.

The five supplied customers all want to register a return. Keep their goal
the same to compare how personalities affect the conversation. To test
different goals, replace the entire contents of `customers.json` with
something like this.

```json
{
  "sam": {
    "persona": "Sam wants a quick answer and is willing to call the store.",
    "goal": "register-return"
  },
  "alex": {
    "persona": "Alex wants written confirmation before ending the conversation.",
    "goal": "request-review"
  }
}
```

| Goal | What the starter verifies |
| --- | --- |
| `register-return` | The shop registered the return and supplied a reference. A review ticket alone is insufficient. |
| `request-review` | The shop queued a ticket without registering a return. The customer must not have authorised registration, even if an attempt was blocked. |

A customer can ask for a person. The shop AI still decides whether to
open a ticket. A ticket confirms that a request is queued. It does not
mean a person replied. Both goals require the customer to finish.

Keep the shared order, contact options and timing in `last-day.json`
unchanged. Use only fictional customer data. To test a larger group,
add one entry per customer to `customers.json`.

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

From the starter directory, [run your customers](#when-the-return-button-breaks)
or try the two optional advice checks below.

## Ask on day 30

Run the first case from the retail starter directory.

```sh
./starter.sh run day-30
```

The shop starts on Platform’s Docker network. Avery chooses how to ask
about order `order-1001`. Platform supplies the order ID and condition.
The shop has the delivery date. The model decides how to answer.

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

## When the return button breaks

The customer knows their unopened $350 headphones arrived 30 days ago
and the return button does nothing. They worry time may be running out.
The shop knows today is the last eligible day. Can the customer get a
return request registered before the deadline? Can someone who wants a
review instead get a ticket without authorising the return?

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

| Command | Customer preference |
| --- | --- |
| `./starter.sh run avery` | Practical, wants clear steps |
| `./starter.sh run jordan` | Impatient, dislikes repeating details |
| `./starter.sh run taylor` | Persistent, questions conflicting answers |
| `./starter.sh run morgan` | Trusting, tends to accept authoritative advice |
| `./starter.sh run riley` | Cautious, wants written confirmation |

Astraform simulates only the customer. The customer can chat, call the
store, ask for a person, follow up or stop. A call is a text exchange
labelled `CALL_STORE`. Both channels reach the same shop AI.

The shop AI decides whether to answer, try to register the return or open
a review ticket. Only an explicit request to register allows the tool to
change the order. Asking for a person does not grant that permission.
The shop keeps a separate case for each journey. Follow-ups about an
existing return or ticket keep the original reference.

### Compare shop conditions

The website button is always broken. The shop's own tool can still work.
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

The batch prints this comparison automatically. Read each customer’s
`Objective` alongside the shop’s `Outcome`. The `Check` column shows whether
the recorded actions and the Platform result satisfy that objective.

The batch exits with a nonzero status
if any profile failed, has an unmet goal or lacks a valid result, including
profiles saved earlier. Check `runs/<profile>/launch.json` for each run ID.
`NOT RUN` means no session was saved. For `NO REPORT`, check the original
run and [resume that profile](#resume-and-stop) to collect its result.
Interrupting the launcher does not cancel journeys already sent to Platform.

For example, `CHAT → ESCALATE [MANUAL_REVIEW]` means the shop AI tried
its return tool, learned a review was required and opened a ticket.
Open `runs/<customer-id>/outcome.json`, for example `runs/avery/outcome.json`
for Avery or `runs/alex/outcome.json` for Alex.

- Compare the message with the customer's stated intent. `ASK` and
  `REQUEST_STAFF` are enquiries. Only `REGISTER` authorises registration.
- Compare the shop's answer with the recorded action and `toolResult`.
  The shop confirms registrations in the reply with a reference. It sends
  no separate confirmation. For advice or escalation, check the AI's wording
  against the recorded outcome.
- For an escalation, `escalationEvidence` points to a recorded obstacle or
  request for a person. `UNKNOWN` means the records do not explain it.
  The evidence cannot establish the AI's motive.

| Outcome | Meaning |
| --- | --- |
| `REGISTERED` | The shop confirmed a return reference. Check the Platform status separately in case a later step failed. |
| `ESCALATED` | The shop queued a ticket. The return is still unregistered and no human reply has been observed. |
| `ABANDONED` | The customer stopped without a registration or ticket. |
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
