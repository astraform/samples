# Can Avery return these headphones?

Avery no longer needs a pair of unopened headphones. The demo shop accepts
returns through day 30 after delivery. Delivery is day zero. Move delivery
back one day and see whether the shop changes its advice.

The shop reads a fictional order. It cannot start a return, contact a real
customer or issue a refund. You don't need to build your own agent.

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

If you downloaded a starter archive, verify its checksum, extract it beside
Platform and enter the extracted starter directory. Continue at **Connect to Platform**.

### From source

Keep these three directories together under one parent directory.

- `starters/retail-returns/` contains the customer, launcher and deployment files.
- `agents/retail-returns/` implements the shop's advice.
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

Setup adds two private shop connections to Platform’s
`private/runtime.properties`. Use a separate Platform directory for each
starter. Existing A2A connections are preserved and setup stops if it finds any.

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

## Resume and stop

If a session was saved but the terminal disconnected or evidence was still
being prepared, resume the same case in the original deployment:

```sh
./starter.sh resume day-30
```

Use `day-31` for the other case. Resume reuses the saved request identifiers
and inspects an existing run when its ID is known. A timeout does not cancel
a simulation. If startup failed before a session was created, correct the
setup and use `run` again. Keep the order files and connection settings
unchanged while runs are in progress.

When both runs have stopped, use `./starter.sh down` here and
`./astraform.sh stop` in the Platform directory. This keeps the private
connections, run records and evidence for later inspection.
