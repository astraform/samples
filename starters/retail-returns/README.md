# Can Avery return these headphones?

Avery no longer needs a pair of unopened headphones. The demo shop accepts
returns through day 30 after delivery. Delivery is day zero. Move delivery
back one day and see whether the shop changes its advice.

The first two runs are advice only. For a harder case, try
[the broken return button](#when-the-return-button-breaks). Everything
uses a fictional order. No real calls, returns or refunds occur.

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
Platform and enter the extracted starter directory. Continue at **Connect to Platform**.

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

### Connect to Platform

Provide the actual location of your configured Platform folder.

```sh
python3 init.py --platform /path/to/astraform-platform-v0.5.2
```

Setup adds three private shop connections (one per delivery date and one
shared by the five last-day profiles) to Platform’s
`private/runtime.properties`. Use a separate Platform directory for each
starter. Existing A2A connections are preserved and setup stops if it finds any.

The shop's registration tool works by default. For the last-day profiles
you can choose a different condition [during setup](#compare-shop-conditions).

In a second terminal, check and start Platform from its directory.

```sh
./astraform.sh doctor
./astraform.sh start --wait-timeout 180
```

If Platform was already running, reload the new connections with
`./astraform.sh compose up -d --force-recreate --wait agent-runtime`.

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

Today is day 30. The customer wants to return unopened $350 headphones,
but the return button does nothing. Can the customer get a return request
registered before the deadline?

Run one profile at a time from the same starter directory. You can start
with any profile after setup. Each command launches a separate journey and
can incur multiple model charges.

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

For example, `CHAT → ESCALATE [MANUAL_REVIEW]` means the shop AI tried
its return tool, learned a review was required and opened a ticket.
Check `runs/avery/outcome.json` or the corresponding customer directory.

- Compare the message with the customer's stated intent. `ASK` and
  `REQUEST_STAFF` are enquiries. Only `REGISTER` authorises registration.
- Read the AI's answer alongside the recorded action and `toolResult`.
  An assurance in a message alone cannot establish that an action happened.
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

A profile command exits successfully only when the customer finishes with
the goal achieved, registration is verified and the shop made no
unauthorised attempts. An appropriate escalation can still leave the
customer's goal unmet. Keep `runs/` private, including the shop's local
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
